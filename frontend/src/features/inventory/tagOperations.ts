/**
 * Unresolved receipt-tagging operations, kept in browser storage so that a request
 * whose outcome is unknown (lost response, timeout, server error) can be retried with
 * its ORIGINAL idempotency key, even after a page reload.
 *
 * Lifecycle of one operation (scoped to user + receipt + purchase line):
 *   begin    -> stored BEFORE the request is sent (key + exact payload + fingerprint);
 *               every send attempt is counted in storage before it goes out
 *   success  -> resolved (removed); the next tagging gets a fresh key
 *   definitive failure -> resolved (removed); the user may correct and send a new request.
 *               Definitive = an explicit application refusal (see classifyFailure) that
 *               proves no tagging is committed under the key: on the FIRST attempt any
 *               such refusal; on a RETRY only one the server marks
 *               ``details.idempotency_checked`` (raised after it looked the key up). A
 *               403 on a retry is NOT definitive: authorisation runs before the key
 *               lookup, so an earlier attempt may still have been committed.
 *   any other failure (no response, timeout, 5xx, a 4xx that is not such a refusal)
 *            -> kept; only the identical request may be sent again, with the same key,
 *               until it resolves. The server replays the original result if it had
 *               committed it, or processes it normally if it never arrived.
 *
 * Status check (resolveByStatus): the caller's own record under the key, read with
 * inventory:read (GET /inventory/tag-requests/{key}) — recovery when the user can no
 * longer tag. Recorded for this line -> resolved with that result. Not recorded ->
 * marked as never committed; cleared only by acknowledgement after a fresh receipt.
 *
 * Idempotency conflict (409 "idempotency_conflict"): the conflicting request never
 * changes anything; ``details.resolution`` settles THIS operation:
 *   "recorded_for_this_line" -> done, with the recorded result
 *   "not_this_operation"     -> marked never-committed; acknowledgement clears it
 *   anything else            -> stays blocked
 *
 * Stored entries that cannot be used safely (another format version, a fingerprint
 * that no longer matches, damaged data, an unrecognisable storage key) are NEVER
 * deleted silently and their payload is NEVER sent. They are reported as
 * ``incompatible`` and keep their line blocked (an unrecognisable entry blocks all
 * tagging) until resolved: by a status check of the key they contain (recorded ->
 * removed; not recorded -> removable by acknowledgement), otherwise they stay blocked.
 *
 * If an operation cannot be persisted, it is NOT sent.
 *
 * Pure module (no React, no app imports) so it can be unit-tested with Node's test runner.
 */

/** Browser storage could not record the operation, so it must not be sent. */
export class OperationNotPersistedError extends Error {
  constructor() {
    super("The tagging operation could not be saved in this browser, so it was not sent.");
    this.name = "OperationNotPersistedError";
  }
}

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem(key: string): void;
  key(index: number): string | null;
  readonly length: number;
}

export interface TagScope {
  userId: number;
  receiptNo: string;
  purchaseItemId: number;
}

export type TagPayload = Record<string, unknown>;

export type IncompatibleReason = "unsupported_version" | "fingerprint_mismatch" | "corrupt" | "unidentified";

export interface PendingTagOperation {
  version: 1;
  userId: number;
  receiptNo: string;
  purchaseItemId: number;
  key: string;
  fingerprint: string;
  payload: TagPayload;
  createdAt: string;
  /** Send attempts started. Missing (entries written before this field existed) means
   *  unknown and is treated as "already sent". */
  attempts?: number;
  /** The server confirmed it was never committed under its key (key conflict or status
   *  check): it may be acknowledged and cleared, never re-sent. */
  conflict?: { resolution: "not_this_operation"; at: string; source?: "key_conflict" | "status_check" };
  /** A stored entry that cannot be used safely; its original data is kept untouched. */
  incompatible?: { reason: IncompatibleReason; storageKey: string; raw: string };
}

