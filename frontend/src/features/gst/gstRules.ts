/** Pure display rules of Settings → GST (unit-tested). */
export const ddmmyyyy = (iso: string | null | undefined) => (iso ? iso.split("-").reverse().join("-") : "");

/** "01-04-2026 to 31-12-2026", "from 01-04-2026", "until 31-12-2026" or "always". */
export function period(from: string | null, to: string | null): string {
  if (from && to) return `${ddmmyyyy(from)} to ${ddmmyyyy(to)}`;
  if (from) return `from ${ddmmyyyy(from)}`;
  return to ? `until ${ddmmyyyy(to)}` : "always";
}

/** A rate without trailing zeros: "3", "1.5". */
export const pct = (rate: string | number | null) => (rate == null ? "—" : `${Number(rate)}%`);

export const RESULT: Record<string, { label: string; color: string }> = {
  same: { label: "Same", color: "green" },
  different: { label: "Different", color: "red" },
  no_reference: { label: "Not in the reference", color: "orange" },
  no_tax_row: { label: "No tax rate", color: "orange" },
};

/** What each Tax Master use means on screen. */
export const PURPOSES: { value: string; label: string; parts: string }[] = [
  { value: "Sale", label: "Sale, same State", parts: "CGST + SGST" },
  { value: "Sale_Others", label: "Sale, other State", parts: "IGST" },
  { value: "Repair", label: "Repair, same State", parts: "CGST + SGST" },
  { value: "Repair_Others", label: "Repair, other State", parts: "IGST" },
  { value: "Purchase", label: "Purchase", parts: "CGST + SGST and IGST" },
];
export const purposeLabel = (v: string) => PURPOSES.find((p) => p.value === v)?.label ?? (v || "—");

export const IMPORT_STATUS: Record<string, { label: string; color: string }> = {
  review: { label: "To be decided", color: "orange" },
  reported_elsewhere: { label: "Already reported", color: "blue" },
  reportable: { label: "To be reported here", color: "green" },
};

export interface PaperTotals {
  doc_type: string; supply: string | null; taxable: string; cgst: string; sgst: string; igst: string; round_off: string; total: string;
  tax_rate: string; reverse_charge?: boolean; set_off?: string; paid_out?: string; payout_mode?: string; kept_as_credit?: string;
}
/** The totals printed on a note, Metal Invoice, Self-Invoice or Purchase Voucher: saved figures only. */
export function paperRows(p: PaperTotals): { label: string; value: string; strong?: boolean }[] {
  if (p.doc_type === "PV") {
    return [{ label: "Value of old silver", value: p.total, strong: true },
      ...(Number(p.set_off) ? [{ label: "Set off against the bill", value: p.set_off! }] : []),
      ...(Number(p.paid_out) ? [{ label: `Paid out (${p.payout_mode})`, value: p.paid_out! }] : []),
      ...(Number(p.kept_as_credit) ? [{ label: "Kept as credit", value: p.kept_as_credit! }] : [])];
  }
  const half = Number(p.tax_rate) / 2;
  return [{ label: "Taxable Value", value: p.taxable },
    ...(p.supply === "inter" ? [{ label: `IGST @ ${Number(p.tax_rate)}%`, value: p.igst }]
      : [{ label: `CGST @ ${half}%`, value: p.cgst }, { label: `SGST @ ${half}%`, value: p.sgst }]),
    ...(Number(p.round_off) ? [{ label: "Round off", value: p.round_off }] : []),
    { label: p.reverse_charge ? "Total payable to the supplier" : "Total", value: p.total, strong: true }];
}

export const DOC_STATUS: Record<string, { label: string; color: string }> = {
  issued: { label: "Issued", color: "green" }, superseded: { label: "Earlier revision", color: "default" },
  cancelled: { label: "Cancelled", color: "red" },
};

