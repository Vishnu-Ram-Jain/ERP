/**
 * Customer mobile numbers (Phase 3, item 7). Mirrors backend app/modules/customers/mobile.py,
 * which is authoritative: the server checks again on every save.
 *
 * "+91 98480 12345", "098480 12345", "98480-12345" and "9848012345" are one number.
 */

/** Digits only, without a 0091 / 91 country prefix or a trunk 0 before 10 digits; null without digits. */
export function normaliseMobile(raw: string | null | undefined): string | null {
  const digits = (raw ?? "").replace(/\D+/g, "");
  if (!digits) return null;
  if (digits.length === 14 && digits.startsWith("0091")) return digits.slice(4);
  if (digits.length === 12 && digits.startsWith("91")) return digits.slice(2);
  if (digits.length === 11 && digits.startsWith("0")) return digits.slice(1);
  return digits;
}

/** The form asks the server about a number only once it is a full 10-digit mobile. */
export function isCheckableMobile(raw: string | null | undefined): boolean {
  return normaliseMobile(raw)?.length === 10;
}

export interface MobileCheck {
  normalized: string | null;
  available: boolean;
  customer: { id: number; code: string; name: string; is_active: boolean } | null;
}

/** The message shown under Mobile when the number is taken (names the customer only if the server did). */
export function mobileTakenMessage(check: MobileCheck): string {
  const c = check.customer;
  const who = c ? `customer ${c.name} (${c.code})${c.is_active ? "" : ", inactive"}` : "another customer";
  return `This mobile number is already used by ${who}.`;
}
