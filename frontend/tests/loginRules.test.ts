import assert from "node:assert/strict";
import { test } from "node:test";
import { IDLE_MS, clock, codesHtml, digits, inFours, loginOver, unattended } from "../src/core/loginRules.ts";

test("a page nobody touched for 12 hours stops renewing its login", () => {
  assert.equal(unattended(0, IDLE_MS - 1), false);
  assert.equal(unattended(0, IDLE_MS), true);
});

test("a broken connection does not log anybody out", () => {
  assert.equal(loginOver(401), true);
  assert.equal(loginOver(403), true);
  assert.equal(loginOver(undefined), false);
  assert.equal(loginOver(503), false);
});

test("a code can be pasted with spaces, and the key is shown in fours", () => {
  assert.equal(digits(" 123 456 "), "123456");
  assert.equal(inFours("ABCDEFGHIJ"), "ABCD EFGH IJ");
  assert.equal(clock(65), "1:05");
  assert.equal(clock(900), "15:00");
});

test("the printed page has every code and cannot be changed by a user name", () => {
  const html = codesHtml("Shop", "<b>admin</b>", ["AAAA-BBBB-CCCC", "DDDD-EEEE-FFFF"], "28-12-2026");
  assert.ok(html.includes("AAAA-BBBB-CCCC") && html.includes("DDDD-EEEE-FFFF"));
  assert.ok(html.includes("&lt;b&gt;admin") && !html.includes("<b>admin"));
  assert.ok(html.includes("size:A4"));
});