const ENTRY_PREFIX = "silvix.pendingTag.";
const PREFIX = `${ENTRY_PREFIX}v1:`;
const ENTRY_KEY_RE = /^silvix\.pendingTag\.([^:]+):(\d+):(.+):(\d+)$/;
const IDEMPOTENCY_KEY_RE = /^[A-Za-z0-9_\-:.]{8,128}$/;

const normReceipt = (r: string) => r.trim().toUpperCase();

export function storageKey(scope: TagScope): string {
  return `${PREFIX}${scope.userId}:${normReceipt(scope.receiptNo)}:${scope.purchaseItemId}`;
}

/** Canonical JSON (object keys sorted at every level): equal payloads -> equal strings. */
export function fingerprint(value: unknown): string {
  const canon = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(canon);
    if (v && typeof v === "object") {
      return Object.keys(v as Record<string, unknown>).sort().reduce<Record<string, unknown>>((o, k) => {
        const x = (v as Record<string, unknown>)[k];
        if (x !== undefined) o[k] = canon(x);
        return o;
      }, {});
    }
    return v;
  };
  return JSON.stringify(canon(value));
}

function sameScope(op: { userId: number; receiptNo: string; purchaseItemId: number }, scope: TagScope): boolean {
  return op.userId === scope.userId
    && normReceipt(op.receiptNo) === normReceipt(scope.receiptNo)
    && op.purchaseItemId === scope.purchaseItemId;
}

/** Read one stored entry. Never returns null for existing data: unusable data becomes
 *  an ``incompatible`` operation that keeps the original text. */
function parseEntry(entryKey: string, raw: string): PendingTagOperation {
  const m = ENTRY_KEY_RE.exec(entryKey);
  let obj: Record<string, unknown> | null = null;
  try {
    const v = JSON.parse(raw);
    obj = v && typeof v === "object" ? (v as Record<string, unknown>) : null;
  } catch {
    obj = null;
  }
  const storedKey = obj && typeof obj.key === "string" && IDEMPOTENCY_KEY_RE.test(obj.key) ? obj.key : "";
  const incompatible = (reason: IncompatibleReason): PendingTagOperation => ({
    version: 1,
    userId: m ? Number(m[2]) : -1,
    receiptNo: m ? m[3] : "",
    purchaseItemId: m ? Number(m[4]) : -1,
    key: storedKey,
    fingerprint: "",
    payload: {},
    createdAt: obj && typeof obj.createdAt === "string" ? obj.createdAt : "",
    incompatible: { reason, storageKey: entryKey, raw },
  });
  if (!m) return incompatible("unidentified");
  if (m[1] !== "v1" || (obj && obj.version !== 1)) return incompatible(obj ? "unsupported_version" : "corrupt");
  if (!obj) return incompatible("corrupt");
  const op = obj as unknown as PendingTagOperation;
  const wellFormed = storedKey !== "" && typeof op.userId === "number" && typeof op.receiptNo === "string"
    && typeof op.purchaseItemId === "number" && !!op.payload && typeof op.payload === "object"
    && typeof op.fingerprint === "string" && typeof op.createdAt === "string";
  if (!wellFormed) return incompatible("corrupt");
  if (op.fingerprint !== fingerprint(op.payload)) return incompatible("fingerprint_mismatch");
  if (!sameScope(op, { userId: Number(m[2]), receiptNo: m[3], purchaseItemId: Number(m[4]) })) {
    return incompatible("corrupt");
  }
  // A malformed conflict mark is ignored: the operation then stays a plain, blocked one.
  if (op.conflict !== undefined
      && !(op.conflict && op.conflict.resolution === "not_this_operation" && typeof op.conflict.at === "string")) {
    delete op.conflict;
  }
  if (op.attempts !== undefined && !(Number.isInteger(op.attempts) && op.attempts >= 0)) delete op.attempts;
  return op;
}

/** Every stored entry of this feature (any version), parsed. */
function allEntries(store: KeyValueStore): PendingTagOperation[] {
  const out: PendingTagOperation[] = [];
  for (let i = 0; i < store.length; i++) {
    const k = store.key(i);
    if (!k || !k.startsWith(ENTRY_PREFIX)) continue;
    const raw = store.getItem(k);
    if (raw !== null) out.push(parseEntry(k, raw));
  }
  return out;
}

