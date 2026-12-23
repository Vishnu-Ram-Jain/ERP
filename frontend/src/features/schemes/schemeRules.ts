/**
 * Savings Scheme rules, mirrored from backend/app/modules/schemes/rules.py (the server is authoritative).
 * Money: 2 dp half-up. Grams: 3 dp half-up, once per receipt: a receipt of n instalments converts its whole
 * amount at its rate. Pure; unit-tested (tests/schemeRules.test.ts).
 */
export type SchemeKind = "money" | "weight";
export type AdjustmentType = "INR" | "WEIGHT" | "NO_WA_MC" | "NO_WT_WA_MC";
export type EntryKind = "current" | "late" | "imported";

export const SERIAL_MAX = 9999;
export const ADJUSTMENTS_OF: Record<SchemeKind, AdjustmentType[]> = { money: ["INR", "NO_WA_MC"], weight: ["WEIGHT", "NO_WT_WA_MC"] };
export const WAIVER_TYPES: AdjustmentType[] = ["NO_WA_MC", "NO_WT_WA_MC"];
export const ADJUSTMENT_LABEL: Record<AdjustmentType, string> = {
  INR: "INR: the amount is paid towards the bill",
  WEIGHT: "WEIGHT: the grams are paid at the day's rate",
  NO_WA_MC: "NO_WA_MC: no wastage or making on the covered metal",
  NO_WT_WA_MC: "NO_WT_WA_MC: the grams with no wastage or making on them",
};
export const ENTRY_KIND_LABEL: Record<EntryKind, string> = { current: "Current", late: "Late entry", imported: "Imported" };
export const BONUS_LABEL: Record<string, string> = { none: "No bonus", flat: "Flat", percent: "Percent", instalments: "Instalments" };

/** 2-8 capital letters / digits, starting with a letter (WS5 + 0002 = WS50002). */
export function groupCodeError(code: string): string | null {
  if (code.length < 2 || code.length > 8) return "The Group Code must be 2-8 characters.";
  if (!/^[A-Z]/.test(code)) return "The Group Code must start with a letter.";
  if (!/^[A-Z0-9]+$/.test(code)) return "The Group Code may contain only capital letters and digits.";
  return null;
}

export function chitNo(groupCode: string, serial: number): string {
  if (serial < 1 || serial > SERIAL_MAX) throw new RangeError("serial out of range");
  return `${groupCode}${String(serial).padStart(4, "0")}`;
}

/** "YYYY-MM-DD" + months; a day missing in the month falls on its last day. */
export function addMonths(day: string, months: number): string {
  const [y, m, d] = day.split("-").map(Number);
  const total = m - 1 + months;
  const yy = y + Math.floor(total / 12);
  const mm = (total % 12) + 1;
  const last = new Date(Date.UTC(yy, mm, 0)).getUTCDate();
  return `${yy}-${String(mm).padStart(2, "0")}-${String(Math.min(d, last)).padStart(2, "0")}`;
}

/** Instalment n (1-based) falls due n - 1 months after enrolment. */
export const dueDate = (enrol: string, dueNo: number) => addMonths(enrol, dueNo - 1);
export const maturityDate = (enrol: string, months: number) => addMonths(enrol, months);

/** Whole paise of a decimal money text, or null when it is not a valid amount. */
function paiseOf(v: string): bigint | null {
  const t = v.trim();
  if (!/^\d+(\.\d{0,2})?$/.test(t)) return null;
  const [i, f = ""] = t.split(".");
  return BigInt(i) * 100n + BigInt((f + "00").slice(0, 2));
}

/** Grams of one receipt: round3(amount / rate), ROUND_HALF_UP, as text with 3 decimals. */
export function gramsFor(amount: string, rate: string): string | null {
  const a = paiseOf(amount), r = paiseOf(rate);
  if (a === null || r === null || r === 0n) return null;
  const milli = (2n * a * 1000n + r) / (2n * r);           // half up, exact
  return `${milli / 1000n}.${String(milli % 1000n).padStart(3, "0")}`;
}

