/**
 * Customer mobile numbers (Phase 3, item 7): src/features/customers/mobile.ts, the mirror of
 * backend app/modules/customers/mobile.py (same cases as test_customer_mobile.py).
 * Run with: npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { isCheckableMobile, mobileTakenMessage, normaliseMobile } from "../src/features/customers/mobile.ts";

test("the owner's examples are one number", () => {
  for (const raw of ["+91 98480 12345", "098480 12345", "98480-12345", "9848012345",
    "0091 98480 12345", "91-9848012345", " (98480) 12345 "]) {
    assert.equal(normaliseMobile(raw), "9848012345", raw);
  }
});

test("edges match the backend", () => {
  assert.equal(normaliseMobile(""), null);
  assert.equal(normaliseMobile(null), null);
  assert.equal(normaliseMobile("abc"), null);
  assert.equal(normaliseMobile("040 2345 6789"), "4023456789");
  assert.equal(normaliseMobile("12345"), "12345");
  assert.equal(normaliseMobile("919848012345678"), "919848012345678");
});

test("the form checks only a full 10-digit number", () => {
  assert.equal(isCheckableMobile("98480"), false);
  assert.equal(isCheckableMobile("98480 1234"), false);
  assert.equal(isCheckableMobile("+91 98480 12345"), true);
  assert.equal(isCheckableMobile(""), false);
});

test("the taken message names the customer only when the server did", () => {
  const base = { normalized: "9848012345", available: false };
  assert.equal(mobileTakenMessage({ ...base, customer: { id: 4, code: "MCUST000004", name: "Ravi", is_active: true } }),
    "This mobile number is already used by customer Ravi (MCUST000004).");
  assert.equal(mobileTakenMessage({ ...base, customer: { id: 4, code: "MCUST000004", name: "Ravi", is_active: false } }),
    "This mobile number is already used by customer Ravi (MCUST000004), inactive.");
  assert.equal(mobileTakenMessage({ ...base, customer: null }), "This mobile number is already used by another customer.");
});
