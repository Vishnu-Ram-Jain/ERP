/**
 * Unit tests for the unresolved-tagging-operation lifecycle (src/features/inventory/tagOperations.ts).
 * Run with Node's built-in runner (no extra dependency):  npm test
 *
 * A small fake server mirrors the backend contract: one result per idempotency key
 * (replayed for the same key + same request, 409 for a different request), pieces
 * capped at the line quantity. The "browser storage" is a store whose contents survive
 * a simulated page reload (a new store object over the same data).
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  acknowledgeConflict, acknowledgeIncompatible, beginOperation, classifyFailure, conflictResolution, fingerprint,
  idempotencyChecked, listPending, readPending, resolveByStatus, resolveOperation, runTagOperation, storageKey,
  usableStorage,
  type KeyValueStore, type StatusAnswer, type TagPayload, type TagScope,
} from "../src/features/inventory/tagOperations.ts";

const scope: TagScope = { userId: 7, receiptNo: "M2627RMO0013", purchaseItemId: 29 };
const body = (quantity: number): TagPayload => ({
  receipt_no: "M2627RMO0013", purchase_item_id: 29, inward_type_id: null, quantity,
});

let n = 0;
const keys = () => `key-${String(++n).padStart(8, "0")}`;

/** Session storage that survives a "reload": reloads build a new view over the same map. */
function sessionLike(backing = new Map<string, string>()) {
  const view = (): KeyValueStore => ({
    getItem: (k) => backing.get(k) ?? null,
    setItem: (k, v) => { backing.set(k, v); },
    removeItem: (k) => { backing.delete(k); },
    key: (i) => Array.from(backing.keys())[i] ?? null,
    get length() { return backing.size; },
  });
  return { store: view(), reload: () => view(), backing };
}

type ErrorBody = { code?: string; message?: string; detail?: unknown } | string | null;
class HttpError extends Error {
  response: { status: number; data: ErrorBody };
  constructor(status: number, data: ErrorBody) {
    super(`HTTP ${status}`);
    this.response = { status, data };
  }
}
/** The backend's application error envelope. */
const appError = (status: number, code: string, message = "refused", details: Record<string, unknown> = {}) =>
  new HttpError(status, { code, message, details } as ErrorBody);
/** The backend's idempotency-conflict answer with a given ``details`` object. */
const keyConflict = (details: Record<string, unknown>) =>
  appError(409, "idempotency_conflict", "key conflict", details);
const memoryStore = () => sessionLike().store;
const networkError = () => Object.assign(new Error("Network Error"), { code: "ERR_NETWORK" });

/** Fake backend: idempotent tagging of one line with ``qty`` pieces. */
function fakeServer(qty: number) {
  const byKey = new Map<string, { fp: string; tags: string[] }>();
  const assets: string[] = [];
  let down = false;
  let loseNextResponse = false;
  const sent: { key: string; quantity: unknown }[] = [];
  return {
    assets, sent,
    set down(v: boolean) { down = v; },
    loseNext() { loseNextResponse = true; },
    async send(payload: TagPayload, key: string) {
      sent.push({ key, quantity: payload.quantity });
      if (down) throw networkError();                         // never reached the server
      const fp = fingerprint(payload);
      const prev = byKey.get(key);
      let result: { tags: string[]; replayed: boolean };
      if (prev) {
        if (prev.fp !== fp) throw appError(409, "idempotency_conflict", "key used for a different request");
        result = { tags: prev.tags, replayed: true };
      } else {
        const want = Number(payload.quantity);
        if (want > qty - assets.length) {
          throw appError(409, "conflict", `Only ${qty - assets.length} piece(s) pending`);
        }
        const tags = Array.from({ length: want }, () => `AGAR-PC-${String(assets.length + 1).padStart(6, "0")}`)
          .map((t, i) => t.replace(/\d+$/, String(assets.length + 1 + i).padStart(6, "0")));
        assets.push(...tags);
        byKey.set(key, { fp, tags });
        result = { tags, replayed: false };
      }
      if (loseNextResponse) { loseNextResponse = false; throw networkError(); } // committed, response lost
      return result;
    },
    receipt() { return { tagged: assets.length, pending: qty - assets.length }; },
  };
}

function run(store: KeyValueStore, server: ReturnType<typeof fakeServer>, quantity: number, refresh?: () => Promise<boolean>) {
  const seen: { tagged: number; pending: number }[] = [];
  return {
    seen,
    outcome: runTagOperation({
      store, scope, payload: body(quantity), newKey: keys,
      send: (p, k) => server.send(p, k),
      refresh: refresh ?? (async () => { seen.push(server.receipt()); return true; }),
    }),
  };
}

