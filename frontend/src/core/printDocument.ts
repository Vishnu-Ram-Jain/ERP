/**
 * Printed reports and lists (owner 2026-12-20): one document layout for every Print and PDF
 * button. The shop header (name, address, GSTIN from Bill Print Configuration), the report
 * title, its period or filters and the print time, then the table, with page numbers.
 * PDF uses the same document: the browser's print dialog saves it ("Save as PDF"), so no PDF
 * library is added. The HTML builder is pure (unit-tested); every value is escaped.
 */
import { escapeHtml } from "./html.ts";

const SHOP_FALLBACK = "Mayuri 360";

export interface ShopHeader {
  /** With several branches: whose figures a report shows. */
  scope?: string;
  name: string;
  address: string;
  gstin: string;
  has_logo?: boolean;
  /** The invoice logo as a data: URL, read by the browser (core/printWindow.ts); never from the API body. */
  logo?: string | null;
}

/** Only an image data: URL is ever put into a printed page. */
const safeLogo = (v?: string | null) => (v && /^data:image\/(png|jpe?g|gif|webp);base64,[A-Za-z0-9+/=]+$/.test(v) ? v : "");

/** CSS of the shared shop header (shopHeadHtml). */
export const SHOP_HEAD_CSS = `.shophead { display: flex; gap: 12px; align-items: center; border-bottom: 2px solid #111; padding-bottom: 6px; }
.shophead img { max-height: 60px; max-width: 130px; } .shophead .sh-main { flex: 1; }
.shophead .sh-name { font-size: 20px; font-weight: 700; color: #111; } .shophead .sh-addr { font-size: 11px; color: #222; white-space: pre-line; }
.shophead .sh-right { text-align: right; font-size: 11px; color: #444; }`;

/**
 * The shop header of every printed report, list and statement (owner 2026-12-22): the same
 * branding as the Tax Invoice and receipts — logo, shop name, address, GSTIN — with `right`
 * (already-escaped HTML) on the right. Every value is escaped.
 */
export function shopHeadHtml(shop: ShopHeader | null, right = ""): string {
  const e = escapeHtml;
  const name = shop?.name?.trim() || SHOP_FALLBACK;
  const logo = safeLogo(shop?.logo);
  return `<div class="shophead">${logo ? `<img src="${logo}" alt="">` : ""}<div class="sh-main"><div class="sh-name">${e(name)}</div>`
    + (shop?.address?.trim() ? `<div class="sh-addr">${e(shop.address.trim())}</div>` : "")
    + (shop?.gstin?.trim() ? `<div class="sh-addr">GSTIN: <b>${e(shop.gstin.trim())}</b></div>` : "")
    + `</div>${right ? `<div class="sh-right">${right}</div>` : ""}</div>`;
}

export type PrintAlign = "left" | "right" | "center";
export type PrintKind = "text" | "money" | "weight" | "int" | "number" | "date" | "datetime";

export interface PrintColumn {
  title: string;
  align?: PrintAlign;
}

export interface PrintDoc {
  title: string;
  /** Period, filters, "As of …". */
  subtitle?: string;
  columns: PrintColumn[];
  rows: string[][];
  /** Summary figures printed above the table. */
  summary?: [string, string][];
}


const pad = (n: number) => String(n).padStart(2, "0");

