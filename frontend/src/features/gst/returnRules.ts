/** Pure display rules of the GST menu: months, returns, checks and open points (unit-tested). */
export interface Figures { taxable: string; cgst: string; sgst: string; igst: string }
export type Form = "GSTR1" | "GSTR1A" | "GSTR3B";
export type MonthStatus = "open" | "ended" | "reviewed" | "gstr1_filed" | "gstr3b_filed";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** "2026-11" -> "November 2026". */
export const monthName = (p: string) => `${MONTHS[Number(p.slice(5, 7)) - 1] ?? p} ${p.slice(0, 4)}`;
export const shortMonth = (p: string) => `${(MONTHS[Number(p.slice(5, 7)) - 1] ?? p).slice(0, 3)} ${p.slice(0, 4)}`;

export const MONTH_STATUS: Record<MonthStatus, { label: string; color: string; help: string }> = {
  open: { label: "Running", color: "blue", help: "Bills of this month can still be changed; a change makes a new revision." },
  ended: { label: "Ended", color: "orange", help: "The month has ended. A change of its bills makes a credit or debit note in the running month." },
  reviewed: { label: "Reviewed", color: "cyan", help: "Every check agrees and every open point is settled." },
  gstr1_filed: { label: "GSTR-1 filed", color: "geekblue", help: "The figures and the list of documents are saved as filed." },
  gstr3b_filed: { label: "Filed", color: "green", help: "GSTR-3B is recorded. Later corrections go to a later month." },
};
export const FORM_NAME: Record<Form, string> = { GSTR1: "GSTR-1", GSTR1A: "GSTR-1A", GSTR3B: "GSTR-3B" };

/** Whole paise, so that sums never use fractions. */
const p = (v: string | number | null | undefined) => Math.round(Number(v ?? 0) * 100);
const m = (n: number) => (n / 100).toFixed(2);
export const taxOf = (f: Figures) => m(p(f.cgst) + p(f.sgst) + p(f.igst));
export const minus = (a: Figures, b: Figures): Figures =>
  ({ taxable: m(p(a.taxable) - p(b.taxable)), cgst: m(p(a.cgst) - p(b.cgst)), sgst: m(p(a.sgst) - p(b.sgst)), igst: m(p(a.igst) - p(b.igst)) });
export const isZero = (f: Figures) => !p(f.taxable) && !p(f.cgst) && !p(f.sgst) && !p(f.igst);
export const same = (a: Figures, b: Figures) => isZero(minus(a, b));

/** The returns that may still be recorded for a month. The server checks again. */
export function nextForms(status: MonthStatus, filed: string[], openGstr1a: boolean): Form[] {
  if (status === "open" || status === "gstr3b_filed") return [];
  if (!filed.includes("GSTR1")) return ["GSTR1"];
  if (openGstr1a && !filed.includes("GSTR1A")) return ["GSTR1A"];
  return ["GSTR3B"];
}

/** The ARN printed on the portal's receipt: 10 to 20 letters and digits. */
export const arnProblem = (v: string) => (/^[A-Za-z0-9]{10,20}$/.test(v.trim()) ? null : "Enter the ARN: 10 to 20 letters and digits");

export const POINT_TYPE: Record<string, { label: string; color: string; help: string }> = {
  blocking: { label: "Must be put right", color: "red", help: "The month cannot be reviewed until the records are corrected." },
  statutory: { label: "Accountant", color: "orange", help: "The rule is not confirmed. The accountant's written position is needed." },
  to_explain: { label: "To explain", color: "orange", help: "The return is ready once a note explains it." },
  information: { label: "To know", color: "default", help: "It does not stop the review." },
};
export const POINT_STATE: Record<string, { label: string; color: string }> = {
  open: { label: "Open", color: "red" }, explained: { label: "Explained", color: "blue" },
  accountant_position: { label: "Accountant's position", color: "green" },
};
export const CHECK_STATE: Record<string, { label: string; color: string }> = {
  agrees: { label: "Agrees", color: "green" }, differs: { label: "Differs", color: "red" }, waiting: { label: "Not filed yet", color: "default" },
};
export const NEEDED_FOR: Record<string, { label: string; color: string }> = {
  release: { label: "Before release to the shop", color: "red" }, start: { label: "Before the start date and filing", color: "orange" },
  return: { label: "Before a return with such a case", color: "orange" },
  recorded: { label: "Recorded only", color: "default" },
};
export const CORRECTION_KIND: Record<string, string> = {
  filed_wrong: "Return filed wrongly", missed_sale: "Missed sale", tax_type: "Tax type corrected",
};
export const ROUTE: Record<string, string> = {
  gstr1a: "GSTR-1A of the same month", later_gstr1: "Later GSTR-1", current: "Reported in the month it was entered",
  credit_note: "Credit note and new invoice",
};
export const CORRECTION_STATUS: Record<string, { label: string; color: string }> = {
  open: { label: "Open", color: "orange" }, reported: { label: "Reported", color: "green" }, withdrawn: { label: "Withdrawn", color: "default" },
};

/** Where a row's record opens, and the right it needs. */
const RECORDS: Record<string, [string, string]> = {
  sale: ["/sales", "sale:read"], dealer_transaction: ["/dealers-transaction", "dealer_transaction:read"],
  product_order: ["/products/orders", "order:read"], purchase_return: ["/purchase-returns", "purchase_return:read"],
};
export function recordPath(type: string, id: number | null | undefined, can: (code: string) => boolean): string | null {
  if (type === "purchase") return id && can("purchase:update") ? `/dealers-purchase/${id}/edit` : null;
  const r = RECORDS[type];
  return id && r && can(r[1]) ? `${r[0]}/${id}` : null;
}
