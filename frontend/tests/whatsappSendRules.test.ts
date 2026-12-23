/** The bill's Send to WhatsApp dialog: defaults, the request body and the wording (backend: service.py). */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  type AttemptLike, type ViewLike, kindOf, resultText, saveOffer, sendBody, stepOf, tagText,
} from "../src/features/whatsapp/sendRules.ts";

const attempt = (id: number, status: string, extra: Partial<AttemptLike> = {}): AttemptLike => ({
  id, status, recipient: "+91 98480 12345", accepted_at: null, sent_at: null, delivered_at: null, read_at: null,
  failed_at: null, requested_at: "2026-12-23T10:00:00Z", error_title: "", failure_stage: "", ...extra,
});
const view = (extra: Partial<ViewLike> = {}): ViewLike => ({
  suggestion: null, no_whatsapp: false, can_save_number: true, accepted: false, attempts: [], ...extra,
});
const stored = { number: "+919848012345", display: "+91 98480 12345", source: "stored_whatsapp" };
const mobile = { number: "+919848012345", display: "+91 98480 12345", source: "registered_mobile" };

test("saving the number: nothing to save, a pre-ticked mobile, or a choice that never overwrites silently", () => {
  assert.equal(saveOffer(view({ suggestion: stored }), "+919848012345").mode, "none");          // the saved number
  assert.deepEqual(saveOffer(view({ suggestion: mobile }), "+919848012345"),
    { mode: "tick", preset: "save", replaces: null, required: false, blocked: false });
  assert.deepEqual(saveOffer(view(), "+971501234567"),                                         // nothing on record
    { mode: "choose", preset: "save", replaces: null, required: false, blocked: false });
  assert.deepEqual(saveOffer(view({ suggestion: stored }), "+919000000001"),                  // a different number
    { mode: "choose", preset: "once", replaces: "+91 98480 12345", required: false, blocked: false });
  assert.equal(saveOffer(view({ suggestion: mobile, can_save_number: false }), "+919000000001").mode, "none");
  assert.deepEqual(saveOffer(view({ no_whatsapp: true }), "+919000000001"),
    { mode: "none", preset: "save", replaces: null, required: true, blocked: false });
  assert.equal(saveOffer(view({ no_whatsapp: true, can_save_number: false }), "+919000000001").blocked, true);
});

test("send, retry after a failure or Not confirmed, resend after WhatsApp accepted it", () => {
  assert.deepEqual(kindOf(view()), { kind: "send", retryOf: null });
  assert.deepEqual(kindOf(view({ attempts: [attempt(4, "failed")] })), { kind: "retry", retryOf: 4 });
  assert.deepEqual(kindOf(view({ attempts: [attempt(4, "failed"), attempt(5, "uncertain")] })), { kind: "retry", retryOf: 5 });
  assert.deepEqual(kindOf(view({ accepted: true, attempts: [attempt(6, "delivered")] })), { kind: "resend", retryOf: null });
});

test("the request body", () => {
  assert.deepEqual(sendBody(view({ suggestion: mobile }), "98480 12345", "save", false), { body: {
    recipient: "+919848012345", kind: "send", retry_of_id: null, save_number: true, acknowledge_uncertain: false } });
  const same = sendBody(view({ suggestion: stored }), "+91 98480 12345", "save", false);
  assert.ok("body" in same && same.body.save_number === false);                                // already saved
  const once = sendBody(view({ suggestion: stored }), "9000000001", "once", false);
  assert.ok("body" in once && once.body.save_number === false && once.body.recipient === "+919000000001");
  const forced = sendBody(view({ no_whatsapp: true }), "9000000001", "once", false);
  assert.ok("body" in forced && forced.body.save_number === true);                             // No WhatsApp: saved
  assert.deepEqual(sendBody(view(), "12345", "save", false), { problem: "Enter a valid WhatsApp number." });
  const uncertain = view({ attempts: [attempt(9, "uncertain")] });
  assert.ok("problem" in sendBody(uncertain, "9848012345", "save", false));
  const ack = sendBody(uncertain, "9848012345", "save", true);
  assert.ok("body" in ack && ack.body.kind === "retry" && ack.body.retry_of_id === 9 && ack.body.acknowledge_uncertain);
  assert.ok("problem" in sendBody(view({ no_whatsapp: true, can_save_number: false }), "9000000001", "save", false));
});

test("progress steps and wording", () => {
  assert.deepEqual(["pending", "rendering", "uploading", "ready_to_send", "sending", "accepted"].map(stepOf), [0, 0, 1, 2, 2, 3]);
  const ok = attempt(1, "accepted", { accepted_at: "2026-12-23T10:11:00Z" });
  assert.match(resultText(ok, false), /^Accepted by WhatsApp at .+\. Delivery to the phone is not tracked yet\.$/);
  assert.doesNotMatch(resultText(ok, true), /not tracked/);
  assert.match(resultText(attempt(2, "uncertain"), false), /may or may not have been sent/);
  assert.equal(resultText(attempt(3, "failed", { error_title: "This number cannot receive WhatsApp messages." }), false),
    "This number cannot receive WhatsApp messages.");
  assert.match(tagText(ok), /^WhatsApp: Accepted \d\d-12-2026 \d\d:\d\d (AM|PM)$/);
  assert.equal(tagText(attempt(4, "pending")), "WhatsApp: Queued");
});