// ------------------------------------------------------------------ 1. failure + refresh
test("a failed request refreshes the receipt and keeps the operation pending", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  server.loseNext();                                           // committed, response lost
  const r = run(s.store, server, 2);
  const out = await r.outcome;
  assert.equal(out.kind, "uncertain");
  assert.equal(out.kind === "uncertain" && out.refreshed, true);
  assert.deepEqual(r.seen, [{ tagged: 2, pending: 8 }]);       // fresh counts from the server
  const pending = readPending(s.store, scope);
  assert.ok(pending && pending.payload.quantity === 2);
});

// ------------------------------------------------------------------ 2. refresh also fails
test("a failed refresh does not lose the pending key", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  server.down = true;
  const r = run(s.store, server, 2, async () => { throw new Error("refresh failed"); });
  const out = await r.outcome;
  assert.equal(out.kind, "uncertain");
  assert.equal(out.kind === "uncertain" && out.refreshed, false);
  const pending = readPending(s.store, scope);
  assert.ok(pending);
  assert.equal(pending.key, server.sent[0].key);
});

// ------------------------------------------------------------------ 3 + 4 + 5. lost response, reload, retry
test("server commits, response is lost, page reloads: the retry replays with the original key", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  server.loseNext();
  assert.equal((await run(s.store, server, 2).outcome).kind, "uncertain");
  assert.equal(server.assets.length, 2);

  const afterReload = s.reload();                              // new page, same session storage
  const found = listPending(afterReload, scope.userId);
  assert.equal(found.length, 1);
  assert.equal(found[0].key, server.sent[0].key);

  const retry = await run(afterReload, server, 2).outcome;     // the employee retries it
  assert.equal(retry.kind, "done");
  assert.equal(server.sent[1].key, server.sent[0].key);        // same key reused after reload
  assert.equal(retry.kind === "done" && (retry.result as { replayed: boolean }).replayed, true);
  assert.equal(server.assets.length, 2);                       // no duplicate assets
  assert.equal(readPending(afterReload, scope), null);         // resolved and cleared
});

test("a request that never reached the server is processed normally on retry after reload", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  server.down = true;
  await run(s.store, server, 3).outcome;
  server.down = false;
  const afterReload = s.reload();
  const retry = await run(afterReload, server, 3).outcome;
  assert.equal(retry.kind, "done");
  assert.equal(retry.kind === "done" && (retry.result as { replayed: boolean }).replayed, false);
  assert.equal(server.sent[1].key, server.sent[0].key);
  assert.equal(server.assets.length, 3);
});

// ------------------------------------------------------------------ 6. changed payload
test("a pending key is never sent with a changed payload; the change waits until it resolves", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  server.down = true;
  await run(s.store, server, 2).outcome;
  server.down = false;
  const changed = await run(s.reload(), server, 4).outcome;
  assert.equal(changed.kind, "blocked");
  assert.equal(server.sent.length, 1);                         // nothing sent with the old key
  assert.equal(changed.kind === "blocked" && changed.pending.payload.quantity, 2);

  assert.equal((await run(s.store, server, 2).outcome).kind, "done");   // resolve it first
  const next = await run(s.store, server, 4).outcome;                   // now a new operation
  assert.equal(next.kind, "done");
  assert.notEqual(server.sent[2].key, server.sent[0].key);
  assert.equal(server.assets.length, 6);
});

// ------------------------------------------------------------------ 7. fresh key after success
test("each new operation after a success gets a fresh key", async () => {
  const s = sessionLike(); const server = fakeServer(10);
  assert.equal((await run(s.store, server, 2).outcome).kind, "done");
  assert.equal((await run(s.store, server, 2).outcome).kind, "done"); // same quantity, new operation
  assert.notEqual(server.sent[0].key, server.sent[1].key);
  assert.equal(server.assets.length, 4);
  assert.equal(listPending(s.store, scope.userId).length, 0);
});

// ------------------------------------------------------------------ definitive failure
test("an explicit application refusal clears the operation so the user can correct it", async () => {
  const s = sessionLike(); const server = fakeServer(3);
  const out = await run(s.store, server, 5).outcome;           // more than pending -> 409
  assert.equal(out.kind, "rejected");
  assert.equal(readPending(s.store, scope), null);
  assert.equal((await run(s.store, server, 3).outcome).kind, "done");
  assert.notEqual(server.sent[1].key, server.sent[0].key);
});

