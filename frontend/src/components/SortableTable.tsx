/**
 * Ant Design's Table with every column sortable by a header click (owner 2026-12-20), for tables that
 * hold all their rows in the browser (reports, details, settings). A column sorts by its data field
 * when it has one, else by the text it shows (money, weights and dates compare as numbers and dates:
 * core/tableSort.ts). A column opts out with ``sorter: false``; the actions column (key "action"), columns without a title and
 * column groups are left alone. Data-entry grids, whose row order is the document's, use antd's Table.
 * Only for tables whose rows are all loaded (small settings tables, report summaries, a document's lines):
 * a paged table sorts on the server (``ServerPagedTable`` here, or ``DataTable``).
 */
import type { ReactNode } from "react";
import { Table as AntTable, type TableProps } from "antd";
import type { ColumnGroupType, ColumnType, ColumnsType } from "antd/es/table";
import type { SortOrder } from "antd/es/table/interface";
import { compareValues, displaySortValue, rawSortValue, textOf, type SortValue } from "@/core/tableSort";

function valueGetter<T>(col: ColumnType<T>): (row: T) => SortValue {
  const cache = new WeakMap<object, SortValue>();
  const field = col.dataIndex;
  return (row: T) => {
    if (row && typeof row === "object" && cache.has(row as object)) return cache.get(row as object);
    let v: SortValue = null;
    const raw = field == null ? undefined
      : Array.isArray(field) ? field.reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[String(k)], row)
        : (row as Record<string, unknown>)[String(field)];
    if (raw !== undefined && (typeof raw !== "object" || raw === null || "label" in raw || "name" in raw)) {
      v = rawSortValue(raw);
    } else if (col.render) {
      v = displaySortValue(textOf(col.render(raw as never, row, 0)));
    }
    if (row && typeof row === "object") cache.set(row as object, v);
    return v;
  };
}

/** The columns with a sorter added where they have none. */
export function withSorting<T>(columns: ColumnsType<T> | undefined): ColumnsType<T> | undefined {
  return columns?.map((c) => {
    if ((c as ColumnGroupType<T>).children) {
      return { ...c, children: withSorting((c as ColumnGroupType<T>).children) } as ColumnGroupType<T>;
    }
    const col = c as ColumnType<T>;
    if (col.sorter !== undefined || !col.title || col.key === "action" || (col.dataIndex == null && !col.render)) return col;
    const get = valueGetter(col);
    return {
      ...col,
      sorter: (a: T, b: T, order?: SortOrder) => {
        // antd reverses the result for "descend"; pre-reverse so empty cells stay last both ways.
        const c2 = compareValues(get(a), get(b), "asc");
        const ea = get(a) == null || get(a) === "", eb = get(b) == null || get(b) === "";
        return order === "descend" && ea !== eb ? -c2 : c2;
      },
      sortDirections: ["ascend", "descend"],
    };
  });
}

/** The row actions (gear, key "action") first, at the far left and kept in view (owner 2026-12-20). */
function actionsFirst<T>(columns: ColumnsType<T> | undefined): ColumnsType<T> | undefined {
  if (!columns) return columns;
  const isAction = (c: ColumnsType<T>[number]) => c.key === "action";
  return [...columns.filter(isAction).map((c) => ({ ...c, fixed: "left" as const })), ...columns.filter((c) => !isAction(c))];
}

function SortableTable<T extends object>(props: TableProps<T>) {
  return <AntTable<T> {...props} columns={withSorting(actionsFirst(props.columns))} />;
}

export interface SortState { key: string; dir: "asc" | "desc" }

/** The request parameters of a header sort (none when unsorted: the server's default order). */
export function sortParams(sort: SortState | null | undefined): { sort_by?: string; sort_dir?: "asc" | "desc" } {
  return sort ? { sort_by: sort.key, sort_dir: sort.dir } : {};
}

/**
 * A table the server pages and sorts (Expenses, Shop Metal Stock, Old Silver lists): a header click calls
 * ``onSortChange`` and the page asks the server again with ``sortParams(sort)``; the server filters, sorts
 * (empty values last, a fixed tie-break) and pages. A column sorts by its ``key`` (else its ``dataIndex``),
 * the server's sort key; a column with neither, the actions column and ``sorter: false`` do not sort.
 */
export function ServerPagedTable<T extends object>({ sort, onSortChange, page, pageSize, total, onPageChange,
  pageSizeOptions, showTotal, columns, ...props }: Omit<TableProps<T>, "pagination" | "onChange"> & {
  sort: SortState | null;
  onSortChange: (sort: SortState | null) => void;
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number, pageSize: number) => void;
  pageSizeOptions?: string[];
  showTotal?: (total: number) => ReactNode;
}) {
  const cols = actionsFirst(columns)?.map((c) => {
    const col = c as ColumnType<T>;
    const key = col.key ?? (typeof col.dataIndex === "string" ? col.dataIndex : undefined);
    if (col.sorter === false || !col.title || col.key === "action" || key == null) return { ...col, sorter: undefined };
    return { ...col, key, sorter: true, sortDirections: ["ascend", "descend"] as SortOrder[],
             sortOrder: sort?.key === String(key) ? (sort.dir === "asc" ? "ascend" : "descend") as SortOrder : null };
  });
  return (
    <AntTable<T> {...props} columns={cols}
      pagination={{ current: page, pageSize, total, showSizeChanger: true, pageSizeOptions, showTotal, onChange: onPageChange }}
      onChange={(_p, _f, sorter, extra) => {
        if (extra.action !== "sort") return;
        const s = Array.isArray(sorter) ? sorter[0] : sorter;
        onSortChange(s?.order && s.columnKey != null
          ? { key: String(s.columnKey), dir: s.order === "ascend" ? "asc" : "desc" } : null);
      }} />
  );
}

/** Drop-in for antd's Table (its Summary, Column and other statics included). */
export const Table = Object.assign(SortableTable, {
  Summary: AntTable.Summary, Column: AntTable.Column, ColumnGroup: AntTable.ColumnGroup,
  SELECTION_ALL: AntTable.SELECTION_ALL, SELECTION_COLUMN: AntTable.SELECTION_COLUMN,
  SELECTION_INVERT: AntTable.SELECTION_INVERT, SELECTION_NONE: AntTable.SELECTION_NONE,
  EXPAND_COLUMN: AntTable.EXPAND_COLUMN,
});
