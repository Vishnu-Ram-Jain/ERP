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
export const PURPOSES: { value: string; label: string }[] = [
  { value: "Sale", label: "Sale, same State" },
  { value: "Sale_Others", label: "Sale, other State" },
  { value: "Repair", label: "Repair, same State" },
  { value: "Repair_Others", label: "Repair, other State" },
  { value: "Purchase", label: "Purchase" },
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

/** Settings → GST → Register and options. A switch changes at once; only the amounts of the law (``legal``) have a start day.
 *  ``under``: shown under another setting and used only while that one is on. */
export const OPTIONS: { key: string; label: string; kind: "switch" | "amount" | "case" | "percent" | "band"; help: string; under?: string;
  /** The law's amount, used until another one is saved (the backend's options.LEGAL). */ legal?: string }[] = [
  { key: "register", label: "GST register", kind: "switch", help: "While it is on, every bill keeps a locked GST copy: its invoice, credit and debit notes, and vouchers. The returns are made from them." },
  { key: "metal_two_supply", label: "Silver to and from dealers as two sales", kind: "switch", help: "Silver given to a dealer against a purchase makes a tax invoice, and its GST is added to the dealer's balance." },
  { key: "reverse_charge", label: "Reverse charge", kind: "switch", help: "Purchases and services on which the shop itself pays the GST. A Self-Invoice is made for a dealer without a GSTIN." },
  { key: "rcm_rent", label: "Shop rent from a landlord without GST", kind: "case", under: "reverse_charge", help: "" },
  { key: "rcm_transport", label: "Goods transport by road", kind: "case", under: "reverse_charge", help: "For a transporter who does not charge GST." },
  { key: "rcm_advocate", label: "Advocate's fee", kind: "case", under: "reverse_charge", help: "" },
  { key: "rcm_security", label: "Security guards", kind: "case", under: "reverse_charge", help: "" },
  { key: "cash_limit", label: "Daily cash limit for old silver", kind: "amount", help: "The most cash paid out to one person in a day for old silver. More must be paid by UPI or bank, or kept as credit." },
  { key: "match_tolerance", label: "GSTR-2B: small differences allowed", kind: "amount", help: "Amounts of an invoice still match when they differ by no more than this, for rounding. Without a setting: ₹1." },
  { key: "turnover_band", label: "Turnover group of a year", kind: "band", help: "Once a year, in April: the group of the year that has ended sets the highest late fee for the returns of the next one. Only the group is kept, never the turnover. Without it the ERP does not guess." },
  { key: "late_interest", label: "Late GSTR-3B: interest", kind: "percent", legal: "18", help: "Yearly rate on tax paid in cash after the due date, and on a missed sale." },
  { key: "reversal_interest", label: "Credit given back after 180 days: interest", kind: "percent", legal: "18", help: "Yearly rate on the whole amount, from the claim (method A)." },
  { key: "late_fee_day", label: "Late GSTR-3B: fee for each day", kind: "amount", legal: "50", help: "Central and state fee together, for a return with tax to pay, also when credit pays all of it." },
  { key: "late_fee_nil_day", label: "Late GSTR-3B: fee for each day of a nil return", kind: "amount", legal: "20", help: "Central and state fee together, only when the return has no tax to pay before credit." },
  { key: "late_fee_cap_nil", label: "Highest late fee without tax to pay", kind: "amount", legal: "500", help: "Notification 19/2021: ₹250 central and ₹250 state fee." },
  { key: "late_fee_cap_small", label: "Highest late fee, turnover up to ₹1.5 crore", kind: "amount", legal: "2000", help: "Notification 19/2021: ₹1,000 central and ₹1,000 state fee." },
  { key: "late_fee_cap_medium", label: "Highest late fee, turnover above ₹1.5 crore and up to ₹5 crore", kind: "amount", legal: "5000", help: "Notification 19/2021: ₹2,500 central and ₹2,500 state fee." },
  { key: "late_fee_cap", label: "Highest late fee, turnover above ₹5 crore", kind: "amount", legal: "10000", help: "Section 47: ₹5,000 central and ₹5,000 state fee. It also limits the fee while the turnover group is not entered; the return then says that the highest fee is not known yet." },
];
/** The value of a setting on ``today`` and the one saved for a later day, from its rows. */
export function nowAndNext<T extends { value: string; valid_from: string; valid_to: string | null }>(rows: T[], today: string): { now?: T; next?: T } {
  return { now: rows.find((r) => r.valid_from <= today && (!r.valid_to || r.valid_to >= today)), next: rows.find((r) => r.valid_from > today) };
}
/** The register keeps its first day when it is switched off: "off@2027-04-10". */
export const isOff = (value: string | undefined) => value == null || value.startsWith("off");
/** Bills whose invoice is made by default: possible, and nobody has explained why it is missing. */
export const toMake = (bills: { sale_id: number; can_make: boolean; explained: string }[]) => bills.filter((b) => b.can_make && !b.explained).map((b) => b.sale_id);
/** The server makes up to 200 invoices in one step (missed_invoices.AT_ONCE). */
export const inParts = (ids: number[], size = 200): number[][] => Array.from({ length: Math.ceil(ids.length / size) }, (_x, i) => ids.slice(i * size, (i + 1) * size));

/** The two codes silver to a dealer may carry, as the choices of a list: "7106 – Silver bars, bullion and refined silver". */
export const silverCodeOptions = (codes: { code: string; description: string }[] | undefined) =>
  (codes ?? []).map((c) => ({ value: c.code, label: c.description ? `${c.code} – ${c.description}` : c.code }));
/** Turnover groups of a financial year, as Settings keeps them: "2526@small". */
export const BANDS = [{ value: "small", label: "Up to ₹1.5 crore" }, { value: "medium", label: "Above ₹1.5 crore, up to ₹5 crore" }, { value: "large", label: "Above ₹5 crore" }];
/** The last financial years that have ended on ``today`` (YYYY-MM-DD), newest first: { value: "2526", label: "2025-26" }. */
export function endedYears(today: string, count = 3): { value: string; label: string }[] {
  const running = Number(today.slice(0, 4)) - (Number(today.slice(5, 7)) >= 4 ? 0 : 1);
  return Array.from({ length: count }, (_x, i) => { const y = running - 1 - i, end = String((y + 1) % 100).padStart(2, "0"); return { value: `${String(y % 100).padStart(2, "0")}${end}`, label: `${y}-${end}` }; });
}
const bandText = (value: string) => { const [y, band] = value.split("@"); return `20${y.slice(0, 2)}-${y.slice(2)}: ${BANDS.find((b) => b.value === band)?.label.toLowerCase() ?? band}`; };
export const optionText = (key: string, value: string) =>
  (isOff(value) ? "Off" : key === "turnover_band" ? bandText(value) : key === "reversal_interest" || key === "late_interest" ? `${Number(value)}% a year` : key.startsWith("late_fee") ? `₹${Number(value).toLocaleString("en-IN")}${key.startsWith("late_fee_cap") ? "" : " a day"}` : value === "on" ? "On" : key === "cash_limit" ? `₹${Number(value).toLocaleString("en-IN")} a day` : key === "match_tolerance" ? `₹${Number(value)}`
    : value.includes("@") ? `On: code ${value.split("@")[0]}, ${Number(value.split("@")[1])}%` : value);
/** A reverse charge case as it is saved: "997212@18". Null when the code or the rate is not usable. */
export const caseValue = (code: string, rate: string | number | null | undefined): string | null =>
  (/^[0-9]{4,8}$/.test(code.trim()) && Number(rate) > 0 && Number(rate) <= 100 ? `${code.trim()}@${Number(rate)}` : null);