test("only explicit application refusals are definitive", () => {
  // The tagging service's own refusals (raised before commit, rolled back).
  assert.equal(classifyFailure(appError(403, "permission_denied")), "definitive");
  assert.equal(classifyFailure(appError(404, "not_found")), "definitive");
  assert.equal(classifyFailure(appError(409, "conflict")), "definitive");
  assert.equal(classifyFailure(appError(422, "validation_error")), "definitive");
});

test("ambiguous or unknown answers are uncertain", () => {
  const cases: [string, unknown][] = [
    ["key belongs to another request", appError(409, "idempotency_conflict")],
    ["code does not match its status", appError(409, "not_found")],
    ["unknown application code", appError(400, "error")],
    ["401 (sign in again, then retry)", new HttpError(401, { detail: "Could not validate credentials" })],
    ["FastAPI request-validation 422", new HttpError(422, { detail: [{ msg: "field required" }] })],
    ["proxy 404 without envelope", new HttpError(404, "<html>Not Found</html>")],
    ["proxy 404 with FastAPI default body", new HttpError(404, { detail: "Not Found" })],
    ["envelope without message", new HttpError(409, { code: "conflict" })],
    ["408 timeout", new HttpError(408, null)],
    ["413 too large", new HttpError(413, null)],
    ["429 rate limit", new HttpError(429, { code: "conflict", message: "slow down" })],
    ["500", appError(500, "error")],
    ["502 proxy", new HttpError(502, "Bad Gateway")],
    ["503", new HttpError(503, null)],
    ["504", new HttpError(504, null)],
    ["no response (network)", networkError()],
    ["timeout without response", { code: "ECONNABORTED" }],
    ["not an error object", undefined],
  ];
  for (const [label, err] of cases) assert.equal(classifyFailure(err), "uncertain", label);
});

test("a key conflict without an established outcome keeps the operation blocked", async () => {
  const s = sessionLike();
  const conflict = await runTagOperation({
    store: s.store, scope, payload: body(2), newKey: keys,
    send: async () => { throw appError(409, "idempotency_conflict"); },
    refresh: async () => true,
  });
  assert.equal(conflict.kind, "conflict");
  assert.equal(conflict.kind === "conflict" && conflict.safeToRestart, false);
  const kept = readPending(s.store, scope);
  assert.ok(kept && !kept.conflict);
  assert.equal(acknowledgeConflict(s.store, scope, kept.key), false);   // no way to discard it
});

// ------------------------------------------------------------------ idempotency-conflict resolution
const runWith = (store: KeyValueStore, send: () => Promise<unknown>, refresh = async () => true, qty = 2) =>
  runTagOperation({ store, scope, payload: body(qty), newKey: keys, send, refresh });

test("conflict 'recorded_for_this_line': the recorded result settles the operation", async () => {
  const s = sessionLike();
  const recorded = { created: [{ id: 5, tag_number: "AGAR-PC-000005" }], line: {}, warnings: [] };
  let sent = 0;
  const out = await runWith(s.store, async () => {
    sent++;
    throw keyConflict({ tagging_performed: false, resolution: "recorded_for_this_line", recorded });
  });
  assert.equal(out.kind, "done");
  assert.ok(out.kind === "done" && out.fromConflict === true);
  assert.deepEqual(out.kind === "done" && out.result, recorded);
  assert.equal(sent, 1);
  assert.equal(readPending(s.store, scope), null);                      // resolved, not discarded blindly
});

test("conflict 'not_this_operation': kept, marked, never re-sent, cleared only by acknowledgement", async () => {
  const s = sessionLike();
  let sent = 0;
  const out = await runWith(s.store, async () => {
    sent++;
    throw keyConflict({ tagging_performed: false, resolution: "not_this_operation" });
  });
  assert.equal(out.kind, "conflict");
  assert.ok(out.kind === "conflict" && out.safeToRestart && out.refreshed);
  const original = readPending(s.reload(), scope);                      // survives a reload, marked
  assert.ok(original && original.conflict?.resolution === "not_this_operation");

  // Neither the same request nor a different one is sent while it is unacknowledged.
  const same = await runWith(s.reload(), async () => { sent++; return {}; });
  const other = await runWith(s.reload(), async () => { sent++; return {}; }, async () => true, 5);
  assert.equal(same.kind, "blocked");
  assert.equal(other.kind, "blocked");
  assert.equal(sent, 1);

  assert.equal(acknowledgeConflict(s.store, scope, "some-other-key-123"), false);  // only that operation
  assert.ok(readPending(s.store, scope));
  assert.equal(acknowledgeConflict(s.store, scope, original.key), true);
  assert.equal(readPending(s.store, scope), null);

  const fresh = await runWith(s.store, async () => ({ created: [] }));     // a new operation
  assert.equal(fresh.kind, "done");
  assert.ok(fresh.kind === "done" && fresh.op.key !== original.key);
});

