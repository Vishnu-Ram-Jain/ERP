/**
 * Invoice formats (owner 2026-12-24): the rules of the A4 sale-invoice layouts, kept free of React so they are
 * unit-tested. Presentation only: nothing here computes an amount.
 *
 * - "letterhead": the physical print on the shop's pre-printed A4 sheet. The page keeps the sheet's printed heading
 *   (top) and contact footer (bottom) free, on every page, and prints no logo, heading, watermark, footer or Terms.
 * - "plain": the physical print on plain A4 paper, with the shop branding of Bill Print Configuration.
 * - "digital": the branded digital copy (PDF, WhatsApp): heading, watermark and contact footer on every page.
 *
 * Plain and digital copies print the Terms on their own page after the invoice.
 */
import { m } from "./invoiceParts.ts";
import type { Invoice, PrintSettings } from "./invoiceTypes.ts";

export type CopyKind = "physical" | "digital";
export type SheetMode = "letterhead" | "plain" | "digital";

export function sheetMode(copy: CopyKind, settings: PrintSettings): SheetMode {
  if (copy === "digital") return "digital";
  return settings.physical?.letterhead ? "letterhead" : "plain";
}

/** The digital copy's frame (mm): the space kept free at the top of every page, the contact footer's height, the gap
 *  above it and the strip under it for the page number. */
export const DIGITAL = { topMm: 10, footerMm: 22, footerGapMm: 4, numberStripMm: 7, sideMm: 14 } as const;

/** The plain-paper page margins (mm); left and right come from the physical-print settings. */
const PLAIN = { topMm: 10, bottomMm: 12 } as const;

/** One empty line of the invoice's text (10 pt at line height 1.3): the unit of the gaps between its parts. */
export const LINE_PT = 13;
/** Empty lines between the parts, the same in every format (owner 2026-12-24). */
export const GAP_LINES = { aboveTitle: 1, belowTitle: 2, aboveItems: 2, aboveOldSilver: 2 } as const;
export const gapPt = (part: keyof typeof GAP_LINES): string => `${GAP_LINES[part] * LINE_PT}pt`;

/** The height of a page the invoice itself can use (mm), between the space kept free at its top and its footer. */
export function pageBodyMm(mode: SheetMode, physical: PrintSettings["physical"]): number {
  if (mode === "digital") return 297 - DIGITAL.numberStripMm - DIGITAL.topMm - DIGITAL.footerMm - DIGITAL.footerGapMm;
  if (mode === "letterhead") return 297 - physical.top_mm - physical.bottom_mm;
  return 297 - PLAIN.topMm - PLAIN.bottomMm;
}

const PAGE_NUMBER = (where: "top-right" | "bottom-right", extra: string) =>
  `@${where} { content: "Page " counter(page) " of " counter(pages); font: 7.5pt Arial, Helvetica, sans-serif; color: #555; ${extra} }`;

/** The @page rule of a layout. Letterhead: the reserved space is the page margin, so it is kept on every page; the
 *  page number sits in the top-right corner of the reserved top (left free by the sheet's centred heading). */
export function pageCss(mode: SheetMode, physical: PrintSettings["physical"]): string {
  if (mode === "digital") {
    return `@page { size: A4 portrait; margin: 0 0 ${DIGITAL.numberStripMm}mm 0; ${PAGE_NUMBER("bottom-right", `padding-right: ${DIGITAL.sideMm}mm;`)} }`;
  }
  if (mode === "letterhead") {
    const p = physical;
    return `@page { size: A4 portrait; margin: ${p.top_mm}mm ${p.right_mm}mm ${p.bottom_mm}mm ${p.left_mm}mm; ${PAGE_NUMBER("top-right", "vertical-align: bottom; padding-bottom: 2mm;")} }`;
  }
  return `@page { size: A4 portrait; margin: ${PLAIN.topMm}mm ${physical.right_mm}mm ${PLAIN.bottomMm}mm ${physical.left_mm}mm; ${PAGE_NUMBER("bottom-right", "")} }`;
}

