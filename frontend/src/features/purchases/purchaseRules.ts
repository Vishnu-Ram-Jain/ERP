/**
 * Purchase header rules shared by the purchase form (pure; unit-tested). They mirror
 * the backend (purchases/pricing.py, service._compute_settlement and the PurchaseBase
 * schema), which enforces them on every save and is authoritative.
 */
import { moneyInput, roundMoney as R } from "../../core/money.ts";

/** Txn Adjust Types that can be chosen, per Txn Type. */
export const ADJUST_BY_TXN: Readonly<Record<string, readonly string[]>> = {
  Value: ["Bill Value", "Bill Value With Tax"],
  Metal: ["Pure Wt", "Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Bill Value", "Bill Value With Tax"],
};

/** Withdrawn by the owner: never offered for a new choice. A purchase that already
 *  holds one keeps it (shown, marked, and accepted by the server while unchanged). */
export const LEGACY_ADJUST_TYPES: Readonly<Record<string, readonly string[]>> = {
  Value: ["Direct Receipt In Value"],
  Metal: ["Pure Wt With Mc&Tax", "Pure Wt Mc Add.ch & Tax"],
};

export const CASH_AND_CARRY = "Cash and Carry";

export interface Option { value: string; label: string; disabled?: boolean }

/** Options of the Txn Adjust Type select. ``held`` is the value the saved purchase
 *  already holds: a withdrawn type is listed only then, so it can still be displayed. */
export function adjustTypeOptions(txnType: string, held?: string | null): Option[] {
  const options: Option[] = (ADJUST_BY_TXN[txnType] ?? []).map((v) => ({ value: v, label: v }));
  if (held && (LEGACY_ADJUST_TYPES[txnType] ?? []).includes(held)) {
    options.push({ value: held, label: `${held} (no longer offered)` });
  }
  return options;
}

/** True when the value may be kept on this save: offered, blank, or the withdrawn type
 *  the purchase already held. */
export function isAdjustTypeAllowed(txnType: string, value: string, held?: string | null): boolean {
  return !value || (ADJUST_BY_TXN[txnType] ?? []).includes(value)
    || (value === held && (LEGACY_ADJUST_TYPES[txnType] ?? []).includes(value));
}

export interface CreditFields {
  /** Cr.Days and Credit Date cannot be edited. */
  disabled: boolean;
  crDays: number;
  /** "YYYY-MM-DD", or null when unknown. */
  creditDate: string | null;
}

/** Cr.Days / Credit Date as shown and saved. Cash and Carry has no credit period: 0 days
 *  and the Credit Date is the Transaction Date, whatever was typed before switching (the
 *  typed values come back if the user switches to Credit again). */
export function creditFields(businessModel: string, crDays: number, creditDate: string | null,
                             transactionDate: string | null): CreditFields {
  return businessModel === CASH_AND_CARRY
    ? { disabled: true, crDays: 0, creditDate: transactionDate }
    : { disabled: false, crDays, creditDate };
}

const DAY_MS = 86_400_000;
const utc = (iso: string) => { const [y, m, d] = iso.split("-").map(Number); return Date.UTC(y, m - 1, d); };

/** ERP-DEV-065 (mirror of backend lifecycle.validate_credit_terms): Credit Date =
 *  Transaction Date + Credit Days, in calendar days. Dates are "YYYY-MM-DD". */
export function creditDateFor(transactionDate: string, crDays: number): string {
  return new Date(utc(transactionDate) + Math.max(0, Math.trunc(crDays)) * DAY_MS).toISOString().slice(0, 10);
}

/** Credit Days = Credit Date − Transaction Date (never below 0: an earlier Credit Date is refused). */
export function creditDaysFor(transactionDate: string, creditDate: string): number {
  return Math.max(0, Math.round((utc(creditDate) - utc(transactionDate)) / DAY_MS));
}

// ---------------------------------------------------------------- Cash and Carry payments
/** Mirror of backend pricing.PAYMENT_MODES: how a Cash and Carry purchase is paid (split
 *  payments, owner decision 2026-12-08). Each mode at most once; never "Credit". */
export const PAYMENT_MODES = ["Cash", "Bank Transfer", "UPI", "Cheque"] as const;
/** A Credit purchase has no Payment Mode: the field is shown disabled and saved blank
 *  (backend lifecycle.prepare_payment_inputs; owner decision 2026-12-09, ERP-DEV-007/008).
 *  "Credit" is a Business Model, never a Payment Mode. */