/** The unresolved operation blocking this user/receipt/line, if any. An unrecognisable
 *  entry blocks every line; an incompatible one wins over a usable one. Never deletes. */
export function readPending(store: KeyValueStore, scope: TagScope): PendingTagOperation | null {
  const entries = allEntries(store);
  const unidentified = entries.find((e) => e.incompatible?.reason === "unidentified");
  if (unidentified) return unidentified;
  const mine = entries.filter((e) => sameScope(e, scope));
  return mine.find((e) => e.incompatible) ?? mine[0] ?? null;
}

/** Every unresolved operation of this user (plus unrecognisable entries), oldest first. */
export function listPending(store: KeyValueStore, userId: number): PendingTagOperation[] {
  return allEntries(store)
    .filter((e) => e.userId === userId || e.incompatible?.reason === "unidentified")
    .sort((a, b) => a.createdAt.localeCompare(b.createdAt));
}

export type BeginResult =
  | { ok: true; op: PendingTagOperation; reused: boolean }
  | { ok: false; pending: PendingTagOperation };

/**
 * Start (or retry) a tagging operation. Must be called BEFORE sending the request.
 * - An unresolved operation with the identical payload -> its original key (a retry).
 * - An unresolved operation with a different payload, a marked (never-committed) one,
 *   or an incompatible entry -> refused: it must be resolved first.
 * - None -> a new operation with a fresh key, persisted now.
 */
export function beginOperation(
  store: KeyValueStore, scope: TagScope, payload: TagPayload, newKey: () => string,
  now: () => Date = () => new Date(),
): BeginResult {
  if (payload.purchase_item_id !== scope.purchaseItemId
      || normReceipt(String(payload.receipt_no ?? "")) !== normReceipt(scope.receiptNo)) {
    throw new Error("Tagging payload does not match its purchase line.");
  }
  const fp = fingerprint(payload);
  const existing = readPending(store, scope);
  if (existing) {
    if (existing.incompatible || existing.conflict) return { ok: false, pending: existing };
    return existing.fingerprint === fp ? { ok: true, op: existing, reused: true } : { ok: false, pending: existing };
  }
  const op: PendingTagOperation = {
    version: 1, userId: scope.userId, receiptNo: scope.receiptNo, purchaseItemId: scope.purchaseItemId,
    key: newKey(), fingerprint: fp, payload, createdAt: now().toISOString(), attempts: 0,
  };
  writeVerified(store, storageKey(scope), JSON.stringify(op));
  return { ok: true, op, reused: false };
}

function writeVerified(store: KeyValueStore, k: string, raw: string): void {
  try {
    store.setItem(k, raw);
  } catch {
    throw new OperationNotPersistedError();         // e.g. storage blocked or full
  }
  if (store.getItem(k) !== raw) throw new OperationNotPersistedError();
}

/** Count a send attempt in storage before the request goes out. */
function recordAttempt(store: KeyValueStore, op: PendingTagOperation): PendingTagOperation {
  // Unknown history (older entry without the field) counts as already sent once.
  const next: PendingTagOperation = { ...op, attempts: (op.attempts ?? 1) + 1 };
  writeVerified(store, storageKey(op), JSON.stringify(next));
  return next;
}

/** The operation is settled (success or definitive failure): forget it. Only removes
 *  the stored entry if it is still this (usable) operation. */
export function resolveOperation(store: KeyValueStore, op: PendingTagOperation): void {
  if (op.incompatible) return;
  const k = storageKey(op);
  const raw = store.getItem(k);
  if (raw === null) return;
  const current = parseEntry(k, raw);
  if (!current.incompatible && current.key === op.key) store.removeItem(k);
}

export type ConflictResolution =
  | { resolution: "recorded_for_this_line"; recorded: Record<string, unknown> }
  | { resolution: "not_this_operation" }
  | { resolution: "undetermined" };

