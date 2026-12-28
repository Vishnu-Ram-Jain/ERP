/**
 * Coupon rules the screens show before the server decides (mirror of backend app/modules/coupons). Pure; unit-tested.
 * Amounts are in ₹ only. Dates are ISO text ("2026-12-21").
 */
import { paise, reasonError } from "../expenses/expenseRules.ts";
import { allocate, type DiscountMode, formatPaise } from "../sales/saleRules.ts";

export const MAX_LOT = 1000;
export const MAX_PRINT = 200;
export const PER_PAGE = 8;
export const COMBINATIONS_PER_CODE = 1_000_000;
export const ALPHABETS = { mixed: "23456789ABCDEFGHJKMNPQRSTUVWXYZ", digits: "0123456789" } as const;

type Num = string | number | null | undefined;
type Errors = Record<string, string>;

export interface TermsForm {
  amount: Num;
  min_bill: Num;
  valid_from: string;
  valid_until: string;
  description: string;
}

const wholeBetween = (v: Num, max: number) => Number.isInteger(Number(v)) && Number(v) >= 1 && Number(v) <= max;

/** `keptFrom`: the start date a lot already has; it may stay in the past when the terms are edited. */
export function checkTerms(f: TermsForm, today: string, keptFrom?: string): Errors {
  const e: Errors = {};
  if (!((paise(f.amount) ?? 0) > 0)) e.amount = "Enter an amount greater than 0.";
  if (f.min_bill !== null && f.min_bill !== undefined && f.min_bill !== "" && !((paise(f.min_bill) ?? 0) > 0)) {
    e.min_bill = "Enter a minimum bill greater than 0, or leave it empty.";
  }
  if (!f.valid_from) e.valid_from = "Choose the start date.";
  else if (f.valid_from < today && f.valid_from !== keptFrom) e.valid_from = "The start date cannot be before today.";
  if (!f.valid_until) e.valid_until = "Choose the expiry date.";
  else if (f.valid_until < f.valid_from) e.valid_until = "The expiry date cannot be before the start date.";
  else if (f.valid_until < today) e.valid_until = "The expiry date cannot be before today.";
  return e;
}

export function checkQuantity(quantity: Num): string | null {
  return wholeBetween(quantity, MAX_LOT) ? null : `Enter a whole number from 1 to ${MAX_LOT.toLocaleString("en-IN")}.`;
}

/** The body the server takes: an empty minimum bill is null. */
export function termsBody(f: TermsForm) {
  const min = f.min_bill === "" || f.min_bill === null || f.min_bill === undefined ? null : String(f.min_bill);
  return { amount: String(f.amount), min_bill: min, valid_from: f.valid_from, valid_until: f.valid_until,
    description: f.description.trim() };
}

// ------------------------------------------------------------------ the code format
export interface CodeFormat {
  prefix: string;
  random_length: number;
  charset: keyof typeof ALPHABETS;
  separator: "" | "-";
  group_size: number;
}

export const combinations = (f: Pick<CodeFormat, "charset" | "random_length">) => ALPHABETS[f.charset].length ** f.random_length;

/** The code these random characters make: SLV-7K4M-Q9XT. Another instance than Main puts its letter in front. */
export function buildCode(f: CodeFormat, drawn: string, letter = ""): string {
  const groups = drawn.match(new RegExp(`.{1,${f.group_size}}`, "g")) ?? [];
  return letter + [...(f.prefix ? [f.prefix] : []), ...groups].join(f.separator);
}

/** A fixed sample, so the example does not jump about while the format is edited. */
export function exampleCode(f: CodeFormat, letter = ""): string {
  const sample = f.charset === "digits" ? "7294053816472905" : "7K4MQ9XTB3WHN6RD";
  return buildCode(f, sample.slice(0, f.random_length), letter);
}

export function checkFormat(f: CodeFormat, issued: number): Errors {
  const e: Errors = {};
  if (!/^[A-Z0-9]{0,6}$/.test(f.prefix)) e.prefix = "Use up to 6 capital letters or digits.";
  const least = f.charset === "digits" ? 10 : 8;
  if (!Number.isInteger(f.random_length) || f.random_length < least || f.random_length > 16) {
    e.random_length = `Use ${least} to 16 characters${f.charset === "digits" ? " for digits only" : ""}.`;
  } else if (combinations(f) < COMBINATIONS_PER_CODE * Math.max(issued, 1)) {
    e.random_length = `Too few combinations for ${issued.toLocaleString("en-IN")} codes. Use more characters, or letters and digits.`;
  }
  return e;
}

// ------------------------------------------------------------------ printing
/** What the print dialog suggests: all that remain, at most one print's worth. */
export const defaultPrint = (remaining: number) => Math.min(remaining, MAX_PRINT);

export function checkPrintQuantity(quantity: Num, remaining: number): string | null {
  const most = defaultPrint(remaining);
  return wholeBetween(quantity, most) ? null : `Enter a whole number from 1 to ${most}.`;
}

export const sheetsFor = (coupons: number) => Math.ceil(coupons / PER_PAGE);

export function sheets<T>(items: readonly T[]): T[][] {
  return Array.from({ length: sheetsFor(items.length) }, (_, i) => items.slice(i * PER_PAGE, (i + 1) * PER_PAGE));
}

export interface OutcomeBody { result: "all" | "some" | "none"; not_printed: number[]; note: string }

