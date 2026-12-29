/**
 * Product Order rules of the screens (pure; unit-tested). The server decides everything again
 * (backend app/modules/orders and sales/pricing.order_totals). Money in paise.
 */
import {
  allocate, divRound, formatPaise, milli, paise, totals, type PaymentRow, type Rates, type Totals, type TotalsResult,
} from "../sales/saleRules.ts";

export type OrderStatus = "ordered" | "in_progress" | "ready" | "delivered" | "cancelled";
/** New: tagged and delivered with its pieces. Repair: the customer's own item, billed for the repair charge. */
export type OrderType = "new" | "repair";
export const ORDER_TYPE: Record<OrderType, { label: string; color: string }> = {
  new: { label: "New", color: "geekblue" },
  repair: { label: "Repair", color: "purple" },
};

export const ORDER_STATUS: Record<OrderStatus, { label: string; color: string }> = {
  ordered: { label: "Ordered", color: "blue" },
  in_progress: { label: "In Progress", color: "gold" },
  ready: { label: "Ready to Deliver", color: "green" },
  delivered: { label: "Delivered", color: "default" },
  cancelled: { label: "Cancelled", color: "red" },
};

/** An Order ID as typed (O2627-00001; BO2627-02-00001 = instance B, branch 02): tells it apart from a Purchase ID on the
 *  Tagging screen. */
export const isOrderNo = (v: string | null | undefined) => /^[BCD]?O\d{4}-(\d{2}-)?\d{5,}$/i.test((v ?? "").trim());
/** The start of an Order ID, enough to search orders. */
export const looksLikeOrderNo = (v: string) => /^[BCD]?O\d{0,4}(-\d*){0,2}$/i.test(v.trim());
/** An Old Silver Receipt ID (OS2627-0001). */
export const isOldSilverReceiptNo = (v: string | null | undefined) => /^[BCD]?OS\d{4}-(\d{2}-)?\d+$/i.test((v ?? "").trim());

export type WorkflowKey = "start" | "tag" | "deliver" | "bill" | "view";
export interface WorkflowAction { key: WorkflowKey; label: string; /** Why it cannot be done now ("" = it can). */ blocked: string }

/** The one next step of an order. It only opens a screen: the status changes when the server saves. */
/** The name of the order's branch when it is not the one the person works in, else "". */
export const bookedElsewhere = (o: { branch_id: number; branch_name: string }, here: number | undefined) =>
  (here !== undefined && o.branch_id !== here ? o.branch_name || "another branch" : "");

/** ``bookedAt``: the name of the order's branch when the person works in another one; there it is only paid and delivered. */
export function workflowAction(o: { status: OrderStatus; tagged: number; sale_id: number | null; order_type?: OrderType; bill_no?: string },
  can: (code: string) => boolean, bookedAt = ""): WorkflowAction {
  const need = (codes: string[], changes = false) => {
    if (changes && bookedAt) return `This is done at ${bookedAt}, where the order was booked.`;
    const missing = codes.filter((c) => !can(c));
    return missing.length ? `You need the permission ${missing.join(" and ")}.` : "";
  };
  switch (o.status) {
    case "ordered": return { key: "start", label: "Start Processing", blocked: need(["order:update"], true) };
    // A Repair is never tagged: In Progress opens the repair bill (Add Sale in Repair mode).
    case "in_progress": return o.order_type === "repair" ? { key: "deliver", label: "Bill Repair", blocked: need(["sale:create"]) } : {
      key: "tag", label: o.tagged > 0 ? "Continue Tagging" : "Tag Product",
      blocked: need(["order:update", "inventory:create"], true),
    };
    case "ready": return { key: "deliver", label: "Deliver Order", blocked: need(["sale:create"]) };
    case "delivered": return { key: "bill", label: "View Sales Bill", blocked: o.sale_id ? need(["sale:read"]) : o.bill_no ? `Bill ${o.bill_no} belongs to another branch.` : "No bill." };
    default: return { key: "view", label: "View Order", blocked: "" };
  }
}

/** "3 days late", "Today", "In 2 days"; "" when the order is closed. */
export function dueText(days: number | null | undefined): string {
  if (days == null) return "";
  if (days < 0) return `${-days} day${days === -1 ? "" : "s"} late`;
  return days === 0 ? "Today" : `In ${days} day${days === 1 ? "" : "s"}`;
}