/** The line under the title: what the bill is (a sale with an old-silver purchase, a repair). Empty for a plain sale. */
export function documentDescription(inv: Invoice): string {
  if (inv.repair_charge != null) return "Repair Service";
  if (inv.exchange.length > 0 && inv.lines.length > 0) return "Sales and Purchase";
  return "";
}

/** Place of supply: the buyer's state when known, and whether the supply is within the state (the bill's own
 *  supply type; nothing is assumed about delivery). */
export function placeOfSupply(inv: Invoice): string {
  const kind = inv.supply === "inter" ? "Inter-state supply" : "Intra-state supply";
  if (inv.place_of_supply) return `${inv.place_of_supply} (${kind})`;
  return inv.buyer.state ? `${inv.buyer.state} (${kind})` : kind;
}

const oneLine = (address: string | undefined) => (address ?? "").split(/\s*\n\s*/).filter(Boolean).join(", ");

/** What is printed beside the GSTIN on every copy: the registered trade name and the address of the branch that issued the
 *  document, or the registered address when the branch has none of its own or the document is older (owner 2026-12-25 and
 *  2026-12-29). The plain copy has the branch's address in its heading, so there it is not said twice. The heading stays the
 *  shop's brand. Null on a bill saved before the shop's registration was entered: it prints as it always did. */
export function registeredSeller(seller: Invoice["seller"], mode: SheetMode): string[] | null {
  if (!seller.trade_name) return null;
  const said = mode === "plain" && seller.issued_from && seller.issued_from === seller.address;
  return [seller.trade_name, said ? "" : oneLine(seller.issued_from || seller.registered_address)].filter(Boolean);
}

/** The day's silver rate as printed: always one, the rate saved on the bill when it was made (owner 2026-12-24). Items
 *  added by a later edit keep their own saved rate, which is not printed here. Null when the shop switched it off (Bill
 *  Print Configuration) or the bill used no rate. */
export function silverRateLine(inv: Invoice, sections: PrintSettings["sections"]): string | null {
  return sections.silver_rate === false || !inv.silver_rate ? null : `Silver rate: ₹${m(inv.silver_rate)}/g`;
}

export type TermsLine = { kind: "heading" | "bullet" | "text"; text: string };

const HEADING = /^\d{1,2}[.)]\s+\S/;
const BULLET = /^[•\-*–]\s*/;

/** The Terms text as headings ("1. Product Authenticity", printed bold), bullets ("• ...") and plain lines. A line
 *  that is neither continues the bullet above it (wrapped wording); blank lines are dropped. */
export function parseTerms(text: string): TermsLine[] {
  const out: TermsLine[] = [];
  for (const raw of (text ?? "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (HEADING.test(line)) out.push({ kind: "heading", text: line });
    else if (BULLET.test(line)) out.push({ kind: "bullet", text: line.replace(BULLET, "").trim() });
    else if (out.length && out[out.length - 1].kind === "bullet" && /^[a-z(]/.test(line)) {
      out[out.length - 1] = { kind: "bullet", text: `${out[out.length - 1].text} ${line}` };
    } else out.push({ kind: "text", text: line });
  }
  return out;
}

/** Whole millimetres within the setting's limits (the backend refuses anything else). */
export function clampMm(v: number | null | undefined, lo: number, hi: number, fallback: number): number {
  const n = Math.round(Number(v));
  if (!Number.isFinite(n)) return fallback;
  return Math.min(hi, Math.max(lo, n));
}

/** The limits of the physical-print settings (catalog.PhysicalPrintSettings). */
export const PHYSICAL_LIMITS = {
  top_mm: [0, 120, 45], bottom_mm: [0, 100, 30], left_mm: [5, 40, 12], right_mm: [5, 40, 12],
} as const satisfies Record<string, readonly [number, number, number]>;
