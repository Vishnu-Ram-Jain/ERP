/**
 * Shared pieces of the report pages (owner 2026-12-18 / 2026-12-19): the period bar with its
 * presets, Refresh and Print, the Excel button of a summary table, the CSS bar chart (no chart
 * library: adding one needs approval) and the paged detail table (DataTable: column chooser,
 * page sizes 50-2000, Download Page / All with the same filters, print).
 */
import { type ReactNode, createContext, useContext, useEffect, useState } from "react";
import { Alert, App, Button, Card, DatePicker, Segmented, Space, Tooltip, Typography } from "antd";
import { DownloadOutlined, FilePdfOutlined, PrinterOutlined, ReloadOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import { useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { type ExportColumn, exportFileName, fetchAllRows, saveFile, workbookBytes } from "@/core/listExport";
import { PAGE_SIZES } from "@/core/listState";
import { exportDoc, printedAt } from "@/core/printDocument";
import { openPrintWindow } from "@/core/printWindow";
import { type DataColumn, DataTable, type QueryState } from "@/components/DataTable";
import { Table } from "@/components/SortableTable";
import { BRAND } from "@/theme";
import { PRESETS, PRESET_LABELS, type PresetKey, type Range, barPct, excelHeading, periodError, presetOf, reportTitle, seriesMax } from "./reportRules";
import { useShopBranding } from "@/components/receiptBranding";

export const g = (v: string | null | undefined) =>
  `${Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} g`;
export const today = () => dayjs().format("YYYY-MM-DD");

export function useRange(preset: PresetKey = "thisMonth"): [Range, (r: Range) => void, boolean] {
  const [range, setRange] = useState<Range>(PRESETS[preset](today()));
  return [range, setRange, !periodError(range, today())];
}

/** The report a section or table belongs to: its title and period, for printed documents (owner 2026-12-20). */
interface ReportInfo {
  title: string; subtitle: string; setSubtitle: (s: string) => void;
  /** The user may read but not download or print (GST: gst:export). */
  noExport?: boolean;
  /** Lines above the table in every Excel file of the page. */
  heading?: string[];
  /** With several branches: the branch, or All branches (also in the name of its files). */
  scope?: string;
}
const ReportContext = createContext<ReportInfo | null>(null);
const fmtDay = (d: string) => dayjs(d).format("DD-MM-YYYY");

/** Print the page as shown, with the shop header; PDF is the same, saved from the print dialog under the
 *  report's name ("Save as PDF"). */
function printPage(name?: string) {
  const before = document.title;
  if (name) document.title = name;
  window.addEventListener("afterprint", () => { document.title = before; }, { once: true });
  window.print();
}

/** Refresh re-reads every report on the page; Print and PDF print the page as shown, with the shop header. */
export function PageActions({ queryKey = ["report"] }: { queryKey?: string[] }) {
  const qc = useQueryClient();
  const info = useContext(ReportContext);
  const name = info ? [info.title, info.subtitle].filter(Boolean).join(" ") : undefined;
  const refresh = <Tooltip title="Refresh"><Button size="small" icon={<ReloadOutlined />} onClick={() => qc.invalidateQueries({ queryKey })} /></Tooltip>;
  if (info?.noExport) return <span className="no-print">{refresh}</span>;
  return (
    <Space className="no-print">
      {refresh}
      <Tooltip title="Print"><Button size="small" icon={<PrinterOutlined />} onClick={() => printPage()} /></Tooltip>
      <Tooltip title="Save as PDF (choose “Save as PDF” in the print dialog)">
        <Button size="small" icon={<FilePdfOutlined />} onClick={() => printPage(name)} />
      </Tooltip>
    </Space>
  );
}

export function PeriodBar({ range, onChange, children, onReset }: {
  range: Range; onChange: (r: Range) => void; children?: ReactNode; onReset?: () => void;
}) {
  const t = today();
  const err = periodError(range, t);
  const current = presetOf(range, t);
  const setSubtitle = useContext(ReportContext)?.setSubtitle;
  useEffect(() => { setSubtitle?.(`Period ${fmtDay(range.date_from)} to ${fmtDay(range.date_to)}`); },
    [setSubtitle, range.date_from, range.date_to]);
  return (
    <Space direction="vertical" style={{ width: "100%", marginBottom: 8 }}>
      <Space wrap>
        <DatePicker.RangePicker format="DD-MM-YYYY" allowClear={false} status={err ? "error" : undefined}
          value={[dayjs(range.date_from), dayjs(range.date_to)]} disabledDate={(d) => d.isAfter(dayjs(), "day")}
          onChange={(r) => r?.[0] && r?.[1] && onChange({ date_from: r[0].format("YYYY-MM-DD"), date_to: r[1].format("YYYY-MM-DD") })} />
        <Segmented
          options={[...(Object.keys(PRESETS) as PresetKey[]).map((k) => ({ value: k, label: PRESET_LABELS[k] })),
            { value: "custom", label: "Custom", disabled: true }]}
          value={current}
          onChange={(k) => k !== "custom" && onChange(PRESETS[k as PresetKey](t))} />
        {children}
        {onReset && <Button size="small" onClick={onReset}>Reset</Button>}
        <PageActions />
      </Space>
      {err && <Alert type="error" showIcon message={err} />}
    </Space>
  );
}

/** A summary table as a printed document / PDF, with the same columns and values as its Excel download. */
export function PdfButton<T>({ name, columns, rows }: { name: string; columns: ExportColumn<T>[]; rows: T[] }) {
  const info = useContext(ReportContext);
  if (info?.noExport) return null;
  return (
    <Button size="small" icon={<FilePdfOutlined />} disabled={!rows.length} className="no-print" onClick={() => {
      void openPrintWindow("pdf").show(exportDoc(info ? `${info.title} · ${name}` : name, info?.subtitle, columns, rows));
    }}>PDF</Button>
  );
}

export function ExcelButton<T>({ name, columns, rows, range }: { name: string; columns: ExportColumn<T>[]; rows: T[]; range?: Range }) {
  const { message } = App.useApp();
  const info = useContext(ReportContext);
  if (info?.noExport) return null;
  return (
    <Button size="small" icon={<DownloadOutlined />} disabled={!rows.length} className="no-print" onClick={() => {
      try {
        const label = [name, info?.scope, range && `${range.date_from} to ${range.date_to}`].filter(Boolean).join(" ");
        saveFile(workbookBytes(name.slice(0, 31), columns, rows, info?.heading), exportFileName(label, "All"));
      } catch (e) {
        message.error(errorMessage(e, "Could not download."));
      }
    }}>Excel</Button>
  );
}

export function Section<T extends object>({ title, note, name, rows, columns, exportColumns, range, rowKey, summary, extra }: {
  title: ReactNode; note?: ReactNode; name: string; rows: T[]; columns: ColumnsType<T>; exportColumns: ExportColumn<T>[];
  range?: Range; rowKey: string | ((r: T) => string | number); summary?: () => ReactNode; extra?: ReactNode;
}) {
  return (
    <Card size="small" title={title} style={{ marginTop: 12 }}
      extra={<Space>{extra}<ExcelButton name={name} columns={exportColumns} rows={rows} range={range} />
        <PdfButton name={name} columns={exportColumns} rows={rows} /></Space>}>
      {note && <Typography.Paragraph type="secondary" style={{ marginTop: -4 }}>{note}</Typography.Paragraph>}
      <Table<T> size="small" rowKey={rowKey} columns={columns} dataSource={rows} pagination={rows.length > 50 ? { pageSize: 50 } : false}
        summary={summary} scroll={{ x: true }} />
    </Card>
  );
}

/** Printed above the report (Print / PDF of the page): the shop header, the title, the period and the time. */
function PrintHeader({ title, subtitle }: { title: string; subtitle: string }) {
  // The same branding as the Tax Invoice and receipts: logo, name, address, GSTIN (owner 2026-12-22).
  const { shop, logoUrl } = useShopBranding();
  return (
    <div className="print-only report-print-header">
      <div className="rph-top">
        {logoUrl && <img className="rph-logo" src={logoUrl} alt="" />}
        <div style={{ flex: 1 }}>
          <div className="rph-shop">{shop?.name?.trim() || "Mayuri 360"}</div>
          {shop?.address?.trim() && <div className="rph-addr">{shop.address.trim()}</div>}
          {shop?.gstin?.trim() && <div className="rph-addr">GSTIN: <b>{shop.gstin.trim()}</b></div>}
        </div>
        <div className="rph-meta">Printed {printedAt()}</div>
      </div>
      <div className="rph-title">{title}</div>
      {subtitle && <div className="rph-sub">{subtitle}</div>}
    </div>
  );
}

/** ``of``: with several branches, whose figures these are: of the branch chosen above ("branch"), or always of the whole
 *  shop ("shop": one balance with a dealer). Without it the title says nothing about branches. */
export function ReportCard({ title: name, children, error, note, noExport, heading, subtitle: fixed, of }: {
  title: string; children: ReactNode; error?: unknown; note?: ReactNode; noExport?: boolean; heading?: string[]; subtitle?: string;
  of?: "branch" | "shop";
}) {
  const chosen = useShopBranding().shop?.scope;
  const scope = (chosen && of && (of === "shop" ? "All branches" : chosen)) || undefined;
  const title = reportTitle(name, scope);
  const [own, setSubtitle] = useState("");
  const subtitle = fixed ?? own;
  return (
    <ReportContext.Provider value={{ title, subtitle, setSubtitle, noExport, heading: excelHeading(name, subtitle, scope, heading), scope }}>
    <Card className="report-card">
      <PrintHeader title={title} subtitle={subtitle} />
      <Typography.Title level={4} style={{ marginTop: 0 }} className="no-print">{title}</Typography.Title>
      {note && <Typography.Paragraph type="secondary" style={{ marginTop: -8 }}>{note}</Typography.Paragraph>}
      {children}
      {error ? <Alert style={{ marginTop: 12 }} type="error" showIcon message={errorMessage(error, "Could not load the report.")} /> : null}
    </Card>
    </ReportContext.Provider>
  );
}

/** A horizontal CSS bar chart: one row per item; negative values are drawn in red. */
export function Bars<T>({ title, rows, label, value, format }: {
  title: string; rows: T[]; label: (r: T) => ReactNode; value: (r: T) => string | number; format: (v: string | number) => ReactNode;
}) {
  const max = seriesMax(rows.map(value));
  return (
    <Card size="small" title={title} style={{ marginTop: 12 }}>
      {!rows.length && <Typography.Text type="secondary">Nothing in this period.</Typography.Text>}
      {rows.map((r, i) => {
        const v = value(r);
        return (
          <div key={i} style={{ display: "flex", alignItems: "center", gap: 8, margin: "4px 0" }}>
            <div style={{ width: 150, flex: "none", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{label(r)}</div>
            <div style={{ flex: "auto", background: "#F4F1EA", height: 14, borderRadius: 3 }}>
              <div style={{ width: `${barPct(v, max)}%`, height: 14, borderRadius: 3,
                background: Number(v) < 0 ? "#cf1322" : BRAND.primary }} />
            </div>
            <div style={{ width: 120, flex: "none", textAlign: "right" }}>{format(v)}</div>
          </div>
        );
      })}
    </Card>
  );
}

// ------------------------------------------------------------------ paged detail tables
export interface Paged {
  query: QueryState; setQuery: (q: QueryState) => void; search: string; setSearch: (s: string) => void;
  /** The page, search and header sort for the request: the server filters, sorts, then pages. */
  params: { page: number; page_size: number; search?: string; sort_by?: string; sort_dir?: "asc" | "desc" };
  reset: () => void;
}

export function usePaged(): Paged {
  const [query, setQuery] = useState<QueryState>({ page: 1, pageSize: PAGE_SIZES[0] });
  const [search, setSearchState] = useState("");
  return {
    query, setQuery, search,
    setSearch: (s) => { setSearchState(s); setQuery({ ...query, page: 1 }); },
    params: { page: query.page, page_size: query.pageSize, search: search || undefined,
              ...(query.sortBy ? { sort_by: query.sortBy, sort_dir: query.sortDir ?? "asc" } : {}) },
    reset: () => { setSearchState(""); setQuery({ page: 1, pageSize: query.pageSize }); },
  };
}

/**
 * A report's detail table. The server filters, sorts (the header click, ``paged.params``) and pages; Download
 * Page is the page shown, Download All / PDF of all rows read every page of the same sorted request.
 */
export function PagedTable<T extends object>({ name, rowKey, columns, rows, total, loading, paged, fetchPage, idOf,
  searchPlaceholder, toolbar }: {
  name: string; rowKey: string; columns: DataColumn<T>[]; rows: T[]; total: number; loading?: boolean; paged: Paged;
  fetchPage: (page: number, pageSize: number) => Promise<{ items: T[]; total: number }>; idOf: (r: T) => string | number;
  searchPlaceholder?: string; toolbar?: ReactNode;
}) {
  const info = useContext(ReportContext);
  return (
    <DataTable<T> rowKey={rowKey} columns={columns} data={rows} loading={loading} total={total} query={paged.query}
      onQueryChange={paged.setQuery} search={paged.search} onSearchChange={paged.setSearch}
      searchPlaceholder={searchPlaceholder ?? "Search…"} exportName={info ? `${info.title} · ${name}` : name}
      printSubtitle={info?.subtitle} pageSizes={PAGE_SIZES} leftToolbar={toolbar} noExport={info?.noExport}
      excel={{ module: info?.scope ? `${name} ${info.scope}` : name, heading: info?.heading, fetchAll: (onProgress) => fetchAllRows(fetchPage, idOf, { onProgress }) }} />
  );
}


/** Money / weight / count column helpers for DataTable. */
export function moneyCol<T>(key: string, title: string, get: (r: T) => string | null | undefined, fmt: (v: string) => ReactNode,
  opts: Partial<DataColumn<T>> = {}): DataColumn<T> {
  return { key, title, align: "right", render: (r) => { const v = get(r); return v == null ? "—" : fmt(v); },
    excel: { kind: "money", value: (r) => get(r) ?? null }, ...opts };
}
export function weightCol<T>(key: string, title: string, get: (r: T) => string | null | undefined, opts: Partial<DataColumn<T>> = {}): DataColumn<T> {
  return { key, title, align: "right", render: (r) => { const v = get(r); return v == null ? "—" : g(v); },
    excel: { kind: "weight", value: (r) => get(r) ?? null }, ...opts };
}
export function textCol<T>(key: string, title: string, get: (r: T) => string | number | null | undefined,
  opts: Partial<DataColumn<T>> = {}): DataColumn<T> {
  return { key, title, render: (r) => get(r) ?? "", excel: { kind: "text", value: (r) => get(r) ?? "" },
    exportValue: (r) => String(get(r) ?? ""), ...opts };
}
export function dateCol<T>(key: string, title: string, get: (r: T) => string | null | undefined, fmt: (v: string) => string,
  opts: Partial<DataColumn<T>> = {}): DataColumn<T> {
  return { key, title, render: (r) => { const v = get(r); return v ? fmt(v) : "—"; },
    excel: { kind: "date", value: (r) => get(r) ?? null }, exportValue: (r) => { const v = get(r); return v ? fmt(v) : ""; }, ...opts };
}
export function intCol<T>(key: string, title: string, get: (r: T) => number | null | undefined, opts: Partial<DataColumn<T>> = {}): DataColumn<T> {
  return { key, title, align: "right", render: (r) => get(r) ?? "—", excel: { kind: "int", value: (r) => get(r) ?? null }, ...opts };
}
