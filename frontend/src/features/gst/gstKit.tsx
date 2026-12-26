/** Shared pieces of the GST menu: the chosen month, its status, the page frame and small table cells. */
import { type ReactNode, useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Alert, Button, Empty, Select, Space, Spin, Tag, Tooltip } from "antd";
import { useAuth } from "@/core/auth";
import { printedAt } from "@/core/printDocument";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { PageActions, ReportCard } from "@/features/reports/reportKit";
import { ddmmyyyy } from "./gstRules";
import { type Figures, MONTH_STATUS, type MonthStatus, monthName, recordPath, taxOf } from "./returnRules";
import { MENU, type MonthRow, useGstMonths } from "./returnsApi";

/** The month of a GST screen, kept in the address (?month=2026-11): the last ended month, else the running one. */
export function useMonth(): { period: string | null; row?: MonthRow; months: MonthRow[]; setPeriod: (p: string) => void; loading: boolean; error: unknown } {
  const { data, isLoading, error } = useGstMonths();
  const [sp, setSp] = useSearchParams();
  const months = data ?? [];
  const asked = sp.get("month");
  const period = months.some((m) => m.period === asked) ? asked : (months.find((m) => m.status !== "open") ?? months[0])?.period ?? null;
  const setPeriod = (p: string) => setSp((prev) => { const n = new URLSearchParams(prev); n.set("month", p); return n; }, { replace: true });
  useEffect(() => { if (asked && period && asked !== period) setPeriod(period); });
  return { period, row: months.find((m) => m.period === period), months, setPeriod, loading: isLoading, error };
}

export const StatusTag = ({ status }: { status: MonthStatus }) => (
  <Tooltip title={MONTH_STATUS[status].help}><Tag color={MONTH_STATUS[status].color}>{MONTH_STATUS[status].label}</Tag></Tooltip>
);

export function MonthSelect({ period, months, onChange }: { period: string | null; months: MonthRow[]; onChange: (p: string) => void }) {
  return (
    <Select aria-label="GST month" style={{ width: 230 }} value={period ?? undefined} onChange={onChange}
      options={months.map((m) => ({ value: m.period, label: `${monthName(m.period)} · ${MONTH_STATUS[m.status].label}` }))} />
  );
}

/** A GST screen for one month: title, month chooser, print header, and nothing else before the register starts. */
export function MonthPage({ title, note, month, extra, children }: {
  title: string; note?: ReactNode; month: ReturnType<typeof useMonth>; extra?: ReactNode; children: ReactNode;
}) {
  const { can } = useAuth();
  const { period, row, months, setPeriod, loading, error } = month;
  const subtitle = period && row ? `${monthName(period)} · ${MONTH_STATUS[row.status].label}` : "";
  const ready = Boolean(period && row);
  return (
    <ReportCard title={title} subtitle={subtitle} note={note} error={error} noExport={!can("gst:export")}
      heading={ready ? [`${title}: ${monthName(period!)}`, `Status: ${MONTH_STATUS[row!.status].label}`, `Made on ${printedAt()}`,
        "Working paper from the ERP. Not a filed return."] : undefined}>
      {loading ? <Spin /> : !ready ? (error ? null : <NotStarted />) : <>
        <Space wrap className="no-print" style={{ marginBottom: 12 }}>
          <MonthSelect period={period} months={months} onChange={setPeriod} />
          <StatusTag status={row!.status} />
          {extra}
          <PageActions queryKey={MENU} />
        </Space>
        {children}
      </>}
    </ReportCard>
  );
}

export function NotStarted() {
  return (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={<>The GST register has not started yet. Bills work as before.
      <div style={{ marginTop: 8 }}><Link to="/settings/gst"><Button size="small">Settings → GST</Button></Link></div></>} />
  );
}

export const money = (v: string | null | undefined) => (v == null ? "—" : fmtMoney(v));
/** Taxable, CGST, SGST and IGST columns of a plain table. */
export const figureColumns = <T extends Figures>() => (["taxable", "cgst", "sgst", "igst"] as const).map((k) => ({
  title: k === "taxable" ? "Taxable" : k.toUpperCase(), key: k, align: "right" as const, render: (_v: unknown, r: T) => money(r[k]),
}));
export const figureExport = <T extends Figures>() => (["taxable", "cgst", "sgst", "igst"] as const).map((k) => ({
  key: k, title: k === "taxable" ? "Taxable" : k.toUpperCase(), kind: "money" as const, value: (r: T) => r[k],
}));
export const FiguresText = ({ f }: { f: Figures }) => <>{money(f.taxable)} <span style={{ color: "#64748b" }}>+ GST {money(taxOf(f))}</span></>;

/** A document number that opens its saved print. */
export const DocLink = ({ id, no }: { id: number | null; no: string }) =>
  (id ? <a href={`/gst/documents/${id}/print`} target="_blank" rel="noreferrer">{no}</a> : <>{no}</>);

/** Opens a bill, entry, order or return, when the user may see it. */
export function RecordLink({ type, id, children }: { type: string; id: number | null | undefined; children: ReactNode }) {
  const { can } = useAuth();
  const to = recordPath(type, id, can);
  return to ? <Link to={to}>{children}</Link> : <>{children}</>;
}

export const Provisional = ({ text }: { text: string }) => <Alert type="warning" showIcon message={text} style={{ marginBottom: 12 }} />;
export const day = (v: string | null | undefined) => (v ? ddmmyyyy(v.slice(0, 10)) : "—");
