/**
 * List downloads as Excel (ERP-DEV-015): "Download Page" and "Download All".
 *
 * - Only the columns shown, in their display order; action columns are left out.
 * - Each column says how its cells are written (number, money, weight, date or text).
 * - "Download All" reads every matching row page by page (2000 per request, one request at a
 *   time) with the list's own filters and sort. The backend sorts with the id last, so pages
 *   never overlap. If the row count changes while reading, or a row comes twice or is
 *   missing, the download stops with a message: an incomplete file is never offered as
 *   complete.
 */
import { buildXlsx, type CellKind, type CellValue, type SheetColumn } from "./xlsx.ts";

export interface ExportColumn<T> {
  key: string;
  title: string;
  kind: CellKind;
  /** The raw value of the cell (number or ISO date as a string is fine). */
  value: (row: T, index: number) => string | number | null | undefined;
}

export type ExportType = "Page" | "All";

/** Most rows one download may hold (about 30 MB of sheet XML); narrow the filters beyond. */
export const MAX_EXPORT_ROWS = 100_000;
/** Rows read per request by "Download All" (the backend maximum). */
export const EXPORT_PAGE_SIZE = 2000;

export class ExportError extends Error {}

/** `Module_ExportType_YYYY-MM-DD_HHmm.xlsx`, in local time. */
export function exportFileName(module: string, type: ExportType, now: Date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, "0");
  const safe = module.replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "Export";
  return `${safe}_${type}_${now.getFullYear()}-${p(now.getMonth() + 1)}-${p(now.getDate())}_${p(now.getHours())}${p(now.getMinutes())}.xlsx`;
}

/** "2026-12-09" or "2026-12-09T10:30:00" -> a local Date; anything else -> null. */
export function parseIsoDate(v: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(v.trim());
  if (!m) return null;
  const [, y, mo, d, h, mi, s] = m;
  if (h !== undefined && /[zZ]|[+-]\d{2}:?\d{2}$/.test(v.trim())) {
    const parsed = new Date(v);                    // a timestamp with a zone: show local time
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }
  const out = new Date(Number(y), Number(mo) - 1, Number(d), Number(h ?? 0), Number(mi ?? 0), Number(s ?? 0));
  return Number.isNaN(out.getTime()) ? null : out;
}

/** A raw value as the cell its column's kind asks for. */
export function toCell(kind: CellKind, raw: string | number | null | undefined): CellValue {
  if (raw === null || raw === undefined) return null;
  if (kind === "date" || kind === "datetime") {
    if (typeof raw === "number") return raw;
    return parseIsoDate(raw) ?? (raw.trim() === "" ? null : raw);
  }
  if (kind === "text") return String(raw);
  if (typeof raw === "number") return raw;
  const t = raw.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) ? n : raw;                // a non-number stays visible as text
}

export function workbookBytes<T>(sheetName: string, columns: ExportColumn<T>[], rows: T[], heading?: string[]): Uint8Array {
  const sheetColumns: SheetColumn[] = columns.map((c) => ({ title: c.title, kind: c.kind }));
  const cells = rows.map((row, i) => columns.map((c) => toCell(c.kind, c.value(row, i))));
  return buildXlsx({ sheetName, columns: sheetColumns, rows: cells, heading });
}

export interface PageResult<T> { items: T[]; total: number }

/**
 * Every row matching the current filters, read one page at a time. Throws ExportError when
 * the result would be too large or the rows changed while they were read.
 */
export async function fetchAllRows<T>(
  fetchPage: (page: number, pageSize: number) => Promise<PageResult<T>>,
  idOf: (row: T) => string | number,
  opts: { pageSize?: number; maxRows?: number; onProgress?: (loaded: number, total: number) => void } = {},
): Promise<T[]> {
  const pageSize = opts.pageSize ?? EXPORT_PAGE_SIZE;
  const maxRows = opts.maxRows ?? MAX_EXPORT_ROWS;
  const first = await fetchPage(1, pageSize);
  const total = first.total;
  if (total > maxRows) {
    throw new ExportError(`${total.toLocaleString("en-IN")} records match: more than ${maxRows.toLocaleString("en-IN")} cannot be downloaded at once. Narrow the filters and try again.`);
  }
  const rows = [...first.items];
  opts.onProgress?.(rows.length, total);
  for (let page = 2; (page - 1) * pageSize < total; page++) {
    const next = await fetchPage(page, pageSize);
    if (next.total !== total) {
      throw new ExportError("The records changed while they were being downloaded (some were added or removed). Nothing was saved; please try again.");
    }
    rows.push(...next.items);
    opts.onProgress?.(rows.length, total);
  }
  const ids = new Set(rows.map(idOf));
  if (rows.length !== total || ids.size !== total) {
    throw new ExportError(`Expected ${total} records but received ${ids.size} different ones. Nothing was saved; please try again.`);
  }
  return rows;
}

/** Offer bytes as a file download. */
export function saveFile(bytes: Uint8Array, fileName: string): void {
  const blob = new Blob([bytes], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = fileName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
