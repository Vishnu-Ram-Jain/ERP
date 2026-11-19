import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Button, Checkbox, Dropdown, Input, Space, Table } from "antd";
import type { ColumnsType } from "antd/es/table";
import { escapeHtml } from "@/core/html";
import { currentHeaderHeight } from "@/components/navigation/layoutMetrics";
import {
  DownloadOutlined,
  DownOutlined,
  FilterOutlined,
  PrinterOutlined,
  SearchOutlined,
  SettingOutlined,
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
}: Props<T>) {
  const [hidden, setHidden] = useState<string[]>([]);

  // --- Infinite scroll: fetch fixed-size pages (server-side) and APPEND them ---
  // `data` is the current page from the server; `rows` accumulates pages 1..N so
  // each scroll loads only the next 50 records (never the whole set again).
  const BATCH = 50;
  const wrapRef = useRef<HTMLDivElement>(null);
  const bodyRef = useRef<HTMLElement | null>(null);
  const [rows, setRows] = useState<T[]>(data);
  useEffect(() => {
    if (loading) return;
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
    if (query.pageSize !== BATCH) onQueryChange({ ...query, page: 1, pageSize: BATCH });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // When the result set changes (search / sort), reset the window to the top.
  const resetSig = `${search}|${query.sortBy ?? ""}|${query.sortDir ?? ""}`;
  const prevSig = useRef(resetSig);
  useEffect(() => {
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

  const antColumns: ColumnsType<T> = visibleColumns.map((c) => ({
    key: c.key,
    title: c.title,
    dataIndex: c.dataIndex,
    width: c.width ?? estimateColWidth(c.title),
    align: c.align,
    sorter: c.sorter ? true : undefined,
    sortOrder:
      c.sorter && query.sortBy === c.key
        ? query.sortDir === "asc"
          ? ("ascend" as const)
          : ("descend" as const)
        : null,
    // `i` is the row's position in the whole loaded list (for S.No).
    render: c.render ? (_v: unknown, row: T, i: number) => c.render!(row, i) : undefined,
  }));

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

  function printTable() {
    const cols = visibleColumns.filter((c) => c.key !== "action");
    const head = cols.map((c) => `<th>${escapeHtml(c.title)}</th>`).join("");
    const body = rows
      .map(
        (row, i) =>
          `<tr>${cols.map((c) => `<td>${escapeHtml(cellText(c, row, i))}</td>`).join("")}</tr>`,
      )
      .join("");
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.write(
      `<html><head><title>${escapeHtml(exportName)}</title>
      <style>body{font-family:Arial;padding:16px}table{border-collapse:collapse;width:100%}
      th,td{border:1px solid #ccc;padding:6px 8px;font-size:12px;text-align:left}
      th{background:#f0fdfa}</style></head>
      <body><h3>${escapeHtml(exportName)}</h3><table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></body></html>`,
    );
    w.document.close();
    w.focus();
    w.print();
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
          <Dropdown
            trigger={["click"]}
            placement="bottomLeft"
            menu={{
              items: [
                { key: "print", icon: <PrinterOutlined />, label: "Print", onClick: printTable },
                { key: "csv", icon: <DownloadOutlined />, label: "Export CSV (Excel)", onClick: exportCsv },
              ],
            }}
          >
            <Button icon={<DownloadOutlined />}>
              Export <DownOutlined style={{ fontSize: 10 }} />
            </Button>
          </Dropdown>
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
            defaultValue={search}
            onChange={(e) => { if (!e.target.value) onSearchChange(""); }}
            onPressEnter={(e) => onSearchChange((e.target as HTMLInputElement).value)}
            style={{ width: 280 }}
          />
          {rightToolbar}
        </Space>
      </div>

      <div ref={wrapRef}>
        <Table<T>
          rowKey={rowKey}
          columns={antColumns}
          dataSource={rows}
          loading={loading && query.page <= 1}
          size="middle"
          scroll={{ x: "max-content", y: scrollY }}
          pagination={false}
          footer={
            total > 0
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
          onChange={(_pag, _filters, sorter) => {
            const s = Array.isArray(sorter) ? sorter[0] : sorter;
            const sortBy = s?.order ? String(s.columnKey ?? "") : undefined;
            const sortDir = s?.order ? (s.order === "ascend" ? "asc" : "desc") : undefined;
            onQueryChange({ page: 1, pageSize: BATCH, sortBy, sortDir });
          }}
        />
      </div>
    </div>
  );
}