test("conflict answers that do not establish the outcome keep the operation blocked", async () => {
  const unsafe: Record<string, unknown>[] = [
    { tagging_performed: false, resolution: "undetermined" },
    { resolution: "not_this_operation" },                               // no explicit tagging_performed=false
    { tagging_performed: true, resolution: "not_this_operation" },
    { tagging_performed: false, resolution: "recorded_for_this_line" },  // no recorded result
    { tagging_performed: false, resolution: "something_new" },
    {},
  ];
  for (const details of unsafe) {
    const s = sessionLike();
    const out = await runWith(s.store, async () => { throw keyConflict(details); });
    assert.equal(out.kind, "conflict", JSON.stringify(details));
    assert.equal(out.kind === "conflict" && out.safeToRestart, false, JSON.stringify(details));
    const kept = readPending(s.store, scope);
    assert.ok(kept && !kept.conflict, JSON.stringify(details));
    assert.equal(acknowledgeConflict(s.store, scope, kept.key), false, JSON.stringify(details));
  }
});

test("if the conflict mark cannot be stored, the operation is not acknowledgeable", async () => {
  const s = sessionLike();
  let writes = 0;
  const flaky: KeyValueStore = {                                         // 1st write ok, later writes fail
    getItem: (k) => s.store.getItem(k), removeItem: (k) => s.store.removeItem(k),
    setItem: (k, v) => { if (++writes > 1) throw new Error("QuotaExceededError"); s.store.setItem(k, v); },
    key: (i) => s.store.key(i), get length() { return s.store.length; },
  };
  const out = await runWith(flaky, async () => {
    throw keyConflict({ tagging_performed: false, resolution: "not_this_operation" });
  });
  assert.equal(out.kind === "conflict" && out.safeToRestart, false);
  const kept = readPending(s.store, scope);
  assert.ok(kept && !kept.conflict);
  assert.equal(acknowledgeConflict(s.store, scope, kept.key), false);
});

test("acknowledgement is refused for ordinary pending operations and tampered marks", async () => {
  const s = sessionLike();
  const begun = beginOperation(s.store, scope, body(2), keys);
  assert.ok(begun.ok);
  assert.equal(acknowledgeConflict(s.store, scope, begun.op.key), false);   // plain unconfirmed op
  const k = storageKey(scope);
  const stored = JSON.parse(s.store.getItem(k)!);
  stored.conflict = { resolution: "not_this_operation" };                   // no timestamp: malformed
  s.store.setItem(k, JSON.stringify(stored));
  assert.equal(acknowledgeConflict(s.store, scope, begun.op.key), false);
  assert.ok(readPending(s.store, scope));
});

test("conflictResolution only reads the server's idempotency-conflict answer", () => {
  assert.equal(conflictResolution(appError(409, "conflict")), null);
  assert.equal(conflictResolution(networkError()), null);
  assert.equal(conflictResolution(new HttpError(500, { code: "idempotency_conflict", message: "x" })), null);
  assert.deepEqual(conflictResolution(keyConflict({ tagging_performed: false, resolution: "not_this_operation" })),
    { resolution: "not_this_operation" });
});

test("a 401 keeps the operation so it is retried after signing in", async () => {
  const s = sessionLike();
  const out = await runTagOperation({
    store: s.store, scope, payload: body(2), newKey: keys,
    send: async () => { throw new HttpError(401, { detail: "Not authenticated" }); },
    refresh: async () => false,
  });
  assert.equal(out.kind, "uncertain");
  assert.ok(readPending(s.store, scope));
});

// ------------------------------------------------------------------ storage that cannot persist
test("nothing is sent when the operation cannot be stored", async () => {
  const blocked: KeyValueStore = {
    getItem: () => null, setItem: () => { throw new Error("QuotaExceededError"); },
    removeItem: () => {}, key: () => null, length: 0,
  };
  const dropping: KeyValueStore = {                               // accepts writes, keeps nothing
    getItem: () => null, setItem: () => {}, removeItem: () => {}, key: () => null, length: 0,
  };
  for (const store of [blocked, dropping]) {
    let sent = 0;
    const out = await runTagOperation({
      store, scope, payload: body(2), newKey: keys,
      send: async () => { sent++; return {}; }, refresh: async () => true,
    });
    assert.equal(out.kind, "unpersisted");
    assert.equal(sent, 0);
  }
});

