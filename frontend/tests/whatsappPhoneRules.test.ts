/** WhatsApp numbers: the frontend mirror of backend/app/modules/whatsapp/phone.py (same cases as test_whatsapp_phone.py). */
import assert from "node:assert/strict";
import { test } from "node:test";
import { displayNumber, parseWhatsAppNumber, suggestFromMobile } from "../src/features/whatsapp/phoneRules.ts";

const VALID: [string, string][] = [
  ["9848012345", "+919848012345"],
  ["98480 12345", "+919848012345"],
  ["098480-12345", "+919848012345"],
  ["+91 98480 12345", "+919848012345"],
  ["919848012345", "+919848012345"],
  ["0091 98480 12345", "+919848012345"],
  ["6000000000", "+916000000000"],
  ["+971 50 123 4567", "+971501234567"],
  ["+1 (415) 555-0100", "+14155550100"],
];
const INVALID = ["", "   ", "12345", "5848012345", "040 2345 6789", "+91 5848012345", "+91 98480", "+12345",
  "+1234567890123456", "98480x12345", "+91-98480-123456", "abc"];

test("valid numbers become E.164", () => {
  for (const [raw, expected] of VALID) assert.equal(parseWhatsAppNumber(raw), expected, raw);
});

test("invalid numbers are refused", () => {
  for (const raw of INVALID) assert.equal(parseWhatsAppNumber(raw), null, raw);
});

test("the registered mobile is suggested only when it is an Indian mobile", () => {
  assert.equal(suggestFromMobile("98480 12345"), "+919848012345");
  assert.equal(suggestFromMobile("+91 98480 12345"), "+919848012345");
  assert.equal(suggestFromMobile("+971501234567"), null);
  assert.equal(suggestFromMobile("040 2345 6789"), null);
  assert.equal(suggestFromMobile(""), null);
});

test("display", () => {
  assert.equal(displayNumber("+919848012345"), "+91 98480 12345");
  assert.equal(displayNumber("+971501234567"), "+971501234567");
});
