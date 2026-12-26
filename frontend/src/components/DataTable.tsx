import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { App, Badge, Button, Checkbox, Dropdown, Input, Space, Table, Tooltip } from "antd";
import type { TableProps } from "antd";
import type { ColumnsType } from "antd/es/table";
import { alignOf, formatCell, type PrintKind } from "@/core/printDocument";
import { openPrintWindow } from "@/core/printWindow";
import { errorMessage } from "@/core/api";
import type { CellKind } from "@/core/xlsx";
import { ACTION_COLUMN_WIDTH, ActionHeader } from "@/components/RowActions";
import { currentHeaderHeight } from "@/components/navigation/layoutMetrics";
import {
  DownloadOutlined,
  DownOutlined,
  FileExcelOutlined,
  FilePdfOutlined,
  FilterOutlined,
  PrinterOutlined,
  ReloadOutlined,
  SearchOutlined,
  SettingOutlined,
  UpOutlined,
} from "@ant-design/icons";

export interface DataColumn<T> {
  key: string;
  title: string;
  dataIndex?: string;
  render?: (row: T, index: number) => ReactNode;
  sorter?: boolean;
  width?: number;
  align?: "left" | "right" | "center";
  /** Value used for CSV/print export; defaults to row[dataIndex]. */
  exportValue?: (row: T) => string;
  /** Cannot be hidden via the column chooser. */
  alwaysVisible?: boolean;
  /** Hidden until the user shows it with the column chooser. */
  defaultHidden?: boolean;
  /** How the column is written to Excel (ERP-DEV-015): its cell kind and raw value
   *  (default: text of exportValue / dataIndex). */
  excel?: { kind: CellKind; value?: (row: T) => string | number | null | undefined };
}

/** Excel downloads of a paged list (ERP-DEV-015). */
export interface ExcelExport<T> {
  /** Module name: file name and sheet name ("Purchases" -> Purchases_All_2026-12-09_1530.xlsx). */
  module: string;
  /** Every row matching the current filters and sort ("Download All"). */
  fetchAll: (onProgress: (loaded: number, total: number) => void) => Promise<T[]>;
  /** Lines above the column titles of the Excel file. */
  heading?: string[];
}

/** The collapsible filter panel of a paged list (ERP-DEV-012). */
export interface FilterPanel {
  content: ReactNode;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Applied filters (for the badge and the empty-result message). */
  activeCount: number;
  onSearch: () => void;
  onReset: () => void;
}

export interface QueryState {
  page: number;
  pageSize: number;
  sortBy?: string;
  sortDir?: "asc" | "desc";
}

interface Props<T> {
  rowKey: string;
  columns: DataColumn<T>[];
  data: T[];
  loading?: boolean;
  total: number;
  query: QueryState;
  onQueryChange: (q: QueryState) => void;
  search: string;
  onSearchChange: (s: string) => void;
  searchPlaceholder?: string;
  leftToolbar?: ReactNode;
  rightToolbar?: ReactNode;
  /** Optional filter controls; when provided a "Filters" button reveals them. */
  filterContent?: ReactNode;
  exportName?: string;
  /** Printed under the title on Print / PDF (the period or filters of a report). */
  printSubtitle?: string;
  /** Paged mode (the four list screens): page sizes offered; the first is the default. */
  pageSizes?: readonly number[];
  excel?: ExcelExport<T>;
  /** The user may read this list but not download or print it. */
  noExport?: boolean;
  filterPanel?: FilterPanel;
  /** Controlled column visibility (remembered by the screen). */
  hiddenColumns?: string[];
  onHiddenColumnsChange?: (hidden: string[]) => void;
  /** Shown when there are no rows (default: a message that depends on the filters). */
  emptyText?: ReactNode;
  /** Optional row checkboxes (antd `rowSelection`), e.g. to print tags for the selected rows. */
  rowSelection?: TableProps<T>["rowSelection"];
}

/** Every column sorts on a header click (owner 2026-12-20) except S.No, Action and those marked
 *  ``sorter: false``. The server filters, sorts and pages (lists,
 *  reports and ledgers alike), so the page and every export follow the sort. */
export function isSortable<T>(c: DataColumn<T>): boolean {
  return c.sorter !== false && c.key !== "sno" && c.key !== "action";
}

function cellText<T>(col: DataColumn<T>, row: T, index: number): string {
  if (col.exportValue) return col.exportValue(row);
  if (col.dataIndex) {
    const v = (row as Record<string, unknown>)[col.dataIndex];
    return v == null ? "" : String(v);
  }
  // Computed columns (e.g. S.No) export their rendered value when it is plain text.
  const r = col.render?.(row, index);
  return typeof r === "string" || typeof r === "number" ? String(r) : "";
}