/** Milligrams of a grams text (up to 3 decimals), or null. */
function milliOf(v: string): bigint | null {
  const t = v.trim();
  if (!/^\d+(\.\d{0,3})?$/.test(t)) return null;
  const [i, f = ""] = t.split(".");
  return BigInt(i) * 1000n + BigInt((f + "000").slice(0, 3));
}

const rupees = (p: bigint) => `${p / 100n}.${String(p % 100n).padStart(2, "0")}`;

/** a + b rupees, exact (texts with up to 2 decimals). */
export function addRupees(a: string, b: string): string | null {
  const x = paiseOf(a), y = paiseOf(b);
  return x === null || y === null ? null : rupees(x + y);
}

/** Rupee value of grams at a rate: round2(grams x rate), ROUND_HALF_UP (closure of a Weight chit in rupees). */
export function valueOf(grams: string, rate: string): string | null {
  const g = milliOf(grams), r = paiseOf(rate);
  if (g === null || r === null) return null;
  return rupees((g * r + 500n) / 1000n);                    // milli x paise / 1000 = paise, half up
}

/** What a closure gives in rupees: principal and bonus valued apart (the bonus is the rest of the total). Mirrors
 *  the backend's closure option for a Weight chit taken as rupees. */
export function closureInr(principalGrams: string, bonusGrams: string, rate: string, offer: string) {
  const g = milliOf(principalGrams), b = milliOf(bonusGrams), r = paiseOf(rate), o = paiseOf(offer || "0");
  if (g === null || b === null || r === null || o === null) return null;
  const principal = (g * r + 500n) / 1000n, total = ((g + b) * r + 500n) / 1000n;
  return { principal: rupees(principal), bonus: rupees(total - principal), total: rupees(total + o) };
}

/** n whole instalments of the chit's fixed amount: the expected amount, as text with 2 decimals. */
export function instalmentsAmount(instalment: string, n: number): string {
  const p = paiseOf(instalment);
  if (p === null || n < 1) return "";
  const t = p * BigInt(n);
  return `${t / 100n}.${String(t % 100n).padStart(2, "0")}`;
}

export interface PaymentDraft {
  entryKind: EntryKind; paymentDate: string; today: string; enrolDate: string; instalments: number; amount: string;
  instalment: string; openDues: number; mode: string; kind: SchemeKind; rate: string; grams: string;
}

/** What stops a payment from being saved (the server checks the same and more). */
export function paymentProblems(d: PaymentDraft): string[] {
  const out: string[] = [];
  if (d.openDues <= 0) out.push("Every instalment of this chit is already paid.");
  else if (d.instalments < 1 || d.instalments > d.openDues) out.push(`Pay 1 to ${d.openDues} instalment${d.openDues > 1 ? "s" : ""}.`);
  if (!d.mode) out.push("Choose the payment mode.");
  if (!d.paymentDate) out.push("Choose the payment date.");
  else if (d.paymentDate > d.today) out.push("The payment date cannot be after today.");
  else if (d.paymentDate < d.enrolDate) out.push("The payment date cannot be before the enrolment.");
  else if (d.entryKind === "current" && d.paymentDate !== d.today) out.push("A current payment is dated today; choose Late entry for money received earlier.");
  else if (d.entryKind === "late" && d.paymentDate >= d.today) out.push("A late entry is for money received on an earlier date.");
  if (d.instalments >= 1 && d.amount !== instalmentsAmount(d.instalment, d.instalments)) out.push(`The amount must be ₹${instalmentsAmount(d.instalment, d.instalments)}.`);
  if (d.kind === "weight") {
    if (!(paiseOf(d.rate) ?? 0n)) out.push("Enter the rate (₹ per gram, 99.9).");
    if (d.entryKind === "imported" && d.grams && !/^\d+(\.\d{1,3})?$/.test(d.grams)) out.push("Grams: up to 3 decimals.");
  }
  return out;
}

/** Most a chit's grams can differ from the unrounded total: 0.0005 g per receipt. */
export const roundingBound = (receipts: number) => (receipts * 0.0005).toFixed(4);

