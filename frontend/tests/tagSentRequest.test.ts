/** E2: the print request a browser keeps before sending it, so a reload cannot turn a retry into a second request. */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  answerKnown, canDrop, canForgetRetry, DROP_AFTER_MS, earlierRequest, forgetSent, readSent, rememberSent, sameTags, type SentRequest,
} from "../src/features/tagPrint/sentRequest.ts";

const NOW = Date.parse("2026-12-20T10:00:00Z");
const ago = (ms: number) => new Date(NOW - ms).toISOString();
const HOUR = 3_600_000;
function store(initial: Record<string, string> = {}) {
  const data = { ...initial };
  return { data, getItem: (k: string) => data[k] ?? null, setItem: (k: string, v: string) => { data[k] = v; } };
}
const sent = (over: Partial<SentRequest> = {}): SentRequest => ({
  key: "tp-1", kind: "labels", ids: [1, 2], config_version: 9, reason: null, sent_at: ago(1000), ...over });

test("a kept request survives a reload unchanged, per user", () => {
  const s = store();
  assert.equal(rememberSent(s, 7, sent({ reason: "New stock" })), true);
  const reloaded = store({ ...s.data });
  assert.deepEqual(readSent(reloaded, 7), [sent({ reason: "New stock" })]);
  assert.deepEqual(readSent(reloaded, 8), []);
  rememberSent(reloaded, 7, sent({ reason: "Other" }));                              // same key: replaced, not added
  assert.deepEqual(readSent(reloaded, 7).map((r) => r.reason), ["Other"]);
  forgetSent(reloaded, 7, "tp-1");
  assert.deepEqual(readSent(reloaded, 7), []);
});

test("an unanswered request never expires, and one kept by an older page is asked about again", () => {
  const s = store();
  rememberSent(s, 1, sent({ key: "a", sent_at: ago(30 * 24 * HOUR) }));
  s.data["silvix.tagPrint.sent.1"] = JSON.stringify([...JSON.parse(s.data["silvix.tagPrint.sent.1"]),
    { ...sent({ key: "older page" }), state: "recorded", request_id: 5 }]);
  assert.deepEqual(readSent(s, 1).map((r) => r.key), ["a", "older page"]);
});

test("storage that fails or holds rubbish: nothing is sent unkept, and nothing breaks", () => {
  const full = { getItem: () => null, setItem: () => { throw new Error("QuotaExceededError"); } };
  assert.equal(rememberSent(full, 1, sent()), false);
  assert.equal(rememberSent({ getItem: () => null, setItem: () => {} }, 1, sent()), false);      // silently dropped
  for (const rubbish of ["{", "null", "{}", '[null,1,{"key":"x"}]']) {
    assert.deepEqual(readSent(store({ "silvix.tagPrint.sent.1": rubbish }), 1), []);
  }
});

test("which unanswered request must be settled first", () => {
  const one = sent({ key: "one", ids: [2, 3] }), newer = sent({ key: "newer", ids: [3, 4], sent_at: ago(10) });
  assert.equal(earlierRequest([one, newer], "labels", [1, 2])?.key, "one");                      // shares tag 2
  assert.equal(earlierRequest([one, newer], "labels", [3])?.key, "newer");
  assert.equal(earlierRequest([one], "labels", [9]), null);
  const test1 = sent({ key: "t", kind: "test", ids: [] });
  assert.equal(earlierRequest([test1], "test", [])?.key, "t");
  assert.equal(earlierRequest([test1], "labels", [1, 2]), null);
});

test("only a definite refusal releases the key", () => {
  for (const [status, code] of [[undefined, null], [500, null], [502, null], [504, "internal_error"], [500, "internal_error"],
    [413, null]] as const) {
    assert.equal(answerKnown(status, code), false, `${status} ${code}`);
  }
  for (const [status, code] of [[409, "config_version_stale"], [422, "validation_error"], [403, "permission_denied"],
    [409, "tag_print_busy"], [503, "database_busy"]] as const) {
    assert.equal(answerKnown(status, code), true, code);
  }
});

test("a refused retry keeps its key while the first attempt could still be recorded", () => {
  const no = { recorded: false } as const;
  const old = sent({ sent_at: ago(DROP_AFTER_MS) });
  assert.equal(canForgetRetry(sent({ sent_at: ago(DROP_AFTER_MS - 1) }), no, NOW), false);       // "busy" because of the first attempt
  assert.equal(canForgetRetry(old, no, NOW), true);
  assert.equal(canForgetRetry(old, null, NOW), false);                                           // the server could not be asked
  assert.equal(canForgetRetry(old, { recorded: true, request_id: 5, requested_at: ago(1), label_count: 2, config_version: 3, state: "not_opened" }, NOW), false);
});

test("an unanswered request can be dropped only when it can no longer be on its way", () => {
  assert.equal(canDrop(sent({ sent_at: ago(DROP_AFTER_MS - 1) }), NOW), false);
  assert.equal(canDrop(sent({ sent_at: ago(DROP_AFTER_MS) }), NOW), true);
  assert.equal(sameTags(sent(), [2, 1]), true);
  assert.equal(sameTags(sent(), [1]), false);
});
