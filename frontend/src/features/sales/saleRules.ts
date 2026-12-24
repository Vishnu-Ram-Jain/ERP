/**
 * Sale pricing (Sales Stage 3, owner approval 2026-12-11). Pure; mirrors
 * backend/app/modules/sales/pricing.py for display and early warnings: the server prices
 * every bill again and its figures are the ones saved. Amounts are whole paise and
 * milligrams (percent and rates in thousandths), never floats; ROUND_HALF_UP.
 *
 * * Fixed: a piece's Sale Rate / Sale Piece Price > 0 is its whole Sale Value.
 * * Calculated (Sale Rate 0): line rate = round2(Silver Rate x purity / 100);
 *   wastage g = Net x % / 100 | Net x value (/gm) | value (/pcs);
 *   metal = round2((Net + wastage) x line rate); Sale MC = /gm x Net | /pcs | % of metal.
 *   Sale Value = metal + Sale MC (no H/M, stone or Purchase MC: decision 6).
 * * One discount mode per bill: line (% or Rs per line), percent of the Subtotal, or a
 *   GST-inclusive Final Amount (GST worked back from it, so the bill ends exactly there).
 * * GST per component = round2(Taxable x rate / 100). Net Payable = max(Bill Total - Exchange, 0).
 */
import { formatPaise, mg, paise, scaled } from "../dealerTransactions/settlementRules.ts";

export { formatMg, formatPaise, mg, paise } from "../dealerTransactions/settlementRules.ts";

/** Thousandths (percentages, purity, quantities with 3 dp). */
export const milli = (s: string | number | null | undefined) => scaled(s, 3);

/** a / b rounded half up, any sign of a (b > 0). */
export function divRound(a: number, b: number): number {
  const sign = a < 0 ? -1 : 1;
  const r = Math.floor((2 * Math.abs(a) + b) / (2 * b));
  return r === 0 ? 0 : sign * r;
}

export type DiscountMode = "none" | "line" | "percent" | "final";
export type Supply = "intra" | "inter";

export interface PieceLike {
  tag_number: string;
  transaction_type: string | null;
  sale_price: string | null;
  purity: string | null;
  net_wt: string;
  wastage: string;          // Sale Wastage
  wastage_type: string;
  sale_mc: string;
  mc_type: string;
  /** ERP-DEV-068: the purchase wastage; a % one adds purity points. */
  purchase_wastage?: string;
  purchase_wastage_type?: string;
}

export interface LinePrice {
  pricing: "fixed" | "calculated";
  lineRate: number | null; // paise
  /** Purity points (thousandths): purity + % purchase wastage + % Sale Wastage. */
  pricingPurity?: number | null;
  wastageMg: number;
  metal: number;           // paise
  mc: number;              // paise
  saleValue: number;       // paise
  /** Owner 2026-12-24: the Sale MC kept on an edited calculated line (paise; a % in hundredths). */
  saleMc?: number | null;
  edited?: boolean;
}

export type Priced = { ok: true; price: LinePrice } | { ok: false; error: string };

export function priceLine(p: PieceLike, silverRate: string | null | undefined): Priced {
  const fixed = paise(p.sale_price);
  if (fixed > 0) return { ok: true, price: { pricing: "fixed", lineRate: null, wastageMg: 0, metal: 0, mc: 0, saleValue: fixed } };
  if (p.transaction_type === "piece") return { ok: false, error: `${p.tag_number}: its Sale Piece Price is not set.` };
  const purity = milli(p.purity);
  if (!(purity > 0)) return { ok: false, error: `${p.tag_number}: it has no purity; set a Sale Value or the purity.` };
  const net = mg(p.net_wt);
  if (!(net > 0)) return { ok: false, error: `${p.tag_number}: its Net Wt is 0; set a Sale Value.` };
  const rate = paise(silverRate);
  if (!(rate > 0)) return { ok: false, error: `${p.tag_number}: enter the Silver Rate; this piece is priced from it.` };
  // ERP-DEV-068 (mirror of backend pricing.price_line): purity points. Only % wastages add
  // points; a /gm or /pcs Sale Wastage stays extra weight; a % one is never weight too.
  const w = milli(p.wastage) || 0;
  const saleWeight = p.wastage_type === "/gm" || p.wastage_type === "/pcs";
  const points = purity + ((p.purchase_wastage_type ?? "%") === "%" ? milli(p.purchase_wastage) || 0 : 0)
    + (saleWeight ? 0 : w);
  const lineRate = divRound(rate * points, 100_000);
  const wastageMg = p.wastage_type === "/gm" ? divRound(net * w, 1000) : p.wastage_type === "/pcs" ? w : 0;
  const metal = divRound((net + wastageMg) * lineRate, 1000);
  const mcMilli = milli(p.sale_mc) || 0;
  const mc = p.mc_type === "/pcs" ? divRound(mcMilli, 10)
    : p.mc_type === "%" ? divRound(metal * mcMilli, 100_000)
      : divRound(mcMilli * net, 10_000); // milli-Rs x mg = 10^-6 Rs.g; / 10^4 -> paise
  return { ok: true, price: { pricing: "calculated", lineRate, pricingPurity: points, wastageMg, metal, mc, saleValue: metal + mc } };
}