test("unusable browser storage is detected up front (no in-memory fallback)", () => {
  assert.equal(usableStorage(() => { throw new Error("SecurityError: access denied"); }), null);
  assert.equal(usableStorage(() => ({
    getItem: () => null, setItem: () => { throw new Error("QuotaExceededError"); },
    removeItem: () => {}, key: () => null, length: 0,
  })), null);
  const ok = sessionLike().store;
  assert.equal(usableStorage(() => ok), ok);
  assert.equal(ok.length, 0);                                     // the probe leaves nothing behind
});

// ------------------------------------------------------------------ scoping & integrity
test("operations are scoped to user, receipt and line", async () => {
  const st = memoryStore();
  const a = beginOperation(st, scope, body(2), keys);
  assert.ok(a.ok);
  const otherUser = { ...scope, userId: 8 };
  assert.equal(readPending(st, otherUser), null);
  assert.equal(listPending(st, 8).length, 0);
  const otherLine = { ...scope, purchaseItemId: 30 };
  const b = beginOperation(st, otherLine, { ...body(2), purchase_item_id: 30 }, keys);
  assert.ok(b.ok && !b.reused && a.ok && b.op.key !== a.op.key);   // independent line, own key
  assert.throws(() => beginOperation(st, scope, { ...body(2), purchase_item_id: 30 }, keys));
  assert.equal(listPending(st, scope.userId).length, 2);
});

test("only the byte-identical request reuses a key", () => {
  const st = memoryStore();
  const a = beginOperation(st, scope, body(2), keys);
  const again = beginOperation(st, { ...scope, receiptNo: "m2627rmo0013" }, { ...body(2), receipt_no: "m2627rmo0013" }, keys);
  assert.ok(a.ok && again.ok === false);                        // payload text differs -> not the same request
});

test("resolving only removes the same operation", () => {
  const st = memoryStore();
  const a = beginOperation(st, scope, body(2), keys);
  assert.ok(a.ok);
  resolveOperation(st, { ...a.op, key: "some-other-key" });
  assert.ok(readPending(st, scope));
  resolveOperation(st, a.op);
  assert.equal(readPending(st, scope), null);
});

test("fingerprints ignore key order", () => {
  assert.equal(fingerprint({ b: 1, a: [{ y: 2, x: 1 }] }), fingerprint({ a: [{ x: 1, y: 2 }], b: 1 }));
  assert.notEqual(fingerprint(body(2)), fingerprint(body(3)));
});

// ================================================================== M4: refusals of a RETRY
const forbidden = () => new HttpError(403, { code: "permission_denied", message: "You do not have permission", details: {} } as ErrorBody);
const checkedRefusal = (status: number, code: string) =>
  appError(status, code, "refused after the key check", { idempotency_checked: true });

/** Runs once with a lost response (committed on the server), then retries with ``retryError``. */
async function lostThenRetry(retryError: unknown) {
  const s = sessionLike();
  let sends = 0;
  const first = await runWith(s.store, async () => { sends++; throw networkError(); });
  assert.equal(first.kind, "uncertain");
  const retry = await runWith(s.reload(), async () => { sends++; throw retryError; });
  return { s, first, retry, sends };
}

test("a 403 on a retry keeps the operation: the earlier attempt may have been committed", async () => {
  const { s, first, retry } = await lostThenRetry(forbidden());
  assert.equal(retry.kind, "uncertain");
  assert.ok(retry.kind === "uncertain" && retry.forbidden);
  const kept = readPending(s.store, scope);
  assert.ok(kept && first.kind === "uncertain" && kept.key === first.op.key && !kept.conflict);
  assert.deepEqual(kept.payload, body(2));                           // original request preserved
  assert.equal(acknowledgeConflict(s.store, scope, kept.key), false); // cannot be discarded
  assert.equal((await runWith(s.store, async () => ({}), async () => true, 5)).kind, "blocked"); // no new op
});

test("a 403 on the very first attempt clears it (nothing was ever sent before)", async () => {
  const s = sessionLike();
  const out = await runWith(s.store, async () => { throw forbidden(); });
  assert.equal(out.kind, "rejected");
  assert.equal(readPending(s.store, scope), null);
});

test("a retry's refusal clears it only when the server says it checked the key", async () => {
  const checked = await lostThenRetry(checkedRefusal(409, "conflict"));
  assert.equal(checked.retry.kind, "rejected");
  assert.equal(readPending(checked.s.store, scope), null);
  for (const unchecked of [appError(409, "conflict"), appError(404, "not_found"), appError(422, "validation_error")]) {
    const r = await lostThenRetry(unchecked);
    assert.equal(r.retry.kind, "uncertain");
    assert.ok(readPending(r.s.store, scope));
  }
  assert.equal(idempotencyChecked(checkedRefusal(422, "validation_error")), true);
  assert.equal(idempotencyChecked(appError(422, "validation_error")), false);
});

