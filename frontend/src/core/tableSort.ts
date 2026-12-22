/**
 * Column sorting for every table (owner 2026-12-20: "wherever we got tables, enable sorting when the
 * user clicks the header"). Pure: unit-tested with Node's runner.
 *
 * Values compare by kind: numbers (also money and weights as text: "₹1,23,456.00", "1.250 g",
 * balances "₹500.00 Dr" are negative, "Cr" positive), dates (dd-mm-yyyy, with an optional time),
 * yes/no, then text (case-insensitive, numbers inside text in numeric order: "PR2" before "PR10").
 * Empty cells always go last, whichever the direction.
 */
export type SortValue = string | number | boolean | null | undefined;
export type SortDir = "asc" | "desc";

const MONEYISH = /^(-)?₹?\s*(-)?([\d,]+(?:\.\d+)?)\s*(?:g|pcs|%)?\s*(Cr|Dr)?$/i;
const DMY = /^(\d{2})-(\d{2})-(\d{4})(?:[ ,]+(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(am|pm)?)?$/i;

/** A displayed cell text as a comparable value: a number, an ISO date-time, or the text itself. */
export function displaySortValue(text: string): SortValue {
  const t = text.replace(/\s+/g, " ").trim();
  if (t === "" || t === "—" || t === "-") return null;
  const m = MONEYISH.exec(t);
  if (m && /\d/.test(m[3])) {
    const n = Number(m[3].replace(/,/g, ""));
    const negative = !!(m[1] || m[2]) || (m[4] ?? "").toLowerCase() === "dr";
    return negative ? -n : n;
  }
  const d = DMY.exec(t);
  if (d) {
    let h = Number(d[4] ?? 0);
    const ap = (d[7] ?? "").toLowerCase();
    if (ap === "pm" && h < 12) h += 12;
    if (ap === "am" && h === 12) h = 0;
    return `${d[3]}-${d[2]}-${d[1]}T${String(h).padStart(2, "0")}:${d[5] ?? "00"}:${d[6] ?? "00"}`;
  }
  return t;
}

const isEmpty = (v: SortValue) => v == null || v === "";
const NUMERIC = /^-?\d+(\.\d+)?$/;

/** Ascending order of two non-empty values. */
function compareFilled(a: Exclude<SortValue, null | undefined>, b: Exclude<SortValue, null | undefined>): number {
  if (typeof a === "boolean" || typeof b === "boolean") return Number(a) - Number(b);
  if (typeof a === "number" && typeof b === "number") return a - b;
  const sa = String(a), sb = String(b);
  if (NUMERIC.test(sa) && NUMERIC.test(sb)) return Number(sa) - Number(sb);
  if (typeof a === "number" || typeof b === "number") return typeof a === "number" ? -1 : 1;
  return sa.localeCompare(sb, "en-IN", { numeric: true, sensitivity: "base" });
}

/** Compare for the given direction; empty values last either way. */
export function compareValues(a: SortValue, b: SortValue, dir: SortDir = "asc"): number {
  const ea = isEmpty(a), eb = isEmpty(b);
  if (ea || eb) return ea === eb ? 0 : ea ? 1 : -1;
  const c = compareFilled(a as string, b as string);
  return dir === "asc" ? c : -c;
}

/** The rows sorted by ``value`` (stable: equal values keep their order). */
export function sortRows<T>(rows: readonly T[], value: (row: T) => SortValue, dir: SortDir): T[] {
  return rows.map((row, i) => ({ row, i, v: value(row) }))
    .sort((x, y) => compareValues(x.v, y.v, dir) || x.i - y.i)
    .map((x) => x.row);
}

/** The visible text of a rendered cell (a string, a number or React elements), for sorting. */
export function textOf(node: unknown): string {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join(" ");
  if (typeof node === "object" && "props" in (node as object)) {
    const props = (node as { props?: { children?: unknown; title?: unknown } }).props ?? {};
    return textOf(props.children ?? (typeof props.title === "string" ? props.title : ""));
  }
  return "";
}

/** A raw field value (from the data) as a sort value: numbers and decimal strings stay numbers. */
export function rawSortValue(v: unknown): SortValue {
  if (v == null) return null;
  if (typeof v === "number" || typeof v === "boolean") return v;
  if (typeof v === "string") return v.trim() === "" ? null : v;
  if (typeof v === "object" && v && "label" in v) return String((v as { label: unknown }).label ?? "");
  if (typeof v === "object" && v && "name" in v) return String((v as { name: unknown }).name ?? "");
  return null;
}