export const CREDIT_PAYMENT_MODE_NOTE = "Not applicable: a Credit purchase is settled through the dealer ledger";
/** Mirror of backend pricing.SPLIT_PAYMENT: the Payment Mode of two or more payments. */
export const SPLIT_PAYMENT = "Split";
/** Mirror of backend schemas.PaymentIn.reference (max_length). */
export const PAYMENT_REFERENCE_MAX = 60;

/** Payments are recorded for Cash and Carry purchases only. */
export const paymentsApply = (businessModel: string) => businessModel === CASH_AND_CARRY;

/** One payment row as the form holds it (mode null = not chosen yet). */
export interface PaymentRow { mode: string | null; amount: number | null; reference?: string }

export interface PaymentBalance {
  net: number; paid: number;
  /** Net - paid when positive (still to be paid), else 0. */
  remaining: number;
  /** Paid - net when positive, else 0. */
  overpaid: number;
}

/** Net Payable, Total Paid and what is left (or overpaid); every amount rounded to the
 *  paisa first, as the backend stores it. */
export function paymentBalance(net: number, rows: readonly PaymentRow[]): PaymentBalance {
  const paid = R(rows.reduce((t, r) => t + moneyInput(r.amount), 0));
  const diff = R(R(net) - paid);
  return { net: R(net), paid, remaining: diff > 0 ? diff : 0, overpaid: diff < 0 ? R(-diff) : 0 };
}

/** Modes row ``index`` may choose: its own, and any not used by another row. */
export function availableModes(rows: readonly PaymentRow[], index: number): string[] {
  const taken = new Set(rows.filter((_, i) => i !== index).map((r) => r.mode));
  return PAYMENT_MODES.filter((m) => !taken.has(m));
}

/** The amount a row gets when its mode is chosen: what the OTHER rows leave unpaid (never
 *  below 0). The user may then edit it; it is never changed again automatically. */
export function defaultPaymentAmount(net: number, rows: readonly PaymentRow[], index: number): number {
  return paymentBalance(net, rows.filter((_, i) => i !== index)).remaining;
}

/** Mirror of backend lifecycle.payment_summary: the purchase's Payment Mode. */
export function paymentSummary(rows: readonly PaymentRow[]): string {
  const chosen = rows.filter((r) => r.mode);
  return chosen.length === 0 ? "" : chosen.length === 1 ? chosen[0].mode! : SPLIT_PAYMENT;
}

/** Problems that block EVERY save (the backend refuses them on a draft too): a row with an
 *  amount but no mode, a mode used twice, a mode that is not a Cash and Carry mode. Rows
 *  with neither a mode nor an amount are simply not sent (``paymentsPayload``). */
export function paymentEntryProblems(rows: readonly PaymentRow[]): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  rows.forEach((r, i) => {
    if (!r.mode) {
      if (moneyInput(r.amount) !== 0) out.push(`Payment ${i + 1}: choose a payment mode`);
      return;
    }
    if (!(PAYMENT_MODES as readonly string[]).includes(r.mode)) {
      out.push(`Payment ${i + 1}: '${r.mode}' is not a Cash and Carry payment mode`);
    } else if (seen.has(r.mode)) out.push(`${r.mode} is listed twice: each payment mode can be used once`);
    seen.add(r.mode);
  });
  return out;
}

/** Mirror of backend lifecycle.payment_problems (posting and amendment): each payment > 0
 *  and the total exactly equal to Net Payable; Net Payable 0 needs no payment. Rows are
 *  numbered as sent (rows without a mode are not sent). */
export function paymentProblems(businessModel: string, net: number, rows: readonly PaymentRow[]): string[] {
  if (!paymentsApply(businessModel)) return [];
  const sent = rows.filter((r) => r.mode);
  const b = paymentBalance(net, sent);
  if (b.net < 0) return [`Net Payable (${b.net.toFixed(2)}) cannot be negative`];
  const out = sent.flatMap((r, i) => (moneyInput(r.amount) <= 0 ? [`Payment ${i + 1} (${r.mode}): amount must be greater than 0`] : []));
  if (b.net === 0) {
    if (sent.length) out.push("No payments are needed: Net Payable is 0.00. Remove the payment rows");
    return out;
  }
  if (b.remaining > 0) out.push(`Payments total ${b.paid.toFixed(2)} but Net Payable is ${b.net.toFixed(2)}: ${b.remaining.toFixed(2)} still to be paid`);
  if (b.overpaid > 0) out.push(`Payments total ${b.paid.toFixed(2)} but Net Payable is ${b.net.toFixed(2)}: ${b.overpaid.toFixed(2)} overpaid`);
  return out;
}