export const OPTIONS: { key: string; label: string; kind: "switch" | "amount" | "code" | "case" | "percent" | "confirmed" | "band"; help: string; choices?: { value: string; label: string }[]; by?: string }[] = [
  { key: "register", label: "GST register", kind: "switch", help: "From its start date every bill makes its tax invoice, notes and vouchers, and earlier months can no longer be changed." },
  { key: "metal_two_supply", label: "Silver to and from dealers as two sales", kind: "switch", help: "Silver given to a dealer against a purchase makes a tax invoice, and its GST is added to the dealer's balance." },
  { key: "metal_invoice_hsn", label: "Code of Metal Invoices", kind: "code", help: "The HSN code filled in first for silver given to dealers: 7106 for bars and refined silver, 7112 for scrap. It can be changed on each entry." },
  { key: "cash_limit", label: "Daily cash limit for old silver", kind: "amount", help: "The most cash paid out to one person in a day for old silver. More must be paid by UPI or bank, or kept as credit." },
  { key: "reverse_charge", label: "Reverse charge purchases", kind: "switch", help: "Purchases on which the shop itself pays the GST. A Self-Invoice is made for a dealer without a GSTIN." },
  { key: "rcm_rent", label: "Reverse charge: shop rent from a landlord without GST", kind: "case", help: "The shop pays the GST on the rent itself. Off until the accountant has given the service code and the rate." },
  { key: "rcm_transport", label: "Reverse charge: goods transport by road", kind: "case", help: "For a transporter who does not charge GST. Off until the accountant has given the service code and the rate." },
  { key: "rcm_advocate", label: "Reverse charge: advocate's fee", kind: "case", help: "Off until the accountant has given the service code and the rate." },
  { key: "rcm_security", label: "Reverse charge: security guards", kind: "case", help: "Off until the accountant has given the service code and the rate." },
  { key: "match_tolerance", label: "GSTR-2B: small differences allowed", kind: "amount", help: "Amounts of an invoice still match when they differ by no more than this, for rounding. Without a setting: ₹1." },
  { key: "interest_method", label: "Interest when credit is given back after 180 days", kind: "confirmed", by: "GST consultant",
    help: "The ERP works out both methods side by side. A return with such interest waits until the GST consultant has confirmed one of them.",
    choices: [{ value: "a", label: "Method A: on the whole amount, from the claim" }, { value: "b", label: "Method B: on the part really used, from its use" }] },
  { key: "reversal_interest", label: "Interest rate for credit given back", kind: "percent", help: "Yearly rate, confirmed as 18% by the accountant. A return with such interest waits until it is entered here." },
  { key: "note_table", label: "GSTR-3B table for a dealer's credit note entered by hand", kind: "confirmed", by: "accountant",
    help: "Only for a note that the GSTR-2B of the month does not show yet. Such a return waits until the accountant has confirmed the table.",
    choices: [{ value: "4a5", label: "4(A)(5): lower the credit itself" }, { value: "4b1", label: "4(B)(1): given back for good" }, { value: "4b2", label: "4(B)(2): given back, may come again" }] },
  { key: "late_interest", label: "Late GSTR-3B: interest rate", kind: "percent", help: "Yearly rate on tax paid in cash after the due date. Without a setting the ERP does not work it out: the portal's figure is typed. The interest of a missed sale uses this rate too, or 18% without a setting." },
  { key: "late_fee_day", label: "Late GSTR-3B: fee for each day", kind: "amount", help: "Central and state fee together, for a return with tax to pay, also when credit pays all of it. Without a setting the ERP does not work it out." },
  { key: "late_fee_nil_day", label: "Late GSTR-3B: fee for each day of a nil return", kind: "amount", help: "Central and state fee together, only when the return has no tax to pay before credit." },
  { key: "turnover_band", label: "Late GSTR-3B: turnover group of a year", kind: "band", help: "Only the group is kept, never the turnover. The group of one financial year sets the highest late fee for the returns of the next. Enter the new group each April; an older one stays in use for the returns of its own year. Without a group the ERP does not guess." },
  { key: "late_fee_cap_nil", label: "Late GSTR-3B: highest fee without tax to pay", kind: "amount", help: "Notification 19/2021: ₹250 central fee, ₹500 with an equal state fee. Enter the amount your accountant confirms." },
  { key: "late_fee_cap_small", label: "Late GSTR-3B: highest fee, turnover up to ₹1.5 crore", kind: "amount", help: "Notification 19/2021: ₹1,000 central fee, ₹2,000 with an equal state fee. Enter the amount your accountant confirms." },
  { key: "late_fee_cap_medium", label: "Late GSTR-3B: highest fee, turnover above ₹1.5 crore and up to ₹5 crore", kind: "amount", help: "Notification 19/2021: ₹2,500 central fee, ₹5,000 with an equal state fee. Enter the amount your accountant confirms." },
  { key: "late_fee_cap", label: "Late GSTR-3B: highest fee, turnover above ₹5 crore", kind: "amount", help: "Section 47: ₹5,000 central fee, ₹10,000 with an equal state fee. Enter the amount your accountant confirms. An amount saved here also limits the fee while the turnover group is not entered; the return then says that the highest fee is not known yet." },
  { key: "job_work", label: "Job work", kind: "switch", help: "Not built yet: it stays off." },
];
/** The two codes silver to a dealer may carry, as the choices of a list: "7106 – Silver bars, bullion and refined silver". */
export const silverCodeOptions = (codes: { code: string; description: string }[] | undefined) =>
  (codes ?? []).map((c) => ({ value: c.code, label: c.description ? `${c.code} – ${c.description}` : c.code }));
