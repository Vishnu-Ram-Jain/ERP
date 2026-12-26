/**
 * The pieces of the sale invoice (InvoiceSheet: the A4 physical and digital formats of 2026-12-24): how a cell
 * shows a saved value and the order of the totals. Presentation only: every figure is the
 * bill's own saved value; nothing here computes an amount.
 */
import { couponLabel } from "../coupons/couponRules.ts";
import type { Invoice, PrintSettings } from "./invoiceTypes.ts";

export const m = (v: string | number | null | undefined) =>
  v == null || v === "" ? "" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const w3 = (v: string | number) => Number(v).toFixed(3);
export type Line = Invoice["lines"][number];

export const CELL: Record<string, (l: Line) => string> = {
  serial: (l) => String(l.serial),
  pcs: (l) => String(l.pcs),
  tag: (l) => l.tag,
  category: (l) => l.category,
  description: (l) => l.description,
  hsn: (l) => l.hsn,
  purity: (l) => (l.purity ? String(Number(l.purity)) : ""),
  gross_wt: (l) => w3(l.gross_wt),
  net_wt: (l) => (Number(l.net_wt) > 0 ? w3(l.net_wt) : `${l.pcs} pcs`),
  rate: (l) => m(l.rate),
  wastage: (l) => (l.pricing === "calculated" && Number(l.wastage_wt) ? `${w3(l.wastage_wt)} g` : ""),
  sale_mc: (l) => (l.pricing === "calculated" ? m(l.mc_value) : ""),
  sale_value: (l) => m(l.sale_value),
  discount: (l) => (Number(l.discount) ? m(l.discount) : ""),
  amount: (l) => m(l.amount),
};

/** The cell of a repair bill's single service line. */
export function repairCell(key: string, inv: Invoice, hasDescription: boolean): string {
  if (key === "serial") return "1";
  if (key === "pcs") return "";
  if (key === "hsn") return inv.repair_code ?? "";
  if (key === "sale_value" || key === "amount") return m(inv.repair_charge ?? 0);
  if (key === "description" || (key === "category" && !hasDescription)) return `Repair charges${inv.repair_summary ? `: ${inv.repair_summary}` : ""}`;
  if (key === "category") return "Repair";
  return "";
}

export const NUMERIC = new Set(["pcs", "gross_wt", "net_wt", "rate", "wastage", "sale_mc", "sale_value", "discount", "amount", "purity"]);

export interface TotalRow { label: string; value: string; strong?: boolean }

/** The totals in the bill's own order (subtotal, discounts, taxable value, GST, Bill Total, old silver, Net Payable,
 *  excess, order advance, Chit, paid, credit used, balance due), each a saved figure of the bill. */
export function totalRows(inv: Invoice, sections: PrintSettings["sections"], coupon?: string): TotalRow[] {
  const rows: TotalRow[] = [];
  const add = (label: string, value: string, strong = false) => rows.push({ label, value, strong });
  const intra = inv.supply !== "inter";
  add("Subtotal", inv.subtotal);
  if (Number(inv.line_discount) > 0) add(coupon ? couponLabel(coupon) : "Less: Discount", inv.line_discount);
  if (Number(inv.bill_discount) !== 0) add("Less: Discount", inv.bill_discount);
  add("Taxable Value", inv.taxable_value);
  if (intra) {
    add(`CGST @ ${Number(inv.cgst_rate)}%`, inv.cgst);
    add(`SGST @ ${Number(inv.sgst_rate)}%`, inv.sgst);
  } else add(`IGST @ ${Number(inv.igst_rate)}%`, inv.igst);
  if (Number(inv.round_off)) add("Round off", inv.round_off!);
  add("Bill Total", inv.bill_total, true);
  if (inv.added_to) return rows;               // payments are on the bill it was added to
  if (Number(inv.exchange_value) > 0) add("Less: Old silver", inv.exchange_value);
  add("Net Payable", inv.net_payable, true);
  if (Number(inv.exchange_excess) > 0) {
    add(inv.excess_settlement === "cash" ? `Excess paid to you (${inv.excess_payout_mode})` : "Excess credited to your balance", inv.exchange_excess);
  }
  if (Number(inv.order_advance) > 0) add(`Less: Advance (Order ${inv.order_no})`, inv.order_advance!);
  if (Number(inv.scheme_paid) > 0) add(`Less: Chit (${inv.scheme_ref})`, inv.scheme_paid!);
  if (sections.payment_breakdown) {
    add("Paid", inv.amount_paid);
    if (Number(inv.credit_used) > 0) add("Credit used", inv.credit_used);
    add("Balance Due", inv.amount_due, true);
  }
  return rows;
}