/** Problems with money rows: one row per mode, amounts above 0 and, with ``exactly``, adding up to it. */
export function moneyRowProblems(rows: readonly PaymentRow[], what: string, exactly?: number): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  let total = 0;
  for (const r of rows) {
    if (!r.mode) { out.push("Choose a payment mode for every row."); continue; }
    if (seen.has(r.mode)) out.push(`${r.mode} is entered twice; enter each mode once.`);
    seen.add(r.mode);
    const amt = paise(r.amount);
    if (!(amt > 0)) { out.push(`Enter an amount greater than 0 for ${r.mode}.`); continue; }
    total += amt;
  }
  if (out.length) return out;
  if (exactly === undefined) return total > 0 ? [] : [`Enter ${what} (greater than ₹0).`];
  return total === exactly ? [] : [`${what} must add up to exactly ₹${formatPaise(exactly)}; it adds up to ₹${formatPaise(total)}.`];
}

export const rowsTotal = (rows: readonly PaymentRow[]) => rows.reduce((s, r) => s + (paise(r.amount) > 0 ? paise(r.amount) : 0), 0);

export type OrderTotalsResult = { ok: true; totals: Totals; lines: number[] } | { ok: false; error: string };

/**
 * Mirror of backend pricing.order_totals. Each price includes GST; the bill total F is their sum. GST is
 * worked back once on F (r / (100 + all rates)), the taxable value is what is left, and it is shared over
 * the pieces by price (largest remainder), so everything adds up to F exactly.
 */
export function orderTotals(prices: readonly string[], rates: Rates, exchange = 0): OrderTotalsResult {
  const p = prices.map((x) => paise(x));
  if (!p.length) return { ok: false, error: "The order has no pieces to deliver." };
  if (p.some((x) => !(x > 0))) return { ok: false, error: "Enter the final price of every piece (greater than 0, including GST)." };
  const f = p.reduce((a, b) => a + b, 0);
  const den = 100_000 + milli(rates.cgst) + milli(rates.sgst) + milli(rates.igst);
  const [cgst, sgst, igst] = [rates.cgst, rates.sgst, rates.igst].map((r) => divRound(f * milli(r), den));
  const taxable = f - cgst - sgst - igst;
  const net = f - exchange;
  return {
    ok: true, lines: allocate(taxable, p),
    totals: {
      subtotal: taxable, lineDiscount: 0, billDiscount: 0, taxable, cgst, sgst, igst, billTotal: f, exchange,
      netPayable: Math.max(net, 0), exchangeExcess: Math.max(-net, 0),
    },
  };
}

/** A Repair order's bill (owner 2026-12-22): the Amount Charged is the taxable value; GST (the "Repair" rows,
 *  18 %) is added on top. No discount, no exchange. Mirror of backend sales/service (repair bill). */
export function repairTotals(charge: string, rates: Rates): TotalsResult {
  const c = paise(charge);
  if (!(c > 0)) return { ok: false, error: "Enter the Amount Charged for the repair (before GST, greater than 0)." };
  return totals([c], [0], { mode: "none", rates });
}

/** How the advance held settles a bill: what the bill uses, and what is left to refund or keep as credit. */
export function splitAdvance(held: number, netPayable: number): { applied: number; excess: number } {
  const applied = Math.min(held, netPayable);
  return { applied, excess: held - applied };
}

/** The browser keeps an order tagging as a purchase one (same recovery): Order ID and order item in the
 *  receipt and line fields. This is the body the server gets. */
export function toOrderTagBody(payload: Record<string, unknown>): Record<string, unknown> {
  const { receipt_no, purchase_item_id, ...rest } = payload;
  return { ...rest, order_no: receipt_no, order_item_id: purchase_item_id };
}

/** An item in words: "Ring · 2 pcs · size 14". */
export const itemText = (i: { label: string; qty: number; size: string }) =>
  [i.label, `${i.qty} pc${i.qty === 1 ? "" : "s"}`, i.size && `size ${i.size}`].filter(Boolean).join(" · ");

/** Delivery: each piece's final price starts at the Sale Value given at tagging (owner 2026-12-22), when it has one
 *  above 0; a price already typed is kept. Pieces with no Sale Value stay empty to be entered. */
export function startingPrices(lines: { product_id: number; sale_price: string | number | null }[],
                               current: Record<number, string>): Record<number, string> {
  const out = { ...current };
  for (const l of lines) {
    if (out[l.product_id]) continue;
    const p = paise(l.sale_price ?? "");
    if (p > 0) out[l.product_id] = formatPaise(p);
  }
  return out;
}