test("attempts are stored before each send; entries without the count are treated as already sent", async () => {
  const s = sessionLike();
  await runWith(s.store, async () => { throw networkError(); });
  assert.equal(readPending(s.store, scope)?.attempts, 1);
  await runWith(s.store, async () => { throw networkError(); });
  assert.equal(readPending(s.store, scope)?.attempts, 2);
  // An entry written before the field existed: a 403 must not clear it.
  const k = storageKey(scope);
  const legacy = JSON.parse(s.store.getItem(k)!);
  delete legacy.attempts;
  s.store.setItem(k, JSON.stringify(legacy));
  const out = await runWith(s.store, async () => { throw forbidden(); });
  assert.equal(out.kind, "uncertain");
  assert.ok(readPending(s.store, scope));
});

test("nothing is sent if the attempt cannot be recorded", async () => {
  const s = sessionLike();
  await runWith(s.store, async () => { throw networkError(); });       // stored, attempts = 1
  const readOnly: KeyValueStore = {
    getItem: (k) => s.store.getItem(k), removeItem: (k) => s.store.removeItem(k),
    setItem: () => { throw new Error("QuotaExceededError"); },
    key: (i) => s.store.key(i), get length() { return s.store.length; },
  };
  let sent = 0;
  const out = await runWith(readOnly, async () => { sent++; return {}; });
  assert.equal(out.kind, "unpersisted");
  assert.equal(sent, 0);
});

// ------------------------------------------------------------------ M4: status check (recovery)
const recordedFor = (lineId: number, receipt = "M2627RMO0013"): StatusAnswer =>
  ({ recorded: true, receiptNo: receipt, purchaseItemId: lineId, result: { created: [{ tag_number: "AGAR-PC-000099" }] } });
const notRecorded404 = () => appError(404, "not_found", "nothing recorded", { recorded: false });

test("status check: recorded for this line settles the operation with its result", async () => {
  const { s } = await lostThenRetry(forbidden());
  const op = readPending(s.store, scope)!;
  const out = await resolveByStatus({ store: s.store, op, fetchStatus: async () => recordedFor(29), refresh: async () => true });
  assert.equal(out.kind, "done");
  assert.deepEqual(out.kind === "done" && out.result, { created: [{ tag_number: "AGAR-PC-000099" }] });
  assert.equal(readPending(s.store, scope), null);
});

test("status check: nothing recorded marks it; acknowledgement then allows a fresh key", async () => {
  for (const answer of [async () => { throw notRecorded404(); }, async () => recordedFor(30)]) {   // none, or another line
    const { s } = await lostThenRetry(forbidden());
    const op = readPending(s.store, scope)!;
    const out = await resolveByStatus({ store: s.store, op, fetchStatus: answer, refresh: async () => true });
    assert.equal(out.kind, "not_recorded");
    assert.ok(out.kind === "not_recorded" && out.ackable);
    const marked = readPending(s.reload(), scope)!;                    // the mark survives a reload
    assert.equal(marked.conflict?.source, "status_check");
    assert.equal((await runWith(s.store, async () => ({}))).kind, "blocked");
    assert.equal(acknowledgeConflict(s.store, scope, marked.key), true);
    const fresh = await runWith(s.store, async () => ({ created: [] }));
    assert.ok(fresh.kind === "done" && fresh.op.key !== marked.key);
  }
});

test("status check that cannot be answered keeps the operation blocked", async () => {
  for (const failing of [async () => { throw forbidden(); }, async () => { throw networkError(); },
                         async () => { throw new HttpError(404, { detail: "Not Found" }); }]) {
    const { s } = await lostThenRetry(forbidden());
    const op = readPending(s.store, scope)!;
    const out = await resolveByStatus({ store: s.store, op, fetchStatus: failing, refresh: async () => true });
    assert.equal(out.kind, "unknown");
    const kept = readPending(s.store, scope);
    assert.ok(kept && !kept.conflict);
  }
});

// ================================================================== M5: incompatible stored entries
function stored(s: ReturnType<typeof sessionLike>, k: string, raw: string) {
  s.store.setItem(k, raw);
  return raw;
}
const validEntry = (overrides: Record<string, unknown> = {}) => {
  const payload = body(2);
  return { version: 1, userId: scope.userId, receiptNo: scope.receiptNo, purchaseItemId: scope.purchaseItemId,
    key: "key-old-0000001", fingerprint: fingerprint(payload), payload, createdAt: "2026-11-25T10:00:00.000Z",
    attempts: 1, ...overrides };
};

