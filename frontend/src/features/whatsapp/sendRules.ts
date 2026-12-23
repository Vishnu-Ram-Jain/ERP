/**
 * WhatsApp phase 5: what the bill's Send to WhatsApp button and dialog show and send. The backend decides (plan §8,
 * §13); these rules only pick the wording, the default choices and the request body, and are unit-tested.
 */
import { displayNumber, parseWhatsAppNumber } from "./phoneRules.ts";

export type Kind = "send" | "retry" | "resend";
export type SaveChoice = "save" | "once";
/** The parts of an attempt and of the bill's WhatsApp state these rules read. */
export interface AttemptLike {
  id: number; status: string; recipient: string; accepted_at: string | null; sent_at: string | null;
  delivered_at: string | null; read_at: string | null; failed_at: string | null; requested_at: string;
  error_title: string; failure_stage: string;
}
export interface ViewLike {
  suggestion: { number: string | null; display: string; source: string } | null; no_whatsapp: boolean;
  can_save_number: boolean; accepted: boolean; attempts: AttemptLike[];
}

export const IN_FLIGHT = ["pending", "rendering", "uploading", "ready_to_send", "sending"];
export const DONE = ["accepted", "sent", "delivered", "read"];
export const inFlight = (a: { status: string }) => IN_FLIGHT.includes(a.status);

export const STATUS: Record<string, { label: string; color: string }> = {
  pending: { label: "Queued", color: "processing" },
  rendering: { label: "Preparing PDF", color: "processing" },
  uploading: { label: "Uploading", color: "processing" },
  ready_to_send: { label: "Sending", color: "processing" },
  sending: { label: "Sending", color: "processing" },
  accepted: { label: "Accepted", color: "green" },
  sent: { label: "Sent", color: "green" },
  delivered: { label: "Delivered", color: "green" },
  read: { label: "Read", color: "cyan" },
  failed: { label: "Failed", color: "red" },
  uncertain: { label: "Not confirmed", color: "orange" },
};
export const statusLabel = (s: string) => STATUS[s]?.label ?? s;
export const KIND_LABEL: Record<Kind, string> = { send: "Send", retry: "Retry", resend: "Send again" };

/** Progress steps of the dialog: Preparing PDF → Uploading → Sending → Accepted by WhatsApp. */
export const STEPS = ["Preparing PDF", "Uploading", "Sending", "Accepted by WhatsApp"];
export function stepOf(status: string): number {
  if (status === "pending" || status === "rendering") return 0;
  if (status === "uploading") return 1;
  if (status === "ready_to_send" || status === "sending") return 2;
  return 3;
}

/** "22-12-2026 03:41 PM" in the shop's (the browser's) time. */
export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const d = new Date(iso);
  const p = (n: number) => String(n).padStart(2, "0");
  const h = d.getHours() % 12 || 12;
  return `${p(d.getDate())}-${p(d.getMonth() + 1)}-${d.getFullYear()} ${p(h)}:${p(d.getMinutes())} ${d.getHours() < 12 ? "AM" : "PM"}`;
}

/** The time an attempt reached its status. */
export function statusTime(a: AttemptLike): string | null {
  return { accepted: a.accepted_at, sent: a.sent_at, delivered: a.delivered_at, read: a.read_at, failed: a.failed_at }[a.status]
    ?? (a.status === "uncertain" ? a.requested_at : null);
}

/** The bill screen's tag: "WhatsApp: Accepted 22-12-2026 03:41 PM". */
export function tagText(a: AttemptLike): string {
  const t = statusTime(a);
  return `WhatsApp: ${statusLabel(a.status)}${t ? ` ${fmtTime(t)}` : ""}`;
}

export const last = (v: ViewLike): AttemptLike | null => v.attempts[v.attempts.length - 1] ?? null;
export const lastDone = (v: ViewLike): AttemptLike | null => [...v.attempts].reverse().find((a) => DONE.includes(a.status)) ?? null;

