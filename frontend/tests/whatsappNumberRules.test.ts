/** The WhatsApp number chosen while creating a customer (mirror of backend numbers.py / phone.py checks). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { captureResult, creationBody, DEFAULT_CAPTURE, endLabel, MOBILE_NOT_USABLE, sourceLabel } from "../src/features/whatsapp/numberRules.ts";
import { INVALID_NUMBER } from "../src/features/whatsapp/phoneRules.ts";

test("same as mobile uses a valid Indian mobile, and says so when it cannot", () => {
  assert.deepEqual(captureResult(DEFAULT_CAPTURE, "98480 12345"), { kind: "set", number: "+919848012345" });
  assert.deepEqual(captureResult(DEFAULT_CAPTURE, "+971501234567"), { kind: "error", message: MOBILE_NOT_USABLE });
  assert.deepEqual(captureResult(DEFAULT_CAPTURE, "040 2345 6789"), { kind: "error", message: MOBILE_NOT_USABLE });
  assert.deepEqual(captureResult(DEFAULT_CAPTURE, ""), { kind: "skip" });       // the mobile field reports it
});

test("another number is checked; no WhatsApp and not given need nothing", () => {
  assert.deepEqual(captureResult({ mode: "other", other: "+971 50 123 4567" }, "9848012345"), { kind: "set", number: "+971501234567" });
  assert.deepEqual(captureResult({ mode: "other", other: "12345" }, "9848012345"), { kind: "error", message: INVALID_NUMBER });
  assert.deepEqual(captureResult({ mode: "other", other: " " }, "9848012345"), { kind: "error", message: "Enter the WhatsApp number." });
  assert.deepEqual(captureResult({ mode: "none", other: "" }, "+971501234567"), { kind: "no_whatsapp" });
  assert.deepEqual(captureResult({ mode: "later", other: "" }, "+971501234567"), { kind: "skip" });
});

test("the request after creation", () => {
  assert.deepEqual(creationBody({ kind: "set", number: "+919848012345" }),
    { action: "set", number: "+919848012345", source: "customer_created", expected_current_id: null });
  assert.deepEqual(creationBody({ kind: "no_whatsapp" }), { action: "no_whatsapp", source: "customer_created", expected_current_id: null });
  assert.equal(creationBody({ kind: "skip" }), null);
  assert.equal(creationBody({ kind: "error", message: "x" }), null);
});

test("labels", () => {
  assert.equal(sourceLabel("customer_created"), "given when the customer was created");
  assert.equal(sourceLabel("send_dialog"), "saved while sending a bill");
  assert.equal(endLabel("corrected"), "replaced by a new number");
});
