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