/** Owner 2026-12-24: this sale's Sale MC or Sale Value, edited (``field``; an empty value is no edit). */
export interface PriceEdit { field: "mc" | "value"; value: string }

/**
 * Mirror of backend pricing.reprice (owner 2026-12-24), for that sale only. A calculated line keeps its metal value: a
 * new Sale MC (its MC type, >= 0) gives Sale Value = metal + MC; a new Sale Value (>= metal) gives MC = Sale Value -
 * metal, the Sale MC worked back (MC (/pcs), round2(MC / Net) (/gm), round2(MC x 100 / metal) (%)). A fixed line edits
 * its Sale Value only (> 0).
 */
export function repriceLine(base: Priced, p: Pick<PieceLike, "tag_number" | "mc_type" | "net_wt">,
  edit: PriceEdit | null | undefined): Priced {
  if (!base.ok || !edit || String(edit.value ?? "").trim() === "") return base;
  const v = paise(edit.value);
  if (Number.isNaN(v)) return { ok: false, error: `${p.tag_number}: enter a valid amount.` };
  const lp = base.price;
  if (lp.pricing !== "calculated") {
    if (edit.field === "mc") return { ok: false, error: `${p.tag_number}: it has a fixed Sale Value, so it has no making charge to edit. Edit its Sale Value.` };
    if (!(v > 0)) return { ok: false, error: `${p.tag_number}: the Sale Value must be greater than 0.` };
    return { ok: true, price: { ...lp, saleValue: v, edited: true } };
  }
  const net = mg(p.net_wt);
  if (edit.field === "mc") {
    if (v < 0) return { ok: false, error: `${p.tag_number}: the Sale MC cannot be negative.` };
    const mc = p.mc_type === "/pcs" ? v : p.mc_type === "%" ? divRound(lp.metal * v, 10_000) : divRound(v * net, 1000);
    return { ok: true, price: { ...lp, mc, saleValue: lp.metal + mc, saleMc: v, edited: true } };
  }
  if (v < lp.metal) {
    return { ok: false, error: `${p.tag_number}: the Sale Value ${formatPaise(v)} is below its metal value ${formatPaise(lp.metal)}; the making charge cannot be negative.` };
  }
  const mc = v - lp.metal;
  const saleMc = p.mc_type === "/pcs" ? mc : p.mc_type === "%" ? (lp.metal > 0 ? divRound(mc * 10_000, lp.metal) : 0)
    : divRound(mc * 1000, net);
  return { ok: true, price: { ...lp, mc, saleValue: v, saleMc, edited: true } };
}

/** The request fields of an edited line (none when not edited). */
export function priceEditBody(edit: PriceEdit | null | undefined): { sale_mc?: string; sale_value?: string } {
  if (!edit || String(edit.value ?? "").trim() === "") return {};
  return edit.field === "mc" ? { sale_mc: edit.value.trim() } : { sale_value: edit.value.trim() };
}

/** Owner 2026-12-24 (D3): a Sale Value below the Purchase Value is allowed with a warning, shown only to those who see
 *  the cost (``purchaseValue`` is sent only with sale:view_cost). */
export function belowCost(saleValue: number, purchaseValue: string | null | undefined): boolean {
  if (purchaseValue == null || String(purchaseValue).trim() === "") return false;
  const pv = paise(purchaseValue);
  return pv > 0 && saleValue < pv;
}