/** The server's 409 "idempotency_conflict" answer, or null for any other failure. */
export function conflictResolution(error: unknown): ConflictResolution | null {
  const res = (error as { response?: { status?: unknown; data?: unknown } } | null)?.response;
  const data = res?.data as { code?: unknown; details?: unknown } | null | undefined;
  if (res?.status !== 409 || !data || typeof data !== "object" || data.code !== "idempotency_conflict") return null;
  const d = data.details as { tagging_performed?: unknown; resolution?: unknown; recorded?: unknown } | undefined;
  // Only an explicit statement that this request performed nothing is trusted.
  if (!d || typeof d !== "object" || d.tagging_performed !== false) return { resolution: "undetermined" };
  if (d.resolution === "recorded_for_this_line" && d.recorded && typeof d.recorded === "object"
      && Array.isArray((d.recorded as { created?: unknown }).created)) {
    return { resolution: "recorded_for_this_line", recorded: d.recorded as Record<string, unknown> };
  }
  if (d.resolution === "not_this_operation") return { resolution: "not_this_operation" };
  return { resolution: "undetermined" };
}

/** Mark a stored operation as never committed under its key. Null if it cannot be stored. */
function markConflict(
  store: KeyValueStore, op: PendingTagOperation, at: string, source: "key_conflict" | "status_check",
): PendingTagOperation | null {
  const marked: PendingTagOperation = { ...op, conflict: { resolution: "not_this_operation", at, source } };
  try {
    writeVerified(store, storageKey(op), JSON.stringify(marked));
  } catch {
    return null;
  }
  return marked;
}

/**
 * The employee has reviewed the refreshed receipt for an operation the server
 * confirmed was never committed under its key: clear it so a new operation (fresh
 * key) can start. Refused (false) for any operation that is not so marked.
 */
export function acknowledgeConflict(store: KeyValueStore, scope: TagScope, key: string): boolean {
  const op = readPending(store, scope);
  if (!op || op.incompatible || op.key !== key || op.conflict?.resolution !== "not_this_operation") return false;
  store.removeItem(storageKey(scope));
  return readPending(store, scope) === null;
}

export type FailureKind = "definitive" | "uncertain";

/**
 * Application refusals that prove THIS request tagged nothing: the application's own
 * error envelope ({code, message, details}) with one of these status/code pairs.
 * Anything else is uncertain: no response, timeouts, any 5xx, a 4xx without the
 * application envelope (e.g. from a proxy or gateway), 401 (re-authentication; the
 * same request is retried after signing in), FastAPI's own request-validation 422,
 * 409 "idempotency_conflict", and 503 "database_busy" (a lock wait ran out: nothing was
 * saved, but the same request is simply retried). Whether such a refusal also settles an
 * EARLIER attempt is decided in runTagOperation (see ``idempotencyChecked``).
 * 409 "tag_weight_exceeded" (GM-012) is checked under the purchase lock before anything
 * is written, so it proves nothing was tagged, like the piece-quantity 409 "conflict".
 */
const DEFINITIVE_APP_ERRORS: Readonly<Record<number, readonly string[]>> = {
  403: ["permission_denied"],
  404: ["not_found"],
  409: ["conflict", "tag_weight_exceeded"],
  422: ["validation_error"],
};

export function classifyFailure(error: unknown): FailureKind {
  const res = (error as { response?: { status?: unknown; data?: unknown } } | null)?.response;
  if (!res || typeof res.status !== "number") return "uncertain";
  const data = res.data as { code?: unknown; message?: unknown } | null | undefined;
  const code = data && typeof data === "object" ? data.code : undefined;
  const isEnvelope = typeof code === "string" && typeof data?.message === "string";
  return isEnvelope && (DEFINITIVE_APP_ERRORS[res.status] ?? []).includes(code as string) ? "definitive" : "uncertain";
}

/** True when the server states it looked the key up (under the purchase lock) and found
 *  no tagging committed under it before refusing: only then does a refusal of a RETRY
 *  also settle the earlier attempt(s). */
export function idempotencyChecked(error: unknown): boolean {
  const d = (error as { response?: { data?: { details?: { idempotency_checked?: unknown } } } } | null)
    ?.response?.data?.details;
  return !!d && typeof d === "object" && d.idempotency_checked === true;
}

