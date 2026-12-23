/**
 * WhatsApp recipient numbers in one international form (E.164, e.g. "+919848012345").
 * Mirror of backend/app/modules/whatsapp/phone.py: change both together (same cases in
 * backend/tests/test_whatsapp_phone.py and tests/whatsappPhoneRules.test.ts).
 *
 * Without "+": an Indian mobile in any form the customer master accepts, then 10 digits starting 6-9.
 * With "+": any country, 8 to 15 digits; "+91" must still be a valid Indian mobile. Nothing is guessed.
 */
import { normaliseMobile } from "../customers/mobile.ts";

export const INVALID_NUMBER =
  "Enter a 10-digit Indian mobile number, or a number of another country starting with + and its country code.";
const FORMATTING = /[\s\-().]+/g;
const INDIAN = /^[6-9]\d{9}$/;

export function parseWhatsAppNumber(raw: string | null | undefined): string | null {
  const text = (raw ?? "").replace(FORMATTING, "");
  if (!text) return null;
  if (text.startsWith("+")) {
    const digits = text.slice(1);
    if (!/^\d+$/.test(digits) || digits.length < 8 || digits.length > 15) return null;
    if (digits.startsWith("91")) return INDIAN.test(digits.slice(2)) ? `+${digits}` : null;
    return `+${digits}`;
  }
  if (!/^\d+$/.test(text)) return null;
  const national = normaliseMobile(text);
  return national && INDIAN.test(national) ? `+91${national}` : null;
}

/** The registered mobile as a suggestion, only when it is a valid Indian mobile (the master keeps no country). */
export function suggestFromMobile(mobile: string | null | undefined): string | null {
  const text = (mobile ?? "").replace(FORMATTING, "");
  if (text.startsWith("+") && !text.startsWith("+91")) return null;
  return parseWhatsAppNumber(text);
}

/** "+91 98480 12345" for an Indian number, the E.164 form otherwise. */
export function displayNumber(e164: string): string {
  return e164.startsWith("+91") && e164.length === 13 ? `+91 ${e164.slice(3, 8)} ${e164.slice(8)}` : e164;
}