/** ``payments`` as sent to the API: Cash and Carry rows that have a mode; [] for Credit
 *  (which removes any stored rows, after the user confirmed the switch). */
export function paymentsPayload(businessModel: string, rows: readonly PaymentRow[]) {
  if (!paymentsApply(businessModel)) return [];
  return rows.filter((r) => r.mode).map((r) => ({
    mode: r.mode!, amount: moneyInput(r.amount).toFixed(2), reference: (r.reference ?? "").trim(),
  }));
}

/** The rows a saved purchase opens with. A Cash and Carry purchase recorded with a single
 *  Payment Mode before split payments (``recorded_payment_mode``, no rows) gets that mode
 *  pre-filled for the full Net Payable, editable; "Credit" or an unknown mode is not
 *  pre-filled (the payments must be entered again). */
export function initialPayments(
  saved: readonly { mode: string; amount: string | number; reference: string }[],
  recordedMode: string | null | undefined, net: number,
): PaymentRow[] {
  if (saved.length) return saved.map((p) => ({ mode: p.mode, amount: moneyInput(p.amount), reference: p.reference }));
  if (recordedMode && (PAYMENT_MODES as readonly string[]).includes(recordedMode) && R(net) > 0) {
    return [{ mode: recordedMode, amount: R(net), reference: "" }];
  }
  return [];
}

// ---------------------------------------------------------------- Received Metal Details lines
/** Mirror of backend lifecycle.LINE_REQUIRED: every line needs these to be posted or amended
 *  (a draft may be incomplete). */
export const LINE_REQUIRED = [
  ["category_id", "Category"], ["subcategory_id", "Subcategory"], ["section_id", "Section"],
] as const;
export type LineRequiredField = (typeof LINE_REQUIRED)[number][0];
/** Where subcategories are set up (mirror of backend lifecycle.SUBCATEGORY_MASTER). */
export const SUBCATEGORY_MASTER = "Products > Master Data > Subcategory";

export interface ClassifiedLine {
  category_id: number | null; subcategory_id: number | null; section_id: number | null;
  /** Fields locked because pieces are already tagged from the line (API ``locked_fields``). */
  locked: readonly string[];
}
export interface SubcategoryOption { id: number; name: string; category: { id: number } | null }
export interface CategoryOption { id: number; name: string }

/** Subcategories that can be chosen for a Category: its own, and those tied to no Category
 *  (the backend accepts both). With no Category chosen, every subcategory. */
export function subcategoriesFor<T extends SubcategoryOption>(subs: readonly T[], categoryId: number | null): T[] {
  return subs.filter((s) => categoryId == null || !s.category || s.category.id === categoryId);
}

/** The Subcategory to keep when the Category changes: kept only if it fits the new Category. */
export function keepSubcategory(subs: readonly SubcategoryOption[], subcategoryId: number | null,
                                categoryId: number | null): number | null {
  return subcategoryId != null && subcategoriesFor(subs, categoryId).some((s) => s.id === subcategoryId)
    ? subcategoryId : null;
}

/** Required fields missing on a line. A missing field that is locked because pieces are
 *  tagged from the line (a historical tagged line) can never be filled, so it is not reported
 *  (mirror of backend lifecycle.line_classification_problems). */
export function missingLineFields(line: ClassifiedLine): LineRequiredField[] {
  return LINE_REQUIRED.map(([f]) => f).filter((f) => !line[f] && !line.locked.includes(f));
}

/** The line's Subcategory, if it belongs to another Category (null otherwise). A locked
 *  (tagged) pair is never reported: it cannot be changed. */
export function mismatchedSubcategory<T extends SubcategoryOption>(line: ClassifiedLine, subs: readonly T[]): T | null {
  if (!line.category_id || !line.subcategory_id || line.locked.includes("subcategory_id")) return null;
  const sub = subs.find((s) => s.id === line.subcategory_id);
  return sub && sub.category && sub.category.id !== line.category_id ? sub : null;
}

/** Why the lines cannot be posted or amended yet, one message per problem ("Row N: ...",
 *  numbered as the form shows the rows). Mirror of backend lifecycle.line_classification_problems. */