// ------------------------------------------------------------------ redemption on a bill (Batch C)
/** Paise from a decimal string ("1,433.86" never comes from the server). */
const toPaise = (v: string | null | undefined): number => {
  if (!v) return 0;
  const neg = v.startsWith("-");
  const [r, f = ""] = (neg ? v.slice(1) : v).split(".");
  const p = Number(r) * 100 + Number((f + "00").slice(0, 2));
  return neg ? -p : p;
};
export { toPaise as quotePaise };

/** The scheme's waiver on each line of the bill (paise), from the server's quote; null when it waives nothing. */
export function chitLineOff(q: { lines: { index: number; waiver: string }[]; waiver: string } | null | undefined,
  lineCount: number): number[] | null {
  if (!q || toPaise(q.waiver) <= 0) return null;
  const out = Array.from({ length: lineCount }, () => 0);
  for (const l of q.lines) if (l.index < lineCount) out[l.index] = toPaise(l.waiver);
  return out;
}

/** Why the Chit cannot be used on this bill as it stands, or null (the server checks again on save). */
export function chitProblem(o: { orderBill: boolean; repair: boolean; partyType: string; discountMode: string;
  waives: boolean; coupon: boolean; ownLineDiscount: boolean }): string | null {
  if (o.repair) return "A Repair bill cannot be paid from a savings scheme.";
  if (o.orderBill) return "An order's bill cannot use the scheme directly: transfer the scheme to the order as advance.";
  if (o.partyType !== "customer") return "Only a customer's bill can use a savings scheme.";
  if (o.waives && (o.discountMode === "percent" || o.discountMode === "final"))
    return "The scheme waives wastage and making charges, so this bill cannot also take a Bill % or Final Amount discount.";
  if (o.waives && o.coupon) return "The scheme waiver is a discount, so a coupon cannot be used on this bill.";
  if (o.ownLineDiscount) return "A line the scheme covers cannot also take a manual discount.";
  return null;
}

/** The scheme amount typed for a plain (no waiver) use: blank means the most it can pay. */
export function chitAmountProblem(typed: string, max: string): string | null {
  if (typed.trim() === "") return null;
  if (!/^\d+(\.\d{1,2})?$/.test(typed.trim())) return "Enter the scheme amount in rupees (up to 2 decimals).";
  const p = toPaise(typed.trim());
  if (p <= 0) return "The scheme amount must be more than zero.";
  if (p > toPaise(max)) return `The scheme can pay at most ₹${max} on this bill.`;
  return null;
}

/** Sale Edit of a scheme-funded bill (owner-approved 2026-12-23; the server works it out): what the edit does to the
 * scheme, as the edit dialog says it. Null when the bill has no scheme use or only its details change. */
export interface SchemeEditFigures {
  scheme_disb_no?: string; scheme_before?: string | null; scheme_paid?: string | null; scheme_returned?: string | null;
  scheme_waiver_before?: string | null; scheme_waiver?: string | null; scheme_rate?: string | null;
  scheme_grams_before?: string | null; scheme_grams?: string | null;
}
export function schemeEditNote(p: SchemeEditFigures | null | undefined): string | null {
  if (!p || !p.scheme_disb_no || p.scheme_paid == null || p.scheme_before == null) return null;
  const grams = p.scheme_grams != null ? ` (${p.scheme_grams_before} g → ${p.scheme_grams} g at the bill's ₹${p.scheme_rate}/g)` : "";
  const parts = [toPaise(p.scheme_paid) === toPaise(p.scheme_before)
    ? `Savings scheme ${p.scheme_disb_no} still pays ₹${p.scheme_paid}${grams}.`
    : `Savings scheme ${p.scheme_disb_no}: ₹${p.scheme_before} → ₹${p.scheme_paid}${grams}.`];
  if (toPaise(p.scheme_returned) > 0) parts.push(`₹${p.scheme_returned} goes back to the disbursement (not money).`);
  if (toPaise(p.scheme_waiver) !== toPaise(p.scheme_waiver_before)) parts.push(`Waiver ₹${p.scheme_waiver_before} → ₹${p.scheme_waiver}.`);
  return parts.join(" ");
}
