/**
 * What this browser remembers about a print request whose ANSWER it has not seen (E2). Pure: storage is passed in.
 *
 * The server records at most one request per idempotency key, so a retry is only safe with the SAME key and the same
 * body. Both are written here BEFORE the request is sent, and read again after a reload, a crash or a closed tab. Once
 * the server is known to have recorded it, it is forgotten here: from then on the server's own list of open requests
 * (`openRequests.ts`) holds it, for every user and computer.
 */
import type { PreviewKind } from "./printFlow.ts";

export interface SentRequest {
  key: string;
  kind: PreviewKind;
  ids: number[];
  config_version: number;
  reason: string | null;
  sent_at: string;
}

/** `GET /tag-print/requests/status` */
export type RequestStatus =
  | { recorded: false }
  | { recorded: true; request_id: number; requested_at: string; label_count: number; config_version: number;
      state: "not_opened" | "awaiting_outcome" | "closed" };

type Store = Pick<Storage, "getItem" | "setItem">;

const slot = (userId: number) => `silvix.tagPrint.sent.${userId}`;

function isSent(v: unknown): v is SentRequest {
  const r = v as SentRequest | null;
  return Boolean(r && typeof r.key === "string" && (r.kind === "labels" || r.kind === "test") && Array.isArray(r.ids)
    && Number.isInteger(r.config_version) && !Number.isNaN(Date.parse(r.sent_at)));
}

export function readSent(store: Store, userId: number): SentRequest[] {
  try {
    const all: unknown = JSON.parse(store.getItem(slot(userId)) ?? "[]");
    return (Array.isArray(all) ? all : []).filter(isSent);
  } catch {
    return [];
  }
}

function write(store: Store, userId: number, all: SentRequest[]): boolean {
  try {
    const text = JSON.stringify(all);
    store.setItem(slot(userId), text);
    return store.getItem(slot(userId)) === text;
  } catch {
    return false;
  }
}

/** Adds or replaces the request with this key. False when this browser could not keep it. */
export function rememberSent(store: Store, userId: number, r: SentRequest): boolean {
  return write(store, userId, [...readSent(store, userId).filter((x) => x.key !== r.key), r]);
}

export function forgetSent(store: Store, userId: number, key: string): void {
  write(store, userId, readSent(store, userId).filter((x) => x.key !== key));
}

/** The unanswered request that must be settled before these tags are printed with a new one: the newest that shares a
 *  tag (or the newest TEST ONLY request). */
export function earlierRequest(all: SentRequest[], kind: PreviewKind, ids: readonly number[]): SentRequest | null {
  const wanted = new Set(ids);
  return all.filter((r) => r.kind === kind && (kind === "test" || r.ids.some((i) => wanted.has(i))))
    .sort((a, b) => Date.parse(b.sent_at) - Date.parse(a.sent_at))[0] ?? null;
}

/** Whether an error response proves that this request was not recorded by THIS attempt. Anything else (no answer, a
 *  proxy's error page, an unexpected 5xx) leaves it unknown: the key is kept and the server is asked. */
export function answerKnown(status: number | undefined, code: string | null): boolean {
  if (status === undefined || code === null) return false;
  return status < 500 || code === "database_busy";
}

/** A request without an answer could still be on its way for a moment: it is not dropped before this. */
export const DROP_AFTER_MS = 120_000;
export const canDrop = (r: SentRequest, now = Date.now()) => now - Date.parse(r.sent_at) >= DROP_AFTER_MS;

/** Whether a RETRY that was refused may be forgotten: only when the server says it is not recorded and the first
 *  attempt can no longer be on its way (a "busy" refusal may be caused by that very attempt). */
export const canForgetRetry = (r: SentRequest, status: RequestStatus | null, now = Date.now()) =>
  status?.recorded === false && canDrop(r, now);

export const sameTags = (r: SentRequest, ids: readonly number[]) =>
  r.ids.length === ids.length && ids.every((i) => r.ids.includes(i));