export function lineClassificationProblems(lines: readonly ClassifiedLine[], subs: readonly SubcategoryOption[],
                                           categories: readonly CategoryOption[]): string[] {
  const problems: string[] = [];
  lines.forEach((line, i) => {
    for (const f of missingLineFields(line)) {
      const name = LINE_REQUIRED.find(([k]) => k === f)![1];
      let problem = `Row ${i + 1}: ${name} is required`;
      if (f === "subcategory_id" && line.category_id && subcategoriesFor(subs, line.category_id).length === 0) {
        const category = categories.find((c) => c.id === line.category_id)?.name ?? "this Category";
        problem += ` (Category '${category}' has no subcategories: add one under ${SUBCATEGORY_MASTER})`;
      }
      problems.push(problem);
    }
    const sub = mismatchedSubcategory(line, subs);
    if (sub) problems.push(`Row ${i + 1}: Subcategory '${sub.name}' does not belong to the selected Category`);
  });
  return problems;
}

// ---------------------------------------------------------------- settlement rules
export const PURE_WT = "Pure Wt";
export const PURE_WT_MC = "Pure Wt With Mc(Value)";
export const PURE_WT_CHARGES_AS_WT = "Pure Wt With Charges As Wt";
export const BILL_VALUE = "Bill Value";
export const BILL_VALUE_WITH_TAX = "Bill Value With Tax";

/** What each Txn Adjust Type settles: [metal, money] (backend pricing.SETTLEMENT).
 *  metal: "pure" | "pure+charges" | "";
 *  money: "non_metal" (Piece Value + Other Charges) | "full" (Metal + Piece Value + Other
 *  Charges) | "". */
export const SETTLEMENT: Readonly<Record<string, readonly [string, string]>> = {
  [PURE_WT]: ["pure", ""],
  [PURE_WT_MC]: ["pure", "non_metal"],
  [PURE_WT_CHARGES_AS_WT]: ["pure+charges", ""],
  [BILL_VALUE]: ["", "full"],
  [BILL_VALUE_WITH_TAX]: ["", "full"],
};

export const TAX_BASES = ["Whole Purchase", "Other Charges Only"] as const;
export const TAX_TYPES = ["IGST", "CGST + SGST"] as const;
/** Only Tax master rows of this purpose may be used as purchase tax. */
export const TAX_PURPOSE = "Purchase";
/** GST Phase 1B (backend gst/self_invoice.problems): while silver settlement counts as two sales, a purchase that settles
 *  grams is taxed on its full value. ``two``: the setting on the purchase, or today's for one not posted yet. */
export const basisIsWhole = (two: boolean | null | undefined, adjustType: string) => Boolean(two && SETTLEMENT[adjustType]?.[0]);
export function gstBasisProblems(two: boolean | null | undefined, adjustType: string, basis: string): string[] {
  return basisIsWhole(two, adjustType) && basis === "Other Charges Only"
    ? ["Tax Basis must be Tax on Whole Purchase: silver settlement counts as two sales, so the dealer's invoice has GST on the full value."] : [];
}

/** The Tax master component (tax_type) each selected row must be, per Tax Type. */
export const TAX_COMPONENTS: Readonly<Record<string, readonly [string, string | null]>> = {
  IGST: ["IGST", null],
  "CGST + SGST": ["CGST", "SGST"],
};

/** Weight to 3 decimals, ROUND_HALF_UP — the approved rule (backend pricing.round_weight).
 *  Decimal-text based (like roundMoney), so binary float noise cannot flip a halfway
 *  case: 4.5 x 92.5 / 100 = 4.1625 -> 4.163. */
export function roundWeight(value: number): number {
  return roundWeightWith(value, "half-up");
}

/** Weight to 3 decimals, ROUND_HALF_EVEN: only to show a HISTORICAL purchase exactly as
 *  the backend keeps it (its original rounding; 4.1625 -> 4.162). */
export function roundWeightHalfEven(value: number): number {
  return roundWeightWith(value, "half-even");
}

function roundWeightWith(value: number, mode: "half-up" | "half-even"): number {
  if (!Number.isFinite(value)) return value;
  const sign = value < 0 ? -1 : 1;
  const [int, frac = ""] = Math.abs(value).toFixed(10).split(".");
  const kept = Number(int) * 1000 + Number(frac.slice(0, 3));
  const rest = frac.slice(3);                      // 7 digits after the third decimal
  const up = mode === "half-up"
    ? rest[0] >= "5"
    : rest > "5000000" || (rest === "5000000" && kept % 2 === 1);
  const rounded = (sign * (kept + (up ? 1 : 0))) / 1000;
  return rounded === 0 ? 0 : rounded;
}