async function assertBlockedAndPreserved(s: ReturnType<typeof sessionLike>, k: string, raw: string, reason: string) {
  const op = readPending(s.store, scope);
  assert.equal(op?.incompatible?.reason, reason);
  assert.equal(s.store.getItem(k), raw);                               // original data untouched
  let sent = 0;
  for (const qty of [2, 3]) {                                          // same or different request
    const out = await runWith(s.store, async () => { sent++; return {}; }, async () => true, qty);
    assert.equal(out.kind, "blocked");
  }
  assert.equal(sent, 0);                                               // the old payload is never sent
  assert.equal(s.store.getItem(k), raw);
  assert.ok(listPending(s.store, scope.userId).some((o) => o.incompatible?.storageKey === k));
}

test("an entry from another format version is kept, blocks the line and is never sent", async () => {
  const s = sessionLike();
  const k1 = storageKey(scope);
  const raw1 = stored(s, k1, JSON.stringify(validEntry({ version: 2 })));
  await assertBlockedAndPreserved(s, k1, raw1, "unsupported_version");

  const s2 = sessionLike();
  const k2 = `silvix.pendingTag.v2:${scope.userId}:${scope.receiptNo}:${scope.purchaseItemId}`;
  const raw2 = stored(s2, k2, JSON.stringify({ any: "future shape", key: "key-future-0001" }));
  await assertBlockedAndPreserved(s2, k2, raw2, "unsupported_version");
});

test("an entry whose fingerprint no longer matches is kept and blocks the line", async () => {
  const s = sessionLike();
  const k = storageKey(scope);
  const raw = stored(s, k, JSON.stringify(validEntry({ payload: { ...body(2), quantity: 9 } })));
  await assertBlockedAndPreserved(s, k, raw, "fingerprint_mismatch");
});

test("corrupted entries are kept and block; without a key they cannot be resolved here", async () => {
  for (const raw of ["{not json", "null", JSON.stringify({ version: 1, userId: "x" }), JSON.stringify(validEntry({ userId: 99 }))]) {
    const s = sessionLike();
    const k = storageKey(scope);
    stored(s, k, raw);
    await assertBlockedAndPreserved(s, k, raw, "corrupt");
  }
  const s = sessionLike();
  stored(s, storageKey(scope), "{not json");
  const op = readPending(s.store, scope)!;
  const out = await resolveByStatus({ store: s.store, op, fetchStatus: async () => recordedFor(29), refresh: async () => true });
  assert.equal(out.kind, "unknown");                                   // no key to check
  assert.equal(s.store.getItem(storageKey(scope)), "{not json");
});

test("an entry that cannot be attributed to a line blocks all tagging in the tab", async () => {
  const s = sessionLike();
  const raw = stored(s, "silvix.pendingTag.garbage", "whatever");
  for (const sc of [scope, { ...scope, purchaseItemId: 30 }, { ...scope, userId: 8 }]) {
    assert.equal(readPending(s.store, sc)?.incompatible?.reason, "unidentified");
  }
  assert.equal((await runWith(s.store, async () => ({}))).kind, "blocked");
  assert.equal(s.store.getItem("silvix.pendingTag.garbage"), raw);
  assert.equal(listPending(s.store, 8).length, 1);
});

test("another user's unreadable entry does not block this user", () => {
  const s = sessionLike();
  stored(s, storageKey({ ...scope, userId: 8 }), "{not json");
  assert.equal(readPending(s.store, scope), null);
  assert.equal(listPending(s.store, scope.userId).length, 0);
});

test("an unreadable entry with a key: recorded -> removed; not recorded -> cleared only by acknowledgement", async () => {
  const s = sessionLike();
  const k = storageKey(scope);
  stored(s, k, JSON.stringify(validEntry({ version: 2 })));
  const op = readPending(s.store, scope)!;
  const done = await resolveByStatus({ store: s.store, op, fetchStatus: async () => recordedFor(29), refresh: async () => true });
  assert.equal(done.kind, "done");
  assert.equal(s.store.getItem(k), null);

  const s2 = sessionLike();
  const raw = stored(s2, k, JSON.stringify(validEntry({ version: 2 })));
  const op2 = readPending(s2.store, scope)!;
  const out = await resolveByStatus({ store: s2.store, op: op2, fetchStatus: async () => { throw notRecorded404(); }, refresh: async () => true });
  assert.ok(out.kind === "not_recorded" && out.incompatibleAck);
  assert.equal(s2.store.getItem(k), raw);                              // still kept until acknowledged
  const ack = out.kind === "not_recorded" ? out.incompatibleAck! : null!;
  s2.store.setItem(k, raw + " ");                                      // changed since it was checked
  assert.equal(acknowledgeIncompatible(s2.store, ack), false);
  s2.store.setItem(k, raw);
  assert.equal(acknowledgeIncompatible(s2.store, ack), true);
  assert.equal(readPending(s2.store, scope), null);
});