export const optionText = (key: string, value: string) =>
  (OPTIONS.find((o) => o.key === key)?.choices?.find((c) => c.value === value)?.label ?? optionValue(key, value));
/** Turnover groups of a financial year, as Settings keeps them: "2526@small". */
export const BANDS = [{ value: "small", label: "Up to ₹1.5 crore" }, { value: "medium", label: "Above ₹1.5 crore, up to ₹5 crore" }, { value: "large", label: "Above ₹5 crore" }];
/** The last financial years that have ended on ``today`` (YYYY-MM-DD), newest first: { value: "2526", label: "2025-26" }. */
export function endedYears(today: string, count = 3): { value: string; label: string }[] {
  const running = Number(today.slice(0, 4)) - (Number(today.slice(5, 7)) >= 4 ? 0 : 1);
  return Array.from({ length: count }, (_x, i) => { const y = running - 1 - i, end = String((y + 1) % 100).padStart(2, "0"); return { value: `${String(y % 100).padStart(2, "0")}${end}`, label: `${y}-${end}` }; });
}
const bandText = (value: string) => { const [y, band] = value.split("@"); return `20${y.slice(0, 2)}-${y.slice(2)}: ${BANDS.find((b) => b.value === band)?.label.toLowerCase() ?? band}`; };
const optionValue = (key: string, value: string) =>
  (key === "turnover_band" ? bandText(value) : value !== "off" && (key === "reversal_interest" || key === "late_interest") ? `${Number(value)}% a year` : value !== "off" && key.startsWith("late_fee") ? `₹${Number(value).toLocaleString("en-IN")}${key.startsWith("late_fee_cap") ? "" : " a day"}` : value === "on" ? "On" : value === "off" ? "Off" : key === "cash_limit" ? `₹${Number(value).toLocaleString("en-IN")} a day` : key === "match_tolerance" ? `₹${Number(value)}`
    : value.includes("@") ? `On: code ${value.split("@")[0]}, ${Number(value.split("@")[1])}%` : value);
/** A reverse charge case as it is saved: "997212@18". Null when the code or the rate is not usable. */
export const caseValue = (code: string, rate: string | number | null | undefined): string | null =>
  (/^[0-9]{4,8}$/.test(code.trim()) && Number(rate) > 0 && Number(rate) <= 100 ? `${code.trim()}@${Number(rate)}` : null);