/** Charges converted to weight at the line's own Rate/Grm (0 when nothing to convert or no rate). */
export function chargeWeight(charges: number, ratePerGram: number): number {
  return charges > 0 && ratePerGram > 0 ? roundWeight(charges / ratePerGram) : 0;
}

export interface TaxSelection {
  basis: string;
  type: string;
  mainId: number | null;
  sgstId: number | null;
}

/** Basis, type and its Tax master row(s) are all chosen. */
export function taxComplete(t: TaxSelection): boolean {
  if (!(TAX_BASES as readonly string[]).includes(t.basis) || !(TAX_TYPES as readonly string[]).includes(t.type)) return false;
  if (!t.mainId) return false;
  return t.type !== "CGST + SGST" || Boolean(t.sgstId);
}

export const taxSelected = (t: TaxSelection) => Boolean(t.basis || t.type || t.mainId || t.sgstId);

export interface SettlementLine {
  transactionType: string | null;
  /** Line Pure Wt (3 dp, as stored). */
  pure: number;
  /** Line Sub Total (Metal Value + Piece Value + Other Charges), to the paisa. */
  subTotal: number;
  /** Other Charges: MC Amt + Misc Cost + Stone Cost, to the paisa (Piece Value excluded). */
  charges: number;
  /** Piece Value: Tot P.Rate (Piece Rate x Pcs), to the paisa. Not a charge. */
  pieceValue: number;
  ratePerGram: number;
}

export interface SettlementInput {
  adjustType: string;
  lines: SettlementLine[];
  taxBasis: string;
  /** Rates (%) of the chosen components when the tax selection is complete; else []. */
  taxRates: number[];
  tcs: number;
  roundOff: number;
  tds: number;
}

export interface Settlement {
  pure: number;
  /** Stored Pure Wt x each line's own Rate/Grm, summed. */
  metalValue: number;
  pieceValue: number;
  /** MC + Misc + Stone. */
  otherCharges: number;
  /** Metal Value + Piece Value + Other Charges. */
  grossValue: number;
  lineChargesWt: number[];
  chargesWt: number;
  settlePure: number;
  totalCost: number;
  taxBase: number;
  taxLines: number[];
  taxAmount: number;
  tcs: number;
  roundOff: number;
  /** Available Monetary Settlement: Total Cost + Tax + TCS - Round Off (stored as total_with_tax).
   *  Round Off is DEDUCTED (ERP-DEV-005): 15000.43 - 0.43 = 15000.00. */
  monetary: number;
  tds: number;
  /** Monetary settlement - TDS (stored as pay_amount). */
  netPayable: number;
  /** Money changes hands: Round Off and TDS apply. */
  hasMonetary: boolean;
}

/** The Summary figures (mirror of backend service._compute_settlement). */
export function settle(i: SettlementInput): Settlement {
  const pure = roundWeight(i.lines.reduce((a, l) => a + l.pure, 0));
  const otherCharges = R(i.lines.reduce((a, l) => a + l.charges, 0));
  const pieceValue = R(i.lines.reduce((a, l) => a + l.pieceValue, 0));
  const metalValue = R(i.lines.reduce((a, l) => a + R(l.subTotal - l.charges - l.pieceValue), 0));
  const grossValue = R(metalValue + pieceValue + otherCharges);
  const [metalMode, moneyMode] = SETTLEMENT[i.adjustType] ?? ["", ""];
  const lineChargesWt = i.lines.map((l) =>
    metalMode === "pure+charges" && l.transactionType === "gm" ? chargeWeight(l.charges, l.ratePerGram) : 0);
  const chargesWt = roundWeight(lineChargesWt.reduce((a, w) => a + w, 0));
  const settlePure = metalMode === "pure" ? pure : metalMode === "pure+charges" ? roundWeight(pure + chargesWt) : 0;
  const totalCost = moneyMode === "non_metal" ? R(pieceValue + otherCharges) : moneyMode === "full" ? grossValue : 0;
  const taxBase = i.taxBasis === "Whole Purchase" ? grossValue : i.taxBasis === "Other Charges Only" ? otherCharges : 0;
  const taxLines = i.taxRates.map((r) => R((taxBase * r) / 100));
  const taxAmount = R(taxLines.reduce((a, t) => a + t, 0));
  const tcs = R(i.tcs);
  const roundOff = R(i.roundOff);
  const monetary = R(totalCost + taxAmount + tcs - roundOff);
  const tds = R(i.tds);
  return {
    pure, metalValue, pieceValue, otherCharges, grossValue, lineChargesWt, chargesWt, settlePure, totalCost, taxBase,
    taxLines, taxAmount, tcs, roundOff, monetary, tds, netPayable: R(monetary - tds),
    hasMonetary: R(totalCost + taxAmount + tcs) !== 0,
  };
}