/** ERP-DEV-074 (mirror of backend pricing.allocate): a bill discount (paise) shared over the
 *  lines by Sale Value; the paisa left over goes to the largest line (first of equal ones). */
export function allocate(total: number, values: readonly number[]): number[] {
  const base = values.reduce((a, v) => a + Math.max(v, 0), 0);
  if (!(total > 0) || !(base > 0)) return values.map(() => 0);
  const shares = values.map((v) => (v > 0 ? divRound(total * v, base) : 0));
  let rest = total - shares.reduce((a, s) => a + s, 0);
  const order = values.map((_, i) => i).sort((a, b) => values[b] - values[a] || a - b);
  for (const i of order) {
    if (rest === 0) break;
    const take = Math.min(Math.max(rest, -shares[i]), values[i] - shares[i]);
    shares[i] += take;
    rest -= take;
  }
  return shares;
}

export type Checked = { ok: true; amount: number } | { ok: false; error: string };

/** The discount of one line (line mode), in paise. */
export function lineDiscount(saleValue: number, kind: "pct" | "amount", value: string): Checked {
  if (String(value ?? "").trim() === "") return { ok: true, amount: 0 };
  const v = milli(value);
  if (Number.isNaN(v) || v < 0) return { ok: false, error: "A discount cannot be negative." };
  let amount: number;
  if (kind === "pct") {
    if (v > 100_000) return { ok: false, error: "A discount cannot be more than 100 %." };
    amount = divRound(saleValue * v, 100_000);
  } else {
    amount = paise(value);
  }
  if (amount > saleValue) {
    return { ok: false, error: `The discount ${formatPaise(amount)} is more than the Sale Value ${formatPaise(saleValue)}.` };
  }
  return { ok: true, amount };
}

/** Markup (paise) and % (hundredths) after the line discount; null when the cost is unknown or 0. */
export function markup(lineValue: number, purchaseValue: string | null | undefined): { amount: number; pct: number } | null {
  const pv = purchaseValue == null ? NaN : paise(purchaseValue);
  if (!(pv > 0)) return null;
  const amount = lineValue - pv;
  return { amount, pct: divRound(amount * 10_000, pv) };
}

export interface Rates { cgst: string; sgst: string; igst: string }

export interface Totals {
  subtotal: number;
  lineDiscount: number;
  billDiscount: number;
  taxable: number;
  cgst: number;
  sgst: number;
  igst: number;
  billTotal: number;
  exchange: number;
  netPayable: number;
  exchangeExcess: number;
}

function gst(taxable: number, r: Rates): [number, number, number] {
  return [divRound(taxable * milli(r.cgst), 100_000), divRound(taxable * milli(r.sgst), 100_000),
    divRound(taxable * milli(r.igst), 100_000)];
}

/** The highest Final Amount allowed (paise): the bill total with no discount. */
export function maxFinalAmount(subtotal: number, r: Rates): number {
  const [c, s, i] = gst(subtotal, r);
  return subtotal + c + s + i;
}

export type TotalsResult = { ok: true; totals: Totals } | { ok: false; error: string };

export function totals(saleValues: number[], lineDiscounts: number[], opts: {
  mode: DiscountMode; rates: Rates; discountPct?: string; finalAmount?: string; exchange?: number;
}): TotalsResult {
  const subtotal = saleValues.reduce((a, b) => a + b, 0);
  const lineDisc = opts.mode === "line" ? lineDiscounts.reduce((a, b) => a + b, 0) : 0;
  const exchange = opts.exchange ?? 0;
  let billDisc = 0;
  let taxable: number;
  let c: number; let s: number; let i: number;
  if (opts.mode === "percent") {
    const pct = milli(opts.discountPct);
    if (!(pct > 0) || pct > 100_000) return { ok: false, error: "Enter a bill discount % greater than 0 and at most 100." };
    billDisc = divRound(subtotal * pct, 100_000);
  }
  if (opts.mode === "final") {
    const f = paise(opts.finalAmount);
    const cap = maxFinalAmount(subtotal, opts.rates);
    if (!(f > 0)) return { ok: false, error: "Enter a Final Amount greater than 0." };
    if (f > cap) {
      return { ok: false, error: `The Final Amount ${formatPaise(f)} is more than the bill total without discount (${formatPaise(cap)}). A Final Amount can only give a discount.` };
    }
    const den = 100_000 + milli(opts.rates.cgst) + milli(opts.rates.sgst) + milli(opts.rates.igst);
    c = divRound(f * milli(opts.rates.cgst), den);
    s = divRound(f * milli(opts.rates.sgst), den);
    i = divRound(f * milli(opts.rates.igst), den);
    taxable = f - c - s - i;
    billDisc = subtotal - taxable;
  } else {
    taxable = subtotal - lineDisc - billDisc;
    if (taxable < 0) return { ok: false, error: "The discounts are more than the Subtotal." };
    [c, s, i] = gst(taxable, opts.rates);
  }
  const billTotal = taxable + c + s + i;
  const net = billTotal - exchange;
  return {
    ok: true,
    totals: {
      subtotal, lineDiscount: lineDisc, billDiscount: billDisc, taxable, cgst: c, sgst: s, igst: i, billTotal,
      exchange, netPayable: Math.max(net, 0), exchangeExcess: Math.max(-net, 0),
    },
  };
}