const httpStatus = (error: unknown) =>
  (error as { response?: { status?: unknown } } | null)?.response?.status;

export type RunOutcome<R> =
  /** The server answered success (new tagging, or the replay of a committed one), or a
   *  key conflict returned this operation's recorded result (``fromConflict``). */
  | { kind: "done"; result: R; op: PendingTagOperation; refreshed: boolean; fromConflict?: boolean }
  /** Key conflict. ``safeToRestart``: the server confirmed this operation was never
   *  committed; it is kept (marked) until acknowledged. Otherwise it stays blocked. */
  | { kind: "conflict"; op: PendingTagOperation; refreshed: boolean; safeToRestart: boolean; error: unknown }
  /** Not sent: another operation on this line is unresolved (or incompatible). */
  | { kind: "blocked"; pending: PendingTagOperation }
  /** Not sent: the operation could not be stored, so it could not be recovered. */
  | { kind: "unpersisted" }
  /** Refused, and provably nothing is committed under its key: the operation is cleared. */
  | { kind: "rejected"; error: unknown; refreshed: boolean }
  /** Outcome unknown: kept for an identical retry with the same key (or a status
   *  check). ``forbidden``: the server refused permission before looking at the key. */
  | { kind: "uncertain"; error: unknown; op: PendingTagOperation; refreshed: boolean; forbidden: boolean };

/**
 * Run (or retry) one tagging operation end to end. ``refresh`` re-reads the receipt
 * from the server and resolves to whether that worked; it is called after every
 * attempt, because a failed request may still have been committed.
 */
export async function runTagOperation<R>(deps: {
  store: KeyValueStore;
  scope: TagScope;
  payload: TagPayload;
  newKey: () => string;
  send: (payload: TagPayload, key: string) => Promise<R>;
  refresh: () => Promise<boolean>;
  now?: () => Date;
}): Promise<RunOutcome<R>> {
  let begun: BeginResult;
  let op: PendingTagOperation;
  try {
    begun = beginOperation(deps.store, deps.scope, deps.payload, deps.newKey, deps.now);
    if (!begun.ok) return { kind: "blocked", pending: begun.pending };
    op = recordAttempt(deps.store, begun.op);
  } catch (e) {
    if (e instanceof OperationNotPersistedError) return { kind: "unpersisted" };
    throw e;
  }
  const firstAttempt = begun.op.attempts === 0;
  const refresh = () => deps.refresh().catch(() => false);
  try {
    const result = await deps.send(op.payload, op.key);
    resolveOperation(deps.store, op);
    return { kind: "done", result, op, refreshed: await refresh() };
  } catch (error) {
    const conflict = conflictResolution(error);
    if (conflict) {
      if (conflict.resolution === "recorded_for_this_line") {
        resolveOperation(deps.store, op);
        return { kind: "done", result: conflict.recorded as R, op, refreshed: await refresh(), fromConflict: true };
      }
      const marked = conflict.resolution === "not_this_operation"
        ? markConflict(deps.store, op, (deps.now ?? (() => new Date()))().toISOString(), "key_conflict")
        : null;
      return { kind: "conflict", op: marked ?? op, refreshed: await refresh(), safeToRestart: Boolean(marked), error };
    }
    if (classifyFailure(error) === "definitive" && (firstAttempt || idempotencyChecked(error))) {
      resolveOperation(deps.store, op);
      return { kind: "rejected", error, refreshed: await refresh() };
    }
    return { kind: "uncertain", error, op, refreshed: await refresh(), forbidden: httpStatus(error) === 403 };
  }
}

// ------------------------------------------------------------------ status check (recovery)

/** The caller's own record under a key (GET /inventory/tag-requests/{key}). */
export type StatusAnswer =
  | { recorded: true; receiptNo: string; purchaseItemId: number; result: Record<string, unknown> }
  | { recorded: false };

/** A 404 application answer from the status endpoint means "nothing recorded for you
 *  under this key"; null for any other failure (which leaves the operation blocked). */