/** The dealer's invoice, GST included, whatever part of it the Txn Adjust Type settles in money (backend
 *  pricing.invoice_total). */
export const invoiceTotal = (s: Pick<Settlement, "grossValue" | "taxAmount" | "tcs" | "roundOff" | "tds">) =>
  R(s.grossValue + s.taxAmount + s.tcs - s.roundOff - s.tds);

/** Cash and Carry while silver settlement counts as two sales (backend purchases.silver, owner 2026-12-26): Net Payable is
 *  the dealer's invoice less the shop's Metal Invoice, both with GST. Silver worth more leaves 0 to pay; the dealer owes
 *  the rest. */
export function netAfterSilver(invoice: number, metalInvoice: number): { net: number; dealerOwes: number } {
  const rest = R(invoice - metalInvoice);
  return { net: invoice < 0 ? rest : Math.max(rest, 0), dealerOwes: Math.max(R(-rest), 0) };
}

/** Line component totals named in posting messages. */
export interface NonMetalTotals { mcAmt: number; pieceValue: number; misc: number; stone: number }

/** Reasons posting would be refused by the settlement rules (the backend decides; this
 *  only warns early). Lines are numbered from 1 in form order. */
export function settlementProblems(adjustType: string, lines: SettlementLine[], s: Settlement,
                                   tax: TaxSelection, mc: NonMetalTotals): string[] {
  if (!adjustType) return ["Choose a Txn Adjust Type before posting."];
  if (!SETTLEMENT[adjustType]) return [`Txn Adjust Type '${adjustType}' is no longer available; choose another type.`];
  const out: string[] = [];
  const nonMetal = ([["MC Value", mc.mcAmt], ["Piece Value", mc.pieceValue], ["Misc Cost", mc.misc], ["Stone Cost", mc.stone]] as const)
    .filter(([, v]) => v !== 0);
  if (adjustType === PURE_WT && nonMetal.length) {
    out.push(`Pure Wt settles metal only, but this purchase has non-metal values that would not be settled (${
      nonMetal.map(([k, v]) => `${k} ${v.toFixed(2)}`).join(", ")}). Choose ${PURE_WT_MC} (paid in money)${
      mc.pieceValue !== 0 ? "" : ` or ${PURE_WT_CHARGES_AS_WT} (charges converted to weight)`}.`);
  }
  if (adjustType === PURE_WT_CHARGES_AS_WT) {
    const notGm = lines.map((l, n) => (l.transactionType !== "gm" ? n + 1 : 0)).filter(Boolean);
    if (notGm.length) out.push(`${PURE_WT_CHARGES_AS_WT} cannot include Piece lines (line ${notGm.join(", ")}): a Piece line has no Rate/Grm to convert its value to weight.`);
    // A weight line's Rate/Grm (which converts its charges) is required by ratePerGramProblems.
  }
  if (adjustType === BILL_VALUE && taxSelected(tax)) out.push("Bill Value does not carry purchase tax: choose Bill Value With Tax, or clear Tax Details.");
  if (adjustType === BILL_VALUE_WITH_TAX && !taxComplete(tax)) out.push("Bill Value With Tax requires Tax Details: choose the Tax Basis, the Tax Type and its tax(es).");
  else if (taxSelected(tax) && !taxComplete(tax)) out.push("Tax Details are incomplete: choose the Tax Basis, the Tax Type and its tax(es), or clear them.");
  out.push(...tdsProblems(s));
  return out;
}

/** Mirror of backend lifecycle.rate_per_gram_problems (ERP-DEV-009/010), settlement rules,
 *  posting and amendment: every weight line (not Piece) needs a Rate/Grm greater than 0, and
 *  all of them share ONE Rate/Grm (the purchase's Metal Rate). Piece lines are exempt; a draft
 *  may be saved without. Lines are numbered from 1 in form order. */