/** Default exchange Rate/g (paise): round2(Silver Rate x purity / 100). */
export function defaultExchangeRate(silverRate: string | null | undefined, purityPct: string): number | null {
  const r = paise(silverRate);
  const p = milli(purityPct);
  if (!(r > 0) || !(p > 0)) return null;
  return divRound(r * p, 100_000);
}

export interface ExchangeRow { gross_wt: string; less_wt: string; purity_pct: string; rate_per_g: string }

export type ExchangeResult =
  | { ok: true; netMg: number; pureMg: number; value: number }
  | { ok: false; error: string };

export function exchangeRow(row: ExchangeRow): ExchangeResult {
  const g = mg(row.gross_wt);
  const l = mg(row.less_wt);
  const p = milli(row.purity_pct);
  const r = paise(row.rate_per_g);
  if (!(g > 0)) return { ok: false, error: "Gross Wt must be greater than 0." };
  if (Number.isNaN(l) || l < 0 || l >= g) return { ok: false, error: "Less Wt cannot be negative and must be less than the Gross Wt." };
  if (!(p > 0) || p > 100_000) return { ok: false, error: "Purity must be greater than 0 and at most 100." };
  if (!(r > 0)) return { ok: false, error: "Rate/g must be greater than 0." };
  const net = g - l;
  return { ok: true, netMg: net, pureMg: divRound(net * p, 100_000), value: divRound(net * r, 1000) };
}

/** ERP-DEV-075 (mirror of backend own_product.row): the shop's own piece taken back. Value =
 *  Original Net Sale Value x purity / 100; Rate/g = value / Net Wt (information); no day's rate. */
export function ownExchangeRow(sourceValue: string, netWt: string, purityPct: string): ExchangeResult & { ratePerG?: number } {
  const v = paise(sourceValue);
  const net = mg(netWt);
  const p = milli(purityPct);
  if (!(v > 0) || !(net > 0)) return { ok: false, error: "Look up the Tag Number first." };
  if (!(p > 0) || p > 100_000) return { ok: false, error: "Purity must be greater than 0 and at most 100." };
  return { ok: true, netMg: net, pureMg: divRound(net * p, 100_000), value: divRound(v * p, 100_000), ratePerG: divRound(v * 1000, net) };
}

export const MONEY_MODES = ["Cash", "UPI", "Debit Card", "Credit Card", "Bank Transfer", "Cheque"] as const;
export const CUSTOMER_BALANCE = "Customer Balance";

/** How an exchange excess paid to the customer in cash goes out (owner 2026-12-12). */
export const PAYOUT_MODES = ["Cash", "UPI", "Bank Transfer"] as const;
/** Days from the bill date to the default Due Date of an amount left due (owner 2026-12-12). */
export const DUE_DAYS = 30;

/** The default Due Date (YYYY-MM-DD): the bill date + 30 days. */
export function defaultDueDate(billDate: string): string {
  const [y, m, d] = billDate.split("-").map(Number);
  const t = new Date(Date.UTC(y, m - 1, d + DUE_DAYS));
  return t.toISOString().slice(0, 10);
}

/** The Due Date is required when an amount stays due, and never before the bill date.
 *  Mirrors backend sales/service.py. */