/** dd-mm-yyyy (dates) / dd-mm-yyyy hh:mm (times), as on the screens. */
function dateText(v: string, withTime: boolean): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(v);
  if (!m) return v;
  if (!withTime) return `${m[3]}-${m[2]}-${m[1]}`;
  const d = new Date(v);
  if (Number.isNaN(d.getTime())) return `${m[3]}-${m[2]}-${m[1]}`;
  return `${pad(d.getDate())}-${pad(d.getMonth() + 1)}-${d.getFullYear()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** A cell as printed: money 2 dp and weights 3 dp in Indian grouping, dates dd-mm-yyyy. The value
 *  is the API's own string, so nothing is recalculated. */
export function formatCell(kind: PrintKind, v: string | number | Date | null | undefined): string {
  if (v == null || v === "") return "";
  if (v instanceof Date) return dateText(v.toISOString(), kind === "datetime");
  if (kind === "date" || kind === "datetime") return dateText(String(v), kind === "datetime");
  const n = Number(v);
  if (Number.isNaN(n)) return String(v);
  if (kind === "money") return n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (kind === "weight") return n.toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
  if (kind === "int") return n.toLocaleString("en-IN", { maximumFractionDigits: 0 });
  return String(v);
}

export const alignOf = (kind: PrintKind): PrintAlign =>
  (kind === "money" || kind === "weight" || kind === "int" || kind === "number" ? "right" : "left");

export function printedAt(now = new Date()): string {
  return `${pad(now.getDate())}-${pad(now.getMonth() + 1)}-${now.getFullYear()} ${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

/** A document from the same columns as an Excel download (title, cell kind, raw value). */
export function exportDoc<T>(title: string, subtitle: string | undefined,
  columns: { title: string; kind: PrintKind; value: (row: T, index: number) => string | number | Date | null | undefined }[],
  rows: T[]): PrintDoc {
  return {
    title, subtitle,
    columns: columns.map((c) => ({ title: c.title, align: alignOf(c.kind) })),
    rows: rows.map((r, i) => columns.map((c) => formatCell(c.kind, c.value(r, i)))),
  };
}

/** The whole printable document. */
export function reportHtml(doc: PrintDoc, shop: ShopHeader | null, at: string): string {
  const e = escapeHtml;
  const name = shop?.name?.trim() || SHOP_FALLBACK;
  const al = (a?: PrintAlign) => (a && a !== "left" ? ` style="text-align:${a}"` : "");
  const head = doc.columns.map((c) => `<th${al(c.align)}>${e(c.title)}</th>`).join("");
  const body = doc.rows.length
    ? doc.rows.map((r) => `<tr>${r.map((v, i) => `<td${al(doc.columns[i]?.align)}>${e(v)}</td>`).join("")}</tr>`).join("")
    : `<tr><td colspan="${doc.columns.length || 1}" class="empty">No records.</td></tr>`;
  const summary = doc.summary?.length
    ? `<table class="summary"><tr>${doc.summary.map(([k, v]) => `<td><span>${e(k)}</span><b>${e(v)}</b></td>`).join("")}</tr></table>`
    : "";
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${e(doc.title)}</title><style>
@page { size: A4 ${doc.columns.length > 8 ? "landscape" : "portrait"}; margin: 12mm 10mm 14mm;
  @bottom-right { content: "Page " counter(page) " of " counter(pages); font: 9px Arial; color: #666; } }
body { font-family: Arial, Helvetica, sans-serif; color: #1f2a24; margin: 0; padding: 12px; }
${SHOP_HEAD_CSS}
.title { font-size: 15px; font-weight: 700; margin: 10px 0 2px; }
.sub { font-size: 11px; color: #555; margin-bottom: 8px; }
table.data { border-collapse: collapse; width: 100%; } thead { display: table-header-group; } tr { page-break-inside: avoid; }
table.data th, table.data td { border: 1px solid #cfd8d3; padding: 4px 6px; font-size: 10.5px; text-align: left; vertical-align: top; }
table.data th { background: #eef6f4; font-weight: 700; } table.data tbody tr:nth-child(even) td { background: #fafcfb; }
td.empty { text-align: center; color: #777; padding: 12px; }
table.summary { border-collapse: collapse; margin: 4px 0 10px; } table.summary td { border: 1px solid #cfd8d3; padding: 4px 8px; font-size: 10.5px; }
table.summary span { display: block; color: #666; font-size: 9.5px; }
.foot { margin-top: 10px; font-size: 9.5px; color: #777; }
* { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
</style></head><body>
${shopHeadHtml(shop, `Printed ${e(at)}`)}
<div class="title">${e(doc.title)}</div>${doc.subtitle ? `<div class="sub">${e(doc.subtitle)}</div>` : ""}
${summary}
<table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>
<div class="foot">${e(name)} · ${doc.rows.length.toLocaleString("en-IN")} row${doc.rows.length === 1 ? "" : "s"} · computer-generated report</div>
</body></html>`;
}