// ================================================================== DEF-06: the backend's ACTUAL 401/403 bodies
// Captured from the running backend (POST /api/inventory/tag), 2026-11-30:
//   403 missing inventory:create -> {code:"permission_denied", message, details:{}} (application envelope)
//   401 no token                 -> {detail:"Not authenticated"}                  (FastAPI security)
//   401 invalid token            -> {detail:"Could not validate credentials"}     (FastAPI security)
const actual403 = () => new HttpError(403, {
  code: "permission_denied", message: "You do not have permission to perform this action.", details: {},
} as ErrorBody);
const actual401NoToken = () => new HttpError(401, { detail: "Not authenticated" });
const actual401BadToken = () => new HttpError(401, { detail: "Could not validate credentials" });

test("actual backend 403: a first attempt is a definitive refusal and is cleared", async () => {
  assert.equal(classifyFailure(actual403()), "definitive");
  const s = sessionLike();
  const out = await runWith(s.store, async () => { throw actual403(); });
  assert.equal(out.kind, "rejected");
  assert.equal(readPending(s.store, scope), null);
});

test("actual backend 403 on a retry after an ambiguous attempt keeps the original key and request", async () => {
  const { s, first, retry } = await lostThenRetry(actual403());
  assert.ok(retry.kind === "uncertain" && retry.forbidden);
  const kept = readPending(s.store, scope);
  assert.ok(kept && first.kind === "uncertain" && kept.key === first.op.key);
  assert.deepEqual(kept.payload, body(2));
  assert.equal(acknowledgeConflict(s.store, scope, kept.key), false);
});

test("actual backend 401 bodies are never definitive: the operation is kept for a retry after signing in", async () => {
  for (const make of [actual401NoToken, actual401BadToken]) {
    assert.equal(classifyFailure(make()), "uncertain");
    const s = sessionLike();
    const out = await runWith(s.store, async () => { throw make(); });
    assert.equal(out.kind, "uncertain");
    assert.ok(readPending(s.store, scope));
  }
});

test("a 403 that is not the application envelope (e.g. a proxy) stays uncertain (fail-safe)", async () => {
  const proxy403 = new HttpError(403, { detail: "You do not have permission to perform this action" });
  assert.equal(classifyFailure(proxy403), "uncertain");
  assert.equal(classifyFailure(new HttpError(403, "<html>Forbidden</html>")), "uncertain");
});

// ================================================================== GM-012: overweight refusal, lock timeout
// Backend body (POST /api/inventory/tag), raised under the purchase lock before anything
// is written: 409 {code:"tag_weight_exceeded", message:"Cannot tag 5.000 g. Only 4.500 g
// is available for tagging against this purchase.", details:{attempted_g, available_g,
// idempotency_checked:true}}. A lock wait that ran out: 503 {code:"database_busy", ...}.
const overweight = () => appError(409, "tag_weight_exceeded",
  "Cannot tag 5.000 g. Only 4.500 g is available for tagging against this purchase.",
  { attempted_g: "5.000", available_g: "4.500", idempotency_checked: true });
const busy = () => appError(503, "database_busy",
  "The system is busy with another save of the same records. Nothing was saved. Please try again in a moment.");

test("overweight refusal: definitive on a first attempt, so the operation is cleared", async () => {
  assert.equal(classifyFailure(overweight()), "definitive");
  const s = sessionLike();
  const out = await runWith(s.store, async () => { throw overweight(); });
  assert.equal(out.kind, "rejected");
  assert.equal(readPending(s.store, scope), null);
});

test("overweight refusal of a retry clears it too (the server checked the key under the lock)", async () => {
  const r = await lostThenRetry(overweight());
  assert.equal(r.retry.kind, "rejected");
  assert.equal(readPending(r.s.store, scope), null);
});

test("an overweight refusal without the key-check marker never settles an earlier attempt", async () => {
  const r = await lostThenRetry(appError(409, "tag_weight_exceeded", "Cannot tag 5.000 g."));
  assert.equal(r.retry.kind, "uncertain");
  assert.ok(readPending(r.s.store, scope));
});

test("a lock timeout (503 database_busy) keeps the operation for an identical retry", async () => {
  assert.equal(classifyFailure(busy()), "uncertain");
  const s = sessionLike();
  const out = await runWith(s.store, async () => { throw busy(); });
  assert.equal(out.kind, "uncertain");
  assert.ok(readPending(s.store, scope));
});
