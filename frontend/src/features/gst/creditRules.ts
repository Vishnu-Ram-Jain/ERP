/** Pure rules of input credit, the GSTR-2B comparison and the "GST bill" block (GST Phase 2; unit-tested). The backend
 *  (app/modules/itc) checks everything again. */
import { gstinProblem, gstinState } from "../../core/gstin.ts";
import { roundMoney } from "../../core/money.ts";

export type TagText = { label: string; color: string; help?: string };

// ------------------------------------------------------------------ the credit register
/** What a record needs next. */
export const NEXT_STEP: Record<string, TagText> = {
  ready: { label: "Ready to confirm", color: "green", help: "Every condition is met. The Admin confirms it." },
  waiting: { label: "Waiting", color: "orange", help: "Something is still missing." },
  decide: { label: "To decide", color: "red", help: "The entry was changed or cancelled after its GST was claimed." },
  done: { label: "Settled", color: "default" },
};
/** Where the GST of a record stands. */
export const CREDIT_STATE: Record<string, TagText> = {
  pending: { label: "Pending", color: "orange", help: "Recorded, not yet confirmed. It is in no return." },
  eligible: { label: "Eligible", color: "cyan", help: "Confirmed. It is claimed when the month's GSTR-3B is recorded." },
  claimed: { label: "Claimed", color: "green" },
  blocked: { label: "Blocked", color: "red", help: "Never claimed, and never claimable." },
  temporarily_reversed: { label: "Given back for now", color: "purple", help: "It can be claimed again when every reason has ended." },
  permanently_reversed: { label: "Given back for good", color: "magenta" },
  reduced: { label: "Reduced by a credit note", color: "geekblue" },
};
export const SOURCE_NAME: Record<string, string> = {
  purchase: "Purchase", silver: "Silver received", bill: "GST bill", note: "Dealer's credit note",
};
export const HOLD_CAUSES = [
  { value: "supplier_not_filed", label: "The supplier did not file GSTR-3B" },
  { value: "not_received", label: "Goods or service not received" },
  { value: "mistake", label: "Claimed by mistake" },
];
export const BLOCK_CAUSES = [
  { value: "blocked_by_law", label: "Blocked by law (food, own vehicle, …)" },
  { value: "personal", label: "Not for the business" },
  { value: "place_of_supply", label: "Place of supply in another State" },
  { value: "time_limit", label: "The time limit passed" },
  { value: "mistake", label: "Recorded by mistake" },
];

export interface TaxParts { cgst: string; sgst: string; igst: string }
const p = (v: unknown) => Math.round(roundMoney(Number(v ?? 0) || 0) * 100);
const text = (n: number) => (n / 100).toFixed(2);
export const totalOf = (t: TaxParts) => text(p(t.cgst) + p(t.sgst) + p(t.igst));

/** Why a part of ``most`` cannot be used; null when it can. CGST and SGST go together. */
export function partProblem(part: TaxParts, most: TaxParts): string | null {
  if (!p(totalOf(part))) return "Enter an amount above 0";
  if (p(part.cgst) !== p(part.sgst)) return "CGST and SGST must be the same";
  const over = (["cgst", "sgst", "igst"] as const).find((k) => p(part[k]) > p(most[k]) || p(part[k]) < 0);
  return over ? `At most ${most[over]} of ${over.toUpperCase()}` : null;
}

export interface Actions { confirm: boolean; takeBack: boolean; block: boolean; unblock: boolean; reverse: boolean; giveUp: boolean }
/** The steps that make sense for a record as it stands. ``confirmed``: in a return that is not recorded yet. */
export function actionsOf(states: Record<string, { total: string }>, filed: Record<string, { total: string }>, canConfirm: string,
  confirmed: string): Actions {
  const now = (k: string) => p(states[k]?.total), was = (k: string) => p(filed[k]?.total);
  return {
    confirm: p(canConfirm) > 0,
    takeBack: p(confirmed) > 0,
    block: now("pending") + now("eligible") + now("claimed") > 0,
    unblock: now("blocked") > 0,
    reverse: was("claimed") > 0 && now("claimed") + now("temporarily_reversed") > 0,
    giveUp: now("temporarily_reversed") > 0,
  };
}

// ------------------------------------------------------------------ GSTR-2B
export const RESULT_2B: Record<string, TagText> = {
  exact: { label: "Matches", color: "green", help: "The same supplier, invoice number, date and amounts." },
  difference: { label: "Amounts differ", color: "red", help: "The same invoice with other amounts. The lower GST can be confirmed, with a reason." },
  probable: { label: "Probably the same", color: "orange", help: "Similar, but not the same. A person decides." },
  only_gstr2b: { label: "Only in GSTR-2B", color: "volcano", help: "The supplier reported it, we have no entry." },
  only_erp: { label: "Only with us", color: "gold", help: "We have an entry, no GSTR-2B shows it yet." },
  duplicate: { label: "Twice", color: "red", help: "The same invoice appears more than once." },
  later: { label: "Reported later", color: "blue", help: "An invoice of an earlier month, reported in this one." },
  amended: { label: "Amended", color: "purple", help: "The supplier corrected an earlier invoice." },
  replaced: { label: "Replaced", color: "default", help: "The supplier replaced this line by an amendment." },
  not_ours: { label: "Not ours", color: "default" },
  hold: { label: "Kept for later", color: "blue" },
  rejected: { label: "Rejected on the portal", color: "default" },
  reversed: { label: "Credit to give back", color: "magenta", help: "The portal lists it as credit to reverse." },
};
export const RESULT_ORDER = ["difference", "probable", "duplicate", "only_gstr2b", "only_erp", "amended", "hold", "reversed", "later", "exact",
  "not_ours", "replaced", "rejected"];