export function ratePerGramProblems(lines: readonly Pick<SettlementLine, "transactionType" | "ratePerGram">[]): string[] {
  const weight = lines.map((l, i) => ({ no: i + 1, rate: R(l.ratePerGram), piece: l.transactionType === "piece" }))
    .filter((l) => !l.piece);
  const out = weight.filter((l) => l.rate <= 0)
    .map((l) => `Line ${l.no}: Rate/Grm is required on a weight line (enter a value greater than 0).`);
  const rated = weight.filter((l) => l.rate > 0);
  if (new Set(rated.map((l) => l.rate)).size > 1) {
    out.push(`All weight lines must have the same Rate/Grm (${rated.map((l) => `line ${l.no} ${l.rate.toFixed(2)}`).join(", ")}): enter one Rate/Grm for the purchase, or record lines at another rate in a separate purchase.`);
  }
  return out;
}

/** The one Rate/Grm the weight lines share, or null (none, or they still differ). */
export function commonRatePerGram(lines: readonly Pick<SettlementLine, "transactionType" | "ratePerGram">[]): number | null {
  const rates = new Set(lines.filter((l) => l.transactionType !== "piece" && R(l.ratePerGram) > 0).map((l) => R(l.ratePerGram)));
  return rates.size === 1 ? [...rates][0] : null;
}

/** Round Off is entered as 0 or more and deducted from the monetary settlement (backend
 *  lifecycle.prepare_inputs). `held` is the value the purchase already holds: a negative value
 *  left by the sign conversion of an older purchase is kept while unchanged. */
export function roundOffProblems(roundOff: number, held: number,
                                 s: Pick<Settlement, "monetary" | "hasMonetary">): string[] {
  const out: string[] = [];
  if (roundOff < 0 && roundOff !== held) {
    out.push(`Round Off cannot be negative (${roundOff.toFixed(2)}): it is deducted from the monetary settlement, so enter the amount to take off (e.g. 0.43 turns 15000.43 into 15000.00).`);
  }
  if (s.hasMonetary && s.monetary < 0) out.push("The monetary settlement cannot be negative: Round Off is more than Total Cost + Tax + TCS.");
  return out;
}

/** TDS is deducted only from the monetary settlement, never from metal (backend
 *  lifecycle.tds_problems): 0 without a monetary settlement, never above it. */
export function tdsProblems(s: Pick<Settlement, "tds" | "monetary" | "hasMonetary">): string[] {
  if (s.tds <= 0) return [];
  if (!s.hasMonetary) {
    return [`TDS (${s.tds.toFixed(2)}) can only be deducted from a monetary settlement, and this purchase settles in metal only: TDS must be 0 (clear TDS Applicable Amt or Slab).`];
  }
  if (s.tds > s.monetary) {
    return [`TDS (${s.tds.toFixed(2)}) is more than the available monetary settlement (${s.monetary.toFixed(2)}): reduce TDS Applicable Amt or Slab.`];
  }
  return [];
}

/** The HSN code of a line is the one of its category (backend lifecycle.follow_category_codes). A line of a posted purchase
 *  keeps the code it was saved with until its category changes; Change code corrects it. */
export function lineHsnCode(
  line: { category_id: number | null; saved_hsn: string; saved_category_id: number | null }, posted: boolean,
  categories: readonly { id: number; hsn_code?: string }[]): string {
  if (posted && line.saved_hsn && line.saved_category_id === line.category_id) return line.saved_hsn;
  return categories.find((c) => c.id === line.category_id)?.hsn_code ?? "";
}

/** A Tax master row as the purchase form sees it. */
export interface TaxRow {
  id: number; label: string; tax_type: string; rate: string | number; purpose: string;
  is_active?: boolean; valid_from?: string | null; valid_to?: string | null;
}

/** The row may be chosen for a supplier invoice of ``day`` (ISO): switched on, and applying on that date. */
export const taxAppliesOn = (t: TaxRow, day: string) =>
  t.is_active !== false && (!t.valid_from || t.valid_from <= day) && (!t.valid_to || t.valid_to >= day);

/** The GST a posted purchase keeps for itself (GST Phase 1A). */
export interface SavedTax {
  tax_source: string; tax_type: string; tax_detail_id: number | null; tax_detail_sgst_id: number | null;
  cgst_rate: string | null; sgst_rate: string | null; igst_rate: string | null;
}

/** The purchase's own rates by Tax Master row while its tax is not changed (an amendment calculates with them, not with
 *  the Tax Master's rates of today); null when there are none or another tax is chosen. Mirror of the backend's
 *  gst_snapshot.kept_rates. */