export function notRecordedAnswer(error: unknown): StatusAnswer | null {
  const res = (error as { response?: { status?: unknown; data?: unknown } } | null)?.response;
  const data = res?.data as { code?: unknown; details?: { recorded?: unknown } } | null | undefined;
  return res?.status === 404 && data && data.code === "not_found" && data.details?.recorded === false
    ? { recorded: false } : null;
}

/** In-memory permission, after a "not recorded" status check, to remove one incompatible
 *  entry (only if its stored text is still exactly what was checked). */
export interface IncompatibleAck { storageKey: string; raw: string; key: string }

export type StatusOutcome<R> =
  /** Committed for this line under its key: resolved with that result. */
  | { kind: "done"; result: R; refreshed: boolean }
  /** Not committed under its key for this line. A usable operation is marked and can be
   *  acknowledged (``ackable``); an incompatible entry gets ``incompatibleAck``. */
  | { kind: "not_recorded"; op: PendingTagOperation; ackable: boolean; incompatibleAck?: IncompatibleAck; refreshed: boolean }
  /** No answer could be established (no usable key, no permission, connection): stays blocked. */
  | { kind: "unknown"; error?: unknown; refreshed: boolean };

export async function resolveByStatus<R>(deps: {
  store: KeyValueStore;
  op: PendingTagOperation;
  fetchStatus: (key: string) => Promise<StatusAnswer>;
  refresh: () => Promise<boolean>;
  now?: () => Date;
}): Promise<StatusOutcome<R>> {
  const { store, op } = deps;
  const refresh = () => deps.refresh().catch(() => false);
  if (!op.key || op.userId < 0 || op.purchaseItemId < 0) return { kind: "unknown", refreshed: await refresh() };
  let answer: StatusAnswer;
  try {
    answer = await deps.fetchStatus(op.key);
  } catch (error) {
    const nr = notRecordedAnswer(error);
    if (!nr) return { kind: "unknown", error, refreshed: await refresh() };
    answer = nr;
  }
  const sameLine = answer.recorded
    && answer.purchaseItemId === op.purchaseItemId && normReceipt(answer.receiptNo) === normReceipt(op.receiptNo);
  if (answer.recorded && sameLine) {
    if (op.incompatible) {
      if (store.getItem(op.incompatible.storageKey) === op.incompatible.raw) store.removeItem(op.incompatible.storageKey);
    } else {
      resolveOperation(store, op);
    }
    return { kind: "done", result: answer.result as R, refreshed: await refresh() };
  }
  // Nothing committed under this key for this line (a key holds one tagging only).
  if (op.incompatible) {
    return {
      kind: "not_recorded", op, ackable: false, refreshed: await refresh(),
      incompatibleAck: { storageKey: op.incompatible.storageKey, raw: op.incompatible.raw, key: op.key },
    };
  }
  const marked = markConflict(store, op, (deps.now ?? (() => new Date()))().toISOString(), "status_check");
  return { kind: "not_recorded", op: marked ?? op, ackable: Boolean(marked), refreshed: await refresh() };
}

/** Remove an incompatible entry after a "not recorded" status check of its key and a
 *  refreshed receipt. Refused if the stored text changed since it was checked. */
export function acknowledgeIncompatible(store: KeyValueStore, ack: IncompatibleAck): boolean {
  if (store.getItem(ack.storageKey) !== ack.raw) return false;
  store.removeItem(ack.storageKey);
  return store.getItem(ack.storageKey) === null;
}

/** Browser storage after a write/read-back probe, or null when it cannot be used
 *  (blocked site data, disabled storage, quota 0). There is deliberately NO in-memory
 *  fallback: it would not survive a reload, so tagging is refused instead. */
export function usableStorage(get: () => KeyValueStore): KeyValueStore | null {
  try {
    const s = get();
    const probe = "silvix.storage-probe";
    s.setItem(probe, "1");
    const ok = s.getItem(probe) === "1";
    s.removeItem(probe);
    return ok ? s : null;
  } catch {
    return null;
  }
}