export const LIST_NAME: Record<string, string> = {
  available: "Credit available", unavailable: "Credit not available", rejected: "Rejected", reversed: "To give back",
};

/** Why these files cannot be uploaded together; null when they can be tried. */
export function fileProblem(files: { name: string; size: number }[]): string | null {
  if (!files.length) return "Choose the file";
  if (files.length > 20) return "At most 20 files";
  const bad = files.find((f) => !/\.json$/i.test(f.name));
  if (bad) return `${bad.name} is not the JSON file. On the GST portal choose GSTR-2B, Download, then “Generate JSON file to download”. A ZIP must be opened first.`;
  const big = files.find((f) => f.size > 10 * 1024 * 1024);
  return big ? `${big.name} is larger than 10 MB` : null;
}

// ------------------------------------------------------------------ the GST bill block
export type Claim = "yes" | "no" | "part";
export interface GstBill {
  supplier_name: string; supplier_gstin: string; state_code: string; invoice_no: string; invoice_date: string | null; hsn_code: string;
  taxable: string; rate: string; cgst: string; sgst: string; igst: string; round_off: string; claim: Claim; claim_cgst: string;
  claim_sgst: string; claim_igst: string; reason: string; reverse_charge_case: string; received_on: string | null; paid_on: string | null;
}
export const newBill = (start: Partial<GstBill> = {}): GstBill => ({
  supplier_name: "", supplier_gstin: "", state_code: "", invoice_no: "", invoice_date: null, hsn_code: "", taxable: "", rate: "18", cgst: "",
  sgst: "", igst: "", round_off: "", claim: "yes", claim_cgst: "", claim_sgst: "", claim_igst: "", reason: "", reverse_charge_case: "",
  received_on: null, paid_on: null, ...start,
});

/** Whether the supplier is in another State than the shop: IGST instead of CGST + SGST. No State = ours. */
export const otherState = (b: GstBill, shopState: string) => Boolean((gstinState(b.supplier_gstin) ?? b.state_code) || "")
  && Boolean(shopState) && (gstinState(b.supplier_gstin) ?? b.state_code) !== shopState;

/** The bill with its GST worked out from the taxable value and the rate. */
export function withTax(b: GstBill, shopState: string): GstBill {
  const taxable = p(b.taxable), rate = Number(b.rate) || 0;
  if (b.reverse_charge_case) return { ...b, cgst: "", sgst: "", igst: "" };
  if (otherState(b, shopState)) return { ...b, cgst: "", sgst: "", igst: roundMoney((taxable * rate) / 10000).toFixed(2) };
  const one = roundMoney((taxable * rate) / 20000).toFixed(2);
  return { ...b, cgst: one, sgst: one, igst: "" };
}

export const billTax = (b: GstBill) => totalOf(b);
export const billTotal = (b: GstBill) => text(p(b.taxable) + p(billTax(b)) + p(b.round_off));

export type BillErrors = Partial<Record<keyof GstBill, string>>;
/** The mirror of backend ``bills._check``. ``paid``: what the entry says was paid; null when the screen records no payment. */
export function billProblems(b: GstBill, shopState: string, paid: string | null, today: string): BillErrors {
  const e: BillErrors = {};
  if (b.supplier_name.trim().length < 2) e.supplier_name = "Enter the supplier's name";
  const g = gstinProblem(b.supplier_gstin);
  if (g) e.supplier_gstin = g;
  if (p(b.taxable) <= 0) e.taxable = "Enter the value without GST";
  if (b.hsn_code && !/^[0-9]{4,8}$/.test(b.hsn_code)) e.hsn_code = "4 to 8 digits";
  if (Math.abs(p(b.round_off)) > 100) e.round_off = "At most 1 rupee";
  if (b.invoice_date && b.invoice_date > today) e.invoice_date = "The date cannot be in the future";
  if (b.paid_on && b.paid_on > today) e.paid_on = "The date cannot be in the future";
  if (b.reverse_charge_case) {
    if (b.supplier_gstin && !(b.invoice_no.trim() && b.invoice_date)) e.invoice_no = "Enter the number and date of the supplier's invoice";
  } else {
    if (!b.invoice_no.trim()) e.invoice_no = "Enter the invoice number";
    if (!b.invoice_date) e.invoice_date = "Enter the invoice date";
    const other = otherState(b, shopState), tax = p(billTax(b)), due = Math.round(roundMoney((p(b.taxable) * (Number(b.rate) || 0)) / 10000) * 100);
    if (!tax) e.cgst = "Enter the GST on the bill, or take the GST bill off";
    if (other ? p(b.cgst) || p(b.sgst) : p(b.igst)) e.igst = other ? "Another State: IGST only" : "Our State: CGST and SGST only";
    else if (p(b.cgst) !== p(b.sgst)) e.sgst = "CGST and SGST must be the same";
    else if (Math.abs(tax - due) > 100) e.rate = `${Number(b.rate) || 0}% would be ${text(due)}, entered ${text(tax)}`;
  }
  if (paid !== null && !e.taxable && p(paid) > 0 && p(billTotal(b)) !== p(paid)) e.taxable = `The bill adds up to ${billTotal(b)}, but ${text(p(paid))} was paid`;
  if (b.claim !== "yes" && b.reason.trim().length < 5) e.reason = "Enter why (at least 5 characters)";
  if (b.claim === "part" && !b.reverse_charge_case) {
    const part = { cgst: b.claim_cgst, sgst: b.claim_sgst, igst: b.claim_igst };
    if (partProblem(part, b) || p(totalOf(part)) >= p(billTax(b))) e.claim_cgst = "Above 0 and below the GST of the bill, CGST and SGST the same";
  }
  return e;
}