/** The answer to "What came out of the printer?", or what is still missing. Nothing is answered for the user. */
export function outcomeBody(result: OutcomeBody["result"] | null, failed: readonly number[], note: string,
  quantity: number): OutcomeBody | string {
  if (!result) return "Choose what came out of the printer.";
  if (result === "some" && (failed.length === 0 || failed.length >= quantity)) {
    return "Mark the coupons that did not print: at least one, and not all of them.";
  }
  const text = note.trim();
  if (result !== "all" && text.length < 5) return "Say what happened (at least 5 characters).";
  return { result, not_printed: result === "some" ? [...failed].sort((a, b) => a - b) : [], note: result === "all" ? "" : text };
}

// ------------------------------------------------------------------ use on a bill (phase 9)
/** A coupon the server accepted for the bill on the screen. */
export interface CouponOffer {
  code: string; amount: string; min_bill: string | null; valid_from: string; valid_until: string; description: string;
}

const rs = (p: number) => {
  const [whole, dec] = formatPaise(p).split(".");
  return `₹${Number(whole).toLocaleString("en-IN")}.${dec}`;
};
const dmy = (iso: string) => iso.split("-").reverse().join("-");

/** The coupon's line in the totals of a new bill, a saved bill and its invoice. */
export const couponLabel = (code: string) => `Less: Coupon ${code}`;

/** Why the applied coupon no longer fits the bill, or null. Saving waits; the server checks everything again.
 *  `subtotal` and `oldSilverExcess` (old silver above the bill after the coupon) are in paise. */
export function couponProblem(o: CouponOffer, b: {
  billDate: string; partyType: string; b2b: boolean; discountMode: DiscountMode; subtotal: number; oldSilverExcess: number;
  orderBill?: boolean;
}): string | null {
  const amount = paise(o.amount) ?? 0;
  const min = paise(o.min_bill);
  if (b.orderBill) return "A coupon cannot be used on a Product Order bill. Remove the coupon.";   // owner 2026-12-22
  if (b.partyType !== "customer") return "Coupons are for retail customers, not for dealers. Remove the coupon.";
  if (b.b2b) return "Coupons cannot be used on a B2B bill. Remove the coupon.";
  if (b.discountMode !== "none") return "A coupon cannot be combined with another discount. Remove the discount or the coupon.";
  if (b.billDate < o.valid_from || b.billDate > o.valid_until) {
    return `The bill date is outside the coupon's dates, ${dmy(o.valid_from)} to ${dmy(o.valid_until)}.`;
  }
  if (b.subtotal <= amount) return `The coupon of ${rs(amount)} must be less than the Subtotal, ${rs(b.subtotal)}.`;
  if (min !== null && b.subtotal < min) return `This coupon needs a Subtotal of at least ${rs(min)}; this bill has ${rs(b.subtotal)}.`;
  if (b.oldSilverExcess > 0) {
    return `The old silver is worth ${rs(b.oldSilverExcess)} more than the bill after the coupon. Remove the coupon; the customer keeps it.`;
  }
  return null;
}

/** Each item's share of the coupon, by Sale Value; null when the bill has none, or one that cannot count now. */
export function couponShares(o: CouponOffer | null, mode: DiscountMode, values: readonly number[]): number[] | null {
  const amount = o ? paise(o.amount) ?? 0 : 0;
  return o && mode === "none" && amount < values.reduce((a, v) => a + v, 0) ? allocate(amount, values) : null;
}

// ------------------------------------------------------------------ words
/** A moment in local time: "21-12-2026 19:29". */
export function when(v: string | null | undefined): string {
  const d = v ? new Date(v) : null;
  if (!d || Number.isNaN(d.getTime())) return "";
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getDate())}-${p(d.getMonth() + 1)}-${d.getFullYear()} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
export const LOT_STATUS: Record<string, { label: string; color: string }> = {
  unprinted: { label: "Not printed", color: "default" },
  partly_printed: { label: "Partly printed", color: "gold" },
  printed: { label: "Printed", color: "green" },
  waiting: { label: "Print not confirmed", color: "orange" },
  expired: { label: "Expired", color: "red" },
  cancelled: { label: "Cancelled", color: "red" },
};
export const COUPON_STATUS: Record<string, { label: string; color: string }> = {
  unprinted: { label: "Not printed", color: "default" },
  waiting: { label: "Print not confirmed", color: "orange" },
  valid: { label: "Valid", color: "green" },
  not_started: { label: "Not started", color: "blue" },
  redeemed: { label: "Redeemed", color: "purple" },
  expired: { label: "Expired", color: "red" },
  cancelled: { label: "Cancelled", color: "red" },
};
export const PRINT_STATE: Record<string, { label: string; color: string }> = {
  not_opened: { label: "Print dialog not opened", color: "default" },
  waiting: { label: "Waiting for your answer", color: "orange" },
  closed: { label: "Confirmed", color: "green" },
};

export { reasonError };

/**
 * Where the old Find Coupon address leads (owner 2026-12-24: Find Coupon is a popup): Coupon Code for whoever may open
 * the coupon lots, else Coupon Redemptions for whoever may see coupon history, so nobody who had Find Coupon loses it.
 */
export function findCouponTarget(lots: boolean, history: boolean): string {
  return `${!lots && history ? "/utility/coupons/redemptions" : "/utility/coupons"}?find=1`;
}