/**
 * A fallback column width based on the header text. A fixed-header (scroll.y)
 * table uses table-layout:fixed, so columns without a width collapse and wrap
 * the header character-by-character; this keeps each column at least as wide as
 * its title.
 */
export function estimateColWidth(title: string): number {
  const len = (title ?? "").length;
  return Math.min(220, Math.max(96, Math.round(len * 7.5 + 34)));
}

export function DataTable<T extends object>({
  rowKey,
  columns,
  data,
  loading,
  total,
  query,
  onQueryChange,
  search,
  onSearchChange,
  searchPlaceholder = "Search…",
  leftToolbar,
  rightToolbar,
  filterContent,
  exportName = "export",
  printSubtitle,
  pageSizes,
  excel,
  noExport = false,
  filterPanel,
  hiddenColumns,
  onHiddenColumnsChange,
  emptyText,
  rowSelection,
}: Props<T>) {
  const paged = Boolean(pageSizes?.length);
  const { message } = App.useApp();
  const [ownHidden, setOwnHidden] = useState<string[]>(() => columns.filter((c) => c.defaultHidden).map((c) => c.key));
  const hidden = hiddenColumns ?? ownHidden;
  const setHidden = (h: string[]) => (onHiddenColumnsChange ? onHiddenColumnsChange(h) : setOwnHidden(h));
  const [exporting, setExporting] = useState<"Page" | "All" | null>(null);
  // The search box follows the applied search (e.g. cleared by Reset).
  const [draftSearch, setDraftSearch] = useState(search);
  useEffect(() => { setDraftSearch(search); }, [search]);

  // --- Infinite scroll: fetch fixed-size pages (server-side) and APPEND them ---
  // `data` is the current page from the server; `rows` accumulates pages 1..N so
  // each scroll loads only the next 50 records (never the whole set again).
  const BATCH = 50;
  const wrapRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLElement | null>(null);
  const [rows, setRows] = useState<T[]>(data);
  useEffect(() => {
    if (loading) return;
    if (paged) { setRows(data); return; }
    if (query.page <= 1) setRows(data);
    else setRows((prev) => [...prev.slice(0, (query.page - 1) * BATCH), ...data]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, loading]);
  const live = useRef({ loading, len: rows.length, total, query, onQueryChange });
  live.current = { loading, len: rows.length, total, query, onQueryChange };

  // Table body height: the window minus the sticky shell header and the page chrome
  // above/below the table (256px, as before the header became two rows on desktop).
  const [scrollY, setScrollY] = useState(() =>
    typeof window !== "undefined" ? Math.max(320, window.innerHeight - currentHeaderHeight() - 256) : 480,
  );
  useEffect(() => {
    const onResize = () => setScrollY(Math.max(320, window.innerHeight - currentHeaderHeight() - 256));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Load reasonable batches, never the tiny default page size.
  useEffect(() => {
    if (paged) return;
    if (query.pageSize !== BATCH) onQueryChange({ ...query, page: 1, pageSize: BATCH });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // When the result set changes (search / sort), reset the window to the top.
  const resetSig = `${search}|${query.sortBy ?? ""}|${query.sortDir ?? ""}`;
  const prevSig = useRef(resetSig);
  useEffect(() => {
    if (paged) return;
    if (prevSig.current !== resetSig) {
      prevSig.current = resetSig;
      if (query.pageSize !== BATCH || query.page !== 1) {
        onQueryChange({ ...query, page: 1, pageSize: BATCH });
      }
      bodyRef.current?.scrollTo?.({ top: 0 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resetSig]);

  // Attach a scroll listener to the AntD table body once it exists.
  useEffect(() => {
    if (paged) return;
    const el = wrapRef.current?.querySelector(".ant-table-body") as HTMLElement | null;
    if (!el) return;
    bodyRef.current = el;
    const onScroll = () => {
      const s = live.current;
      // Only ask for the next page once the current one has arrived.
      if (s.loading || s.len >= s.total || s.len < s.query.page * BATCH) return;
      if (el.scrollTop + el.clientHeight >= el.scrollHeight - 140) {
        s.onQueryChange({ ...s.query, page: s.query.page + 1, pageSize: BATCH });
      }
    };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => el.removeEventListener("scroll", onScroll);
  }, []);

  const visibleColumns = useMemo(
    () => columns.filter((c) => !hidden.includes(c.key)),
    [columns, hidden],
  );

  // Paged mode: S.No and other index-based cells count from the first row of the page.
  const offset = paged ? (query.page - 1) * query.pageSize : 0;

  // The row actions (gear) sit first, at the far left and kept in view (owner 2026-12-20).
  const ordered = [...visibleColumns.filter((c) => c.key === "action"), ...visibleColumns.filter((c) => c.key !== "action")];
  const antColumns: ColumnsType<T> = ordered.map((c) => ({
    key: c.key,
    title: c.key === "action" ? <ActionHeader /> : c.title,
    dataIndex: c.dataIndex,
    width: c.key === "action" ? Math.max(ACTION_COLUMN_WIDTH, c.width ?? 0) : c.width ?? estimateColWidth(c.title),
    align: c.key === "action" ? ("center" as const) : c.align,
    fixed: c.key === "action" ? ("left" as const) : undefined,
    sorter: isSortable(c) ? true : undefined,
    sortOrder:
      isSortable(c) && query.sortBy === c.key
        ? query.sortDir === "asc"
          ? ("ascend" as const)
          : ("descend" as const)
        : null,
    // `i` is the row's position in the whole loaded list (for S.No).
    render: c.render ? (_v: unknown, row: T, i: number) => c.render!(row, offset + i) : undefined,
  }));

  /** Excel: the visible columns in display order, without action columns. */
  async function download(type: "Page" | "All") {
    if (!excel || exporting) return;          // never two downloads at once
    const key = "excel-download";
    setExporting(type);
    try {
      const mod = await import("@/core/listExport");     // loaded only when downloading
      try {
        let list: T[];
        if (type === "Page") {
          list = rows;
        } else {
          message.loading({ key, content: "Preparing the download…", duration: 0 });
          list = await excel.fetchAll((loaded, all) =>
            message.loading({ key, content: `Reading ${loaded.toLocaleString("en-IN")} of ${all.toLocaleString("en-IN")} records…`, duration: 0 }));
        }
        if (list.length === 0) {
          message.info({ key, content: "There are no records to download for the current filters." });
          return;
        }
        const start = type === "Page" ? offset : 0;
        const cols = visibleColumns.filter((c) => c.key !== "action").map((c) => ({
          key: c.key,
          title: c.title,
          kind: c.excel?.kind ?? (c.key === "sno" ? "int" as const : "text" as const),
          value: (row: T, i: number) => (c.excel?.value ? c.excel.value(row) : cellText(c, row, start + i)),
        }));
        const bytes = mod.workbookBytes(excel.module, cols, list, excel.heading);
        mod.saveFile(bytes, mod.exportFileName(excel.module, type));
        message.success({ key, content: `Downloaded ${list.length.toLocaleString("en-IN")} record${list.length === 1 ? "" : "s"} to Excel.` });
      } catch (e) {
        message.error({ key, content: e instanceof mod.ExportError ? e.message : `The download failed: ${errorMessage(e)}`, duration: 6 });
      }
    } catch (e) {
      message.error({ key, content: `The download could not start: ${errorMessage(e)}` });
    } finally {
      setExporting(null);
    }
  }

  const excelButtons = excel && !noExport && (
    <Space wrap size={8}>
      <Tooltip title="The rows on this page, with the columns shown">
        <Button icon={<FileExcelOutlined />} loading={exporting === "Page"} disabled={exporting !== null || loading}
          onClick={() => download("Page")}>Download Page</Button>
      </Tooltip>
      <Tooltip title="Every row matching the filters, with the columns shown">
        <Button icon={<FileExcelOutlined />} loading={exporting === "All"} disabled={exporting !== null || loading}
          onClick={() => download("All")}>Download All</Button>
      </Tooltip>
      <Dropdown trigger={["click"]} disabled={exporting !== null || loading} menu={{ items: [
        { key: "page", label: "PDF of this page", onClick: () => void pdf("Page") },
        { key: "all", label: "PDF of all rows", onClick: () => void pdf("All") },
      ] }}>
        <Button icon={<FilePdfOutlined />}>PDF <DownOutlined style={{ fontSize: 10 }} /></Button>
      </Dropdown>
      <Button icon={<PrinterOutlined />} onClick={printTable}>Print</Button>
    </Space>
  );

  function exportCsv() {
    const cols = visibleColumns.filter((c) => c.key !== "action");
    const header = cols.map((c) => `"${c.title}"`).join(",");
    const lines = rows.map((row, i) =>
      cols.map((c) => `"${cellText(c, row, i).replace(/"/g, '""')}"`).join(","),
    );
    const csv = [header, ...lines].join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${exportName}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  /** Print / PDF (owner 2026-12-20): the visible columns in the shared document layout with the shop header.
   *  Values are formatted like the Excel cells (money 2 dp, weights 3 dp, dates dd-mm-yyyy). */
  function printDoc(list: T[], start: number) {
    const cols = visibleColumns.filter((c) => c.key !== "action");
    const kindOf = (c: DataColumn<T>): PrintKind => c.excel?.kind ?? (c.key === "sno" ? "int" : "text");
    return {
      title: exportName,
      subtitle: printSubtitle,
      columns: cols.map((c) => ({ title: c.title, align: c.align ?? alignOf(kindOf(c)) })),
      rows: list.map((row, i) => cols.map((c) => (c.excel?.value
        ? formatCell(kindOf(c), c.excel.value(row)) : cellText(c, row, start + i)))),
    };
  }

  function printTable() {
    void openPrintWindow("print").show(printDoc(rows, offset));
  }

  async function pdf(type: "Page" | "All") {
    const win = openPrintWindow("pdf");
    if (!win.window) {
      message.error("Allow pop-ups for this site to save the PDF.");
      return;
    }
    if (type === "Page" || !excel) {
      await win.show(printDoc(rows, offset));
      return;
    }
    const key = "pdf-download";
    setExporting("All");
    try {
      message.loading({ key, content: "Preparing the PDF…", duration: 0 });
      const list = await excel.fetchAll((loaded, all) =>
        message.loading({ key, content: `Reading ${loaded.toLocaleString("en-IN")} of ${all.toLocaleString("en-IN")} records…`, duration: 0 }));
      await win.show(printDoc(list, 0));
      message.success({ key, content: "Choose “Save as PDF” in the print dialog." });
    } catch (e) {
      win.close();
      message.error({ key, content: `The PDF could not be prepared: ${errorMessage(e)}`, duration: 6 });
    } finally {
      setExporting(null);
    }
  }

  const columnChooser = (
    <div
      style={{
        padding: "10px 12px",
        maxHeight: 340,
        overflow: "auto",
        minWidth: 220,
        background: "#ffffff",
        border: "1px solid #E7EBE8",
        borderRadius: 10,
        boxShadow: "0 6px 24px rgba(16,40,32,0.14)",
      }}
    >
      <div style={{ fontSize: 12, fontWeight: 600, color: "#5B6B63", marginBottom: 8 }}>
        Show / hide columns
      </div>
      <Checkbox.Group
        value={columns.filter((c) => !hidden.includes(c.key)).map((c) => c.key)}
        onChange={(checked) =>
          setHidden(
            columns
              .filter((c) => !c.alwaysVisible && !checked.includes(c.key))
              .map((c) => c.key),
          )
        }
      >
        <Space direction="vertical" size={6}>
          {columns
            .filter((c) => c.key !== "action")
            .map((c) => (
              <Checkbox key={c.key} value={c.key} disabled={c.alwaysVisible}>
                {c.title}
              </Checkbox>
            ))}
        </Space>
      </Checkbox.Group>
    </div>
  );

  const paginate = (q: QueryState) => {
    onQueryChange(q);
    bodyRef.current?.scrollTo?.({ top: 0 });
  };

  const filterToggle = filterPanel && (
    <Badge count={filterPanel.activeCount} size="small" color="#0f766e" offset={[-4, 2]}>
      <Button icon={<FilterOutlined />} onClick={() => filterPanel.onOpenChange(!filterPanel.open)}>
        Filters {filterPanel.open ? <UpOutlined style={{ fontSize: 10 }} /> : <DownOutlined style={{ fontSize: 10 }} />}
      </Button>
    </Badge>
  );

  /** Paged mode: the filter area. Its top row (always shown) holds the Excel downloads;
   *  the fields and the Search / Reset buttons fold away. */
  const filterArea = paged && (filterPanel || excelButtons) && (
    <div style={{ border: "1px solid #E7EBE8", borderRadius: 10, background: "#FAFCFB", marginBottom: 14 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, padding: "8px 12px" }}>
        <Space wrap size={8}>
          {filterToggle}
          {filterPanel && filterPanel.activeCount > 0 && (
            <span style={{ color: "#5B6B63", fontSize: 12 }}>
              {filterPanel.activeCount} filter{filterPanel.activeCount === 1 ? "" : "s"} applied
            </span>
          )}
        </Space>
        {excelButtons}
      </div>
      {filterPanel?.open && (
        <form
          style={{ borderTop: "1px solid #E7EBE8", padding: "12px 12px 4px" }}
          onSubmit={(e) => { e.preventDefault(); filterPanel.onSearch(); }}
        >
          {filterPanel.content}
          <Space style={{ margin: "4px 0 10px" }}>
            <Button type="primary" htmlType="submit" icon={<SearchOutlined />}>Search</Button>
            <Button icon={<ReloadOutlined />} onClick={filterPanel.onReset}>Reset</Button>
          </Space>
        </form>
      )}
    </div>
  );

  const filtered = (filterPanel?.activeCount ?? 0) > 0 || search.trim() !== "";
  const emptyMessage = emptyText ?? (filtered
    ? "No records match the current search and filters. Change or reset the filters to see more."
    : "No records yet.");

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 12,
          marginBottom: 14,
        }}
      >
        <Space wrap>
          {!excel && !noExport && (
            <Dropdown
              trigger={["click"]}
              placement="bottomLeft"
              menu={{
                items: [
                  { key: "print", icon: <PrinterOutlined />, label: "Print", onClick: printTable },
                  { key: "pdf", icon: <FilePdfOutlined />, label: "Save as PDF", onClick: () => void pdf("Page") },
                  { key: "csv", icon: <DownloadOutlined />, label: "Export CSV (Excel)", onClick: exportCsv },
                ],
              }}
            >
              <Button icon={<DownloadOutlined />}>
                Export <DownOutlined style={{ fontSize: 10 }} />
              </Button>
            </Dropdown>
          )}
          <Dropdown
            dropdownRender={() => columnChooser}
            trigger={["click"]}
            placement="bottomLeft"
          >
            <Button icon={<SettingOutlined />}>Columns</Button>
          </Dropdown>
          {filterContent && (
            <Dropdown trigger={["click"]} placement="bottomLeft" dropdownRender={() => (
              <div style={{ padding: 14, minWidth: 260, background: "#fff", border: "1px solid #E7EBE8", borderRadius: 10, boxShadow: "0 6px 24px rgba(16,40,32,0.14)" }}>
                {filterContent}
              </div>
            )}>
              <Button icon={<FilterOutlined />}>Filters</Button>
            </Dropdown>
          )}
          {leftToolbar}
        </Space>
        <Space wrap>
          <Input
            allowClear
            prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
            placeholder={searchPlaceholder}
            value={draftSearch}
            onChange={(e) => {
              setDraftSearch(e.target.value);
              if (!e.target.value) onSearchChange("");
            }}
            onPressEnter={() => onSearchChange(draftSearch.trim())}
            style={{ width: 280 }}
          />
          {rightToolbar}
        </Space>
      </div>

      {filterArea}

      <div ref={wrapRef}>
        <Table<T>
          rowKey={rowKey}
          rowSelection={rowSelection}
          columns={antColumns}
          dataSource={rows}
          loading={paged ? loading : loading && query.page <= 1}
          size="middle"
          scroll={{ x: "max-content", y: scrollY }}
          locale={{ emptyText: loading ? " " : emptyMessage }}
          pagination={
            paged
              ? {
                  current: query.page,
                  pageSize: query.pageSize,
                  total,
                  showSizeChanger: true,
                  pageSizeOptions: pageSizes!.map(String),
                  showTotal: (t, [from, to]) =>
                    `${from.toLocaleString("en-IN")}–${to.toLocaleString("en-IN")} of ${t.toLocaleString("en-IN")} record${t === 1 ? "" : "s"}`,
                  position: ["bottomRight"],
                }
              : false
          }
          footer={
            !paged && total > 0
              ? () => (
                  <div style={{ textAlign: "center", color: "#7C8A83", fontSize: 12 }}>
                    {rows.length >= total
                      ? `All ${total} record${total === 1 ? "" : "s"} loaded`
                      : loading
                        ? "Loading more…"
                        : `Showing ${rows.length} of ${total} — scroll for more`}
                  </div>
                )
              : undefined
          }
          onChange={(pag, _filters, sorter, extra) => {
            if (paged) {
              if (extra.action === "paginate") {
                const size = pag.pageSize ?? query.pageSize;
                // A new page size starts again at page 1.
                paginate({ ...query, pageSize: size, page: size !== query.pageSize ? 1 : pag.current ?? 1 });
                return;
              }
              if (extra.action !== "sort") return;
            }
            const s = Array.isArray(sorter) ? sorter[0] : sorter;
            const sortBy = s?.order ? String(s.columnKey ?? "") : undefined;
            const sortDir = s?.order ? (s.order === "ascend" ? "asc" : "desc") : undefined;
            if (paged) paginate({ page: 1, pageSize: query.pageSize, sortBy, sortDir });
            else onQueryChange({ page: 1, pageSize: BATCH, sortBy, sortDir });
          }}
        />
      </div>
    </div>
  );
}
