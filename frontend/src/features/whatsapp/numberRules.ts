/**
 * A customer's WhatsApp number on the creation screens and the profile (owner decisions D6, D12, D14, D16).
 * The server is authoritative (backend/app/modules/whatsapp/numbers.py, phone.py); this mirrors its checks so the
 * screen can say what is wrong before anything is saved. Pure, unit-tested (tests/whatsappNumberRules.test.ts).
 */
import { INVALID_NUMBER, parseWhatsAppNumber, suggestFromMobile } from "./phoneRules.ts";

/** What the employee chose while creating a customer. "later": not given now (the field is optional). */
export type CaptureMode = "mobile" | "other" | "none" | "later";
export interface Capture { mode: CaptureMode; other: string }
export const DEFAULT_CAPTURE: Capture = { mode: "mobile", other: "" };

export type CaptureResult =
  | { kind: "set"; number: string }
  | { kind: "no_whatsapp" }
  | { kind: "skip" }
  | { kind: "error"; message: string };

export const MOBILE_NOT_USABLE =
  "This mobile cannot be used as a WhatsApp number (it must be a 10-digit Indian mobile). Choose Another number, No WhatsApp or Not given now.";

export function captureResult(c: Capture, mobile: string | null | undefined): CaptureResult {
  switch (c.mode) {
    case "mobile": {
      const n = suggestFromMobile(mobile);
      if (n) return { kind: "set", number: n };
      return (mobile ?? "").trim() ? { kind: "error", message: MOBILE_NOT_USABLE } : { kind: "skip" };
    }
    case "other": {
      if (!c.other.trim()) return { kind: "error", message: "Enter the WhatsApp number." };
      const n = parseWhatsAppNumber(c.other);
      return n ? { kind: "set", number: n } : { kind: "error", message: INVALID_NUMBER };
    }
    case "none": return { kind: "no_whatsapp" };
    default: return { kind: "skip" };
  }
}

export type NumberSource = "customer_created" | "customer_profile";
export interface NumberBody {
  action: "set" | "no_whatsapp" | "remove"; number?: string; source: NumberSource; expected_current_id: number | null;
}

/** The request after a customer was created, or null when there is nothing to save. */
export function creationBody(r: CaptureResult): NumberBody | null {
  if (r.kind === "set") return { action: "set", number: r.number, source: "customer_created", expected_current_id: null };
  if (r.kind === "no_whatsapp") return { action: "no_whatsapp", source: "customer_created", expected_current_id: null };
  return null;
}

const SOURCES: Record<string, string> = {
  customer_created: "given when the customer was created",
  customer_profile: "saved on the customer profile",
  send_dialog: "saved while sending a bill",
};
const ENDINGS: Record<string, string> = {
  corrected: "replaced by a new number", no_whatsapp: "marked No WhatsApp", removed: "removed",
};
export const sourceLabel = (source: string) => SOURCES[source] ?? source;
export const endLabel = (reason: string) => ENDINGS[reason] ?? reason;