export function dueDateProblem(dueDate: string | null, billDate: string, duePaise: number): string | null {
  if (duePaise <= 0) return null;
  if (!dueDate) return `Choose the due date for the ${formatPaise(duePaise)} left due.`;
  if (dueDate < billDate) return "The due date cannot be before the bill date.";
  return null;
}

export interface PaymentRow { mode: string; amount: string; reference: string }

/** Problems with the payment rows (the server checks again). */
export function paymentProblems(rows: readonly PaymentRow[], netPayable: number, opts: {
  partyType: "customer" | "dealer"; availableCredit: number;
}): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  let total = 0;
  for (const r of rows) {
    const amt = paise(r.amount);
    if (!r.mode) { out.push("Choose a payment mode for every payment row."); continue; }
    if (seen.has(r.mode)) out.push(`${r.mode} is entered twice; enter each mode once.`);
    seen.add(r.mode);
    if (!(amt > 0)) { out.push(`Enter an amount greater than 0 for ${r.mode}.`); continue; }
    if (r.mode === CUSTOMER_BALANCE) {
      if (opts.partyType !== "customer") out.push("Customer Balance can be used only on customer bills.");
      else if (amt > opts.availableCredit) out.push(`The customer has only ${formatPaise(opts.availableCredit)} of credit.`);
    }
    total += amt;
  }
  if (netPayable <= 0 && total > 0) out.push("Nothing is payable on this bill.");
  else if (total > netPayable) out.push(`The payments (${formatPaise(total)}) are more than the Net Payable (${formatPaise(netPayable)}).`);
  return out;
}

export function paymentStatus(netPayable: number, paid: number): "paid" | "partly_paid" | "unpaid" {
  if (netPayable - paid <= 0) return "paid";
  return paid > 0 ? "partly_paid" : "unpaid";
}

export const PAYMENT_STATUS_LABEL: Record<string, string> = { paid: "Paid", partly_paid: "Partly Paid", unpaid: "Unpaid" };
export const DELIVERY_STATUS_LABEL: Record<string, string> = {
  delivered: "Delivered", partly_delivered: "Partly Delivered", not_delivered: "Not Delivered",
};

/** GSTIN format (same as backend app/common/gstin.py). */
export const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
export const normaliseGstin = (v: string) => v.replace(/\s+/g, "").toUpperCase();
export const isValidGstin = (v: string) => GSTIN_RE.test(normaliseGstin(v));

const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
  "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

function upTo99(n: number): string {
  return n < 20 ? ONES[n] : `${TENS[Math.floor(n / 10)]}${n % 10 ? ` ${ONES[n % 10]}` : ""}`;
}
function upTo999(n: number): string {
  const h = Math.floor(n / 100);
  const r = n % 100;
  return [h ? `${ONES[h]} Hundred` : "", r ? upTo99(r) : ""].filter(Boolean).join(" ");
}

/** An amount in paise, in words, Indian system (Crore, Lakh, Thousand): "Rupees ... and ... Paise Only". */
export function amountInWords(p: number): string {
  const rupees = Math.floor(Math.abs(p) / 100);
  const ps = Math.abs(p) % 100;
  const parts: string[] = [];
  let n = rupees;
  const crore = Math.floor(n / 10_000_000); n %= 10_000_000;
  const lakh = Math.floor(n / 100_000); n %= 100_000;
  const thousand = Math.floor(n / 1000); n %= 1000;
  if (crore) parts.push(`${crore > 999 ? amountInWords(crore * 100).replace(/^Rupees | Only$/g, "") : upTo999(crore)} Crore`);
  if (lakh) parts.push(`${upTo99(lakh)} Lakh`);
  if (thousand) parts.push(`${upTo99(thousand)} Thousand`);
  if (n) parts.push(upTo999(n));
  const words = parts.join(" ") || "Zero";
  return `Rupees ${words}${ps ? ` and ${upTo99(ps)} Paise` : ""} Only`;
}

/** Bill edit (owner 2026-12-12; mirror of backend sales/edit.plan): after the edit, the
 *  Customer Balance used comes back first, then money. Everything in paise. */
export function editMoneySplit(netPayable: number, paid: number, credit: number): {
  paid: number; credit: number; due: number; moneyExcess: number; creditReturned: number;
} {
  const keepCredit = Math.min(credit, netPayable);
  const keepPaid = Math.min(paid, netPayable - keepCredit);
  return { paid: keepPaid, credit: keepCredit, due: Math.max(netPayable - keepCredit - keepPaid, 0),
    moneyExcess: paid - keepPaid, creditReturned: credit - keepCredit };
}