export function keptTaxRates(p: SavedTax | null | undefined, tax: TaxSelection): Map<number, number> | null {
  if (!p?.tax_source || p.cgst_rate == null || p.sgst_rate == null || p.igst_rate == null) return null;
  const sgstId = tax.type === "CGST + SGST" ? tax.sgstId : null;
  if (tax.type !== (p.tax_type ?? "") || tax.mainId !== p.tax_detail_id || sgstId !== p.tax_detail_sgst_id) return null;
  const out = new Map<number, number>();
  if (tax.mainId != null) out.set(tax.mainId, Number(tax.type === "CGST + SGST" ? p.cgst_rate : p.igst_rate));
  if (sgstId != null) out.set(sgstId, Number(p.sgst_rate));
  return out;
}

/** Rows that may be chosen for one component of the purchase tax: Purchase purpose, the
 *  right component (IGST / CGST / SGST), for SGST the CGST row's rate, and applying on ``day``. */
export function purchaseTaxOptions<T extends TaxRow>(taxes: readonly T[], component: string | null | undefined,
                                                     sameRateAs?: TaxRow | null, day?: string): T[] {
  if (!component) return [];
  return taxes.filter((t) => t.tax_type === component && t.purpose === TAX_PURPOSE && (!day || taxAppliesOn(t, day))
    && (sameRateAs == null || Number(t.rate) === Number(sameRateAs.rate)));
}

/** The SGST row to pre-select for a CGST row: the only Purchase SGST at the same rate. */
export function matchingSgst<T extends TaxRow>(taxes: readonly T[], cgst: TaxRow | null | undefined, day?: string): T | null {
  if (!cgst) return null;
  const same = purchaseTaxOptions(taxes, "SGST", cgst, day);
  return same.length === 1 ? same[0] : null;
}

/** The backend's tax-row rules (lifecycle.tax_selection_problems), for a loaded purchase. ``day`` is the supplier's
 *  invoice date; ``kept``: the purchase keeps its own saved rates, so its rows may since be switched off or changed. */
export function taxRowProblems(type: string, main: TaxRow | null | undefined, sgst: TaxRow | null | undefined,
                               day?: string, kept = false): string[] {
  const out: string[] = [];
  if (day && !kept) {
    for (const row of [main, sgst]) if (row && !taxAppliesOn(row, day)) out.push(`'${row.label}' is switched off or does not apply on the supplier's invoice date: choose another tax.`);
  }
  for (const [name, row] of [["Tax Details", main], ["Tax Details (SGST)", sgst]] as const) {
    if (row && row.purpose !== TAX_PURPOSE) out.push(`${name} must be a ${TAX_PURPOSE} tax ('${row.label}' is for ${row.purpose || "no purpose"}).`);
  }
  if (!kept && type === "CGST + SGST" && main && sgst && Number(main.rate) !== Number(sgst.rate)) {
    out.push(`CGST and SGST rates must be equal: '${main.label}' is ${Number(main.rate)}% and '${sgst.label}' is ${Number(sgst.rate)}%.`);
  }
  return out;
}

/** Signed dealer balance as text: "1,234.50 Cr" (shop owes dealer) / "Dr" (dealer owes shop). */
export function crDr(value: number, digits: number): string {
  const v = Number(value.toFixed(digits));
  if (v === 0) return (0).toFixed(digits);
  return `${Math.abs(v).toFixed(digits)} ${v > 0 ? "Cr" : "Dr"}`;
}

/** The purity a line's figures are calculated from (mirror of backend lifecycle._purity_change
 *  and service._compute_item, owner decision 2026-12-12). A line whose purity was corrected
 *  after tagging keeps calculating from the billed purity; changing a tagged line's purity is
 *  such a correction (the purchase figures do not move); an untagged line is recalculated. */
export interface PurityState { purity: number; billed_purity: number | null; saved_purity: number | null; tagged_qty: number }
export function calculationPurity(r: PurityState): number {
  if (r.saved_purity === null || r.purity === r.saved_purity) return r.billed_purity ?? r.purity;
  if (r.tagged_qty > 0) return r.billed_purity ?? r.saved_purity;
  return r.purity;
}
/** True when this edit is a purity correction of a tagged line (shown as a note on the form). */
export function isPurityCorrection(r: PurityState): boolean {
  return r.tagged_qty > 0 && r.saved_purity !== null && r.purity !== r.saved_purity;
}