/** Send once WhatsApp has accepted it is a resend; after a failed or not-confirmed attempt it is a retry of it. */
export function kindOf(v: ViewLike): { kind: Kind; retryOf: number | null } {
  if (v.accepted) return { kind: "resend", retryOf: null };
  const l = last(v);
  if (l && (l.status === "failed" || l.status === "uncertain")) return { kind: "retry", retryOf: l.id };
  return { kind: "send", retryOf: null };
}

export const SOURCE_TEXT = {
  stored: "Saved WhatsApp number",
  mobile: "Registered mobile. Not yet saved as a WhatsApp number.",
  none: "No WhatsApp number on record. Enter it.",
};

/**
 * What the number section offers for the number being sent to (E.164, or null while it is not valid):
 * - "none": nothing to choose (the saved number itself, or the employee may not save numbers);
 * - "tick": the registered mobile, nothing saved yet: a pre-ticked "Save as WhatsApp number for future bills";
 * - "choose": This invoice only / Save as the customer's number; ``replaces`` shows old → new.
 * "No WhatsApp" on record: saving is required (the backend refuses otherwise); ``blocked`` when it may not be saved.
 */
export interface SaveOffer { mode: "none" | "tick" | "choose"; preset: SaveChoice; replaces: string | null; required: boolean; blocked: boolean }
export function saveOffer(v: ViewLike, number: string | null): SaveOffer {
  const s = v.suggestion;
  const stored = s && s.source === "stored_whatsapp" ? s.number : null;
  if (v.no_whatsapp) {
    return { mode: "none", preset: "save", replaces: null, required: true, blocked: !v.can_save_number };
  }
  if (!v.can_save_number || (stored && number === stored)) {
    return { mode: "none", preset: "once", replaces: null, required: false, blocked: false };
  }
  if (!stored && s && s.source === "registered_mobile" && number === s.number) {
    return { mode: "tick", preset: "save", replaces: null, required: false, blocked: false };
  }
  if (stored) {
    return { mode: "choose", preset: "once", replaces: displayNumber(stored), required: false, blocked: false };
  }
  return { mode: "choose", preset: "save", replaces: null, required: false, blocked: false };
}

/** The request body, or the problem that stops it. */
export function sendBody(v: ViewLike, raw: string, choice: SaveChoice, acknowledged: boolean):
  { body: { recipient: string; kind: Kind; retry_of_id: number | null; save_number: boolean; acknowledge_uncertain: boolean } } | { problem: string } {
  const number = parseWhatsAppNumber(raw);
  if (!number) return { problem: "Enter a valid WhatsApp number." };
  const offer = saveOffer(v, number);
  if (offer.blocked) return { problem: "This customer is marked No WhatsApp. Only someone who can change customers can send to a new number." };
  const l = last(v);
  const uncertain = !!l && l.status === "uncertain";
  if (uncertain && !acknowledged) return { problem: "Confirm that you checked with the customer before sending again." };
  const { kind, retryOf } = kindOf(v);
  const save = offer.required || (offer.mode !== "none" && choice === "save");
  return { body: { recipient: number, kind, retry_of_id: retryOf, save_number: save, acknowledge_uncertain: uncertain && acknowledged } };
}

/** The result line once WhatsApp answered. */
export function resultText(a: AttemptLike, deliveryStatus: boolean): string {
  switch (a.status) {
    case "accepted":
      return `Accepted by WhatsApp at ${fmtTime(a.accepted_at)}.${deliveryStatus ? "" : " Delivery to the phone is not tracked yet."}`;
    case "sent": return `Sent at ${fmtTime(a.sent_at)}.`;
    case "delivered": return `Delivered to the phone at ${fmtTime(a.delivered_at)}.`;
    case "read": return `Read at ${fmtTime(a.read_at)}.`;
    case "uncertain":
      return "WhatsApp did not confirm in time. The message may or may not have been sent. Check with the customer before sending again.";
    case "failed": return a.error_title || "The invoice could not be sent.";
    default: return "";
  }
}