/** Refund rows of a bill edit: one row per money mode, none above what was paid in that
 *  mode, adding up to the money above the new Net Payable (mirror of sales/edit.edit). */
export function editRefundProblems(rows: readonly PaymentRow[], moneyExcess: number,
  paidByMode: readonly { mode: string; amount: string }[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  const paid = new Map(paidByMode.map((m) => [m.mode, paise(m.amount)]));
  let total = 0;
  for (const r of rows) {
    const amt = paise(r.amount);
    if (!(amt > 0)) continue;
    if (seen.has(r.mode)) out.push(`${r.mode} is entered twice; enter each mode once.`);
    seen.add(r.mode);
    if (amt > (paid.get(r.mode) ?? 0)) out.push(`${r.mode}: ${formatPaise(amt)} is more than was paid in it (${formatPaise(paid.get(r.mode) ?? 0)}).`);
    total += amt;
  }
  if (total !== moneyExcess) out.push(`The refunds must add up to ${formatPaise(moneyExcess)}; they add up to ${formatPaise(total)}.`);
  return out;
}

// ------------------------------------------------------------------ Stage 4: collection (mirrors sales/collection.py)
/** Problems with a later collection against a customer bill's outstanding amount (paise):
 * money modes only (no Customer Balance in this release), each mode once, amounts > 0, total
 * at most the outstanding amount. The server re-checks under the bill's lock. */
export function collectionProblems(rows: readonly PaymentRow[], outstanding: number): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  let total = 0;
  if (rows.length === 0) out.push("Enter at least one payment.");
  for (const r of rows) {
    if (!r.mode) { out.push("Choose a payment mode for every payment row."); continue; }
    if (!(MONEY_MODES as readonly string[]).includes(r.mode)) { out.push(`${r.mode} cannot be used to collect a payment.`); continue; }
    if (seen.has(r.mode)) out.push(`${r.mode} is entered twice; enter each mode once.`);
    seen.add(r.mode);
    const amt = paise(r.amount);
    if (!(amt > 0)) { out.push(`Enter an amount greater than 0 for ${r.mode}.`); continue; }
    total += amt;
  }
  if (total > outstanding) out.push(`The payments (${formatPaise(total)}) are more than the amount outstanding (${formatPaise(outstanding)}).`);
  return out;
}

/** A bill is overdue when something is still due and its Due Date is before today (YYYY-MM-DD). */
export function isOverdue(dueDate: string | null | undefined, amountDue: string | number, today: string): boolean {
  return Boolean(dueDate) && paise(amountDue) > 0 && (dueDate as string) < today;
}

/** ERP-DEV-070 invoice: the Silver Rates of a bill's calculated lines, each with its item serials.
 *  Empty when every calculated line used one rate (the invoice then prints the header rate as before).
 *  A calculated line without a saved rate (saved before 2026-12-12) was priced at the header rate;
 *  fixed-price lines use no rate and are not listed. */
export function invoiceRates(header: string | null, lines: readonly { serial: number; pricing: string; silver_rate?: string | null }[]): [string, number[]][] {
  const groups = new Map<string, number[]>();
  for (const l of lines) {
    if (l.pricing !== "calculated") continue;
    const r = l.silver_rate ?? header;
    if (!r) continue;
    const key = formatPaise(paise(r));
    groups.set(key, [...(groups.get(key) ?? []), l.serial]);
  }
  return groups.size > 1 ? [...groups.entries()] : [];
}

/**
 * Add Sale's Non-Tag Entry button (owner 2026-12-24): enabled only while Settings → Sales Configuration allows it and
 * the user may create stock (the server checks both again, with sale:create). ``reason`` explains a disabled button.
 */
export function nonTagState(allowed: boolean, canCreateStock: boolean): { enabled: boolean; reason: string } {
  if (!allowed) return { enabled: false, reason: "Switched off. It can be switched on in Settings → Sales Configuration." };
  if (!canCreateStock) return { enabled: false, reason: "You do not have permission to add stock (inventory:create)." };
  return { enabled: true, reason: "Add an item without a tag: it goes into stock with a new Tag Number and onto this bill." };
}