/** The bill as the server takes it. */
export function billBody(b: GstBill): Record<string, unknown> {
  const n = (v: string) => (v === "" || v == null ? "0" : v);
  const rcm = Boolean(b.reverse_charge_case);
  return {
    ...b, supplier_name: b.supplier_name.trim(), invoice_no: b.invoice_no.trim(), reason: b.claim === "yes" ? "" : b.reason.trim(),
    taxable: n(b.taxable), rate: rcm ? "0" : n(b.rate), cgst: rcm ? "0" : n(b.cgst), sgst: rcm ? "0" : n(b.sgst), igst: rcm ? "0" : n(b.igst),
    round_off: n(b.round_off), claim_cgst: b.claim === "part" ? n(b.claim_cgst) : "0", claim_sgst: b.claim === "part" ? n(b.claim_sgst) : "0",
    claim_igst: b.claim === "part" ? n(b.claim_igst) : "0",
  };
}

/** A saved bill back in the form. Under reverse charge the shop's own figures are not typed again. */
export function billForm(s: GstBill & { version?: number }): GstBill {
  const rcm = Boolean(s.reverse_charge_case);
  const out = newBill(Object.fromEntries(Object.keys(newBill()).map((k) => [k, s[k as keyof GstBill]])) as Partial<GstBill>);
  if (!rcm) return out;
  return { ...out, cgst: "", sgst: "", igst: "", rate: "", ...(s.supplier_gstin ? {} : { invoice_no: "", invoice_date: null }) };
}

/** The server's field errors ("gst_bill.rate") on the block's own fields. */
export function billServerErrors(fields: Record<string, string>): BillErrors {
  return Object.fromEntries(Object.entries(fields).filter(([k]) => k.startsWith("gst_bill.")).map(([k, v]) => [k.slice(9), v]));
}

// ------------------------------------------------------------------ the 180-day rule
/** Where an unpaid invoice stands. */
export const UNPAID_STATE: Record<string, TagText> = {
  decide: { label: "To decide", color: "red", help: "Credit has to be given back, or can be claimed again." },
  no_date: { label: "Date missing", color: "red", help: "The date of the dealer's invoice is missing, so the 180 days cannot be counted." },
  soon: { label: "Pay soon", color: "orange", help: "Pay the dealer before the last day, or the GST of the unpaid part has to be given back." },
  reversed: { label: "Given back", color: "purple", help: "It can be claimed again when the dealer is paid." },
  waiting: { label: "Not claimed", color: "default", help: "180 days have passed. The GST of the unpaid part cannot be claimed until the dealer is paid." },
};
/** Adjusted less calculated interest, with its sign: "+4.50", "-4.50", "0.00". */
export const interestDifference = (calculated: string, adjusted: string | null): string => {
  const p = Math.round(Number(adjusted ?? 0) * 100) - Math.round(Number(calculated) * 100);
  return `${p > 0 ? "+" : ""}${(p / 100).toFixed(2)}`;
};
export const PROPOSAL: Record<string, string> = { reversal: "Give back", reclaim: "Claim again", changed: "Change the plan to" };

/** "in 12 days", "today", "5 days ago". */
export const daysText = (n: number | null) => (n == null ? "" : n === 0 ? "today" : n > 0 ? `in ${n} day${n === 1 ? "" : "s"}` : `${-n} day${n === -1 ? "" : "s"} ago`);
/** The last day to pay: red when passed or within 7 days, orange within 30. */
export const urgency = (n: number | null) => (n == null || n < 7 ? "#dc2626" : n < 30 ? "#ea580c" : "#64748b");
/** The financial years for the yearly check of the suppliers' returns: this one and the three before. */
export function filingYears(today: string): string[] {
  const y = Number(today.slice(0, 4)) - (Number(today.slice(5, 7)) >= 4 ? 0 : 1);
  return [0, 1, 2, 3].map((i) => `${y - i}-${String((y - i + 1) % 100).padStart(2, "0")}`);
}
