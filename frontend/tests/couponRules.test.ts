/** Coupon rules (ERP-DEV-093): the frontend mirror of the backend checks, the sheets and the printer answer. */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildCode, type CodeFormat, checkFormat, checkPrintQuantity, checkQuantity, checkTerms, combinations, defaultPrint, exampleCode, outcomeBody,
  sheets, sheetsFor, termsBody, type TermsForm,
} from "../src/features/coupons/couponRules.ts";

const T = "2026-12-21";
const FORMAT: CodeFormat = { prefix: "SLV", random_length: 8, charset: "mixed", separator: "-", group_size: 4 };
const form = (f: Partial<TermsForm> = {}): TermsForm =>
  ({ amount: 500, min_bill: null, valid_from: T, valid_until: "2027-01-31", description: " Offer ", ...f });

test("the terms of a lot", () => {
  assert.deepEqual(checkTerms(form(), T), {});
  assert.deepEqual(checkTerms(form({ valid_until: T }), T), {});                      // valid to the end of today
  for (const amount of [null, "", 0, -5, 0.004]) assert.ok(checkTerms(form({ amount }), T).amount, String(amount));
  for (const min_bill of [0, -1]) assert.ok(checkTerms(form({ min_bill }), T).min_bill);
  assert.ok(checkTerms(form({ valid_until: "" }), T).valid_until);                    // the expiry is always chosen
  assert.ok(checkTerms(form({ valid_from: "2027-02-01" }), T).valid_until);
  assert.ok(checkTerms(form({ valid_from: "2026-12-20" }), T).valid_from);
  assert.deepEqual(checkTerms(form({ valid_from: "2026-12-20" }), T, "2026-12-20"), {}); // a lot may keep its past start
  assert.ok(checkTerms(form({ valid_from: "2026-12-01", valid_until: "2026-12-20" }), T, "2026-12-01").valid_until);
});

test("quantities are whole and limited", () => {
  for (const ok of [1, 1000]) assert.equal(checkQuantity(ok), null);
  for (const bad of [null, 0, 1.5, 1001, -1]) assert.ok(checkQuantity(bad));
  assert.equal(defaultPrint(60), 60);
  assert.equal(defaultPrint(1000), 200);
  assert.equal(checkPrintQuantity(60, 60), null);
  for (const bad of [null, 0, 61, 2.5]) assert.ok(checkPrintQuantity(bad, 60));
  assert.ok(checkPrintQuantity(201, 1000));
});

test("the body sent has no weight or type, and an empty minimum bill is null", () => {
  assert.deepEqual(termsBody(form()), { amount: "500", min_bill: null, valid_from: T, valid_until: "2027-01-31", description: "Offer" });
  assert.equal(termsBody(form({ min_bill: 2000 })).min_bill, "2000");
});

test("codes look like SLV-7K4M-Q9XT", () => {
  assert.equal(exampleCode(FORMAT), "SLV-7K4M-Q9XT");
  assert.equal(combinations(FORMAT), 852_891_037_441);
  assert.equal(buildCode({ ...FORMAT, prefix: "", separator: "" }, "7K4MQ9XT"), "7K4MQ9XT");
  assert.equal(buildCode({ ...FORMAT, group_size: 3 }, "7K4MQ9XT"), "SLV-7K4-MQ9-XT");
  assert.equal(exampleCode({ ...FORMAT, charset: "digits", random_length: 10 }), "SLV-7294-0538-16");
  assert.equal(exampleCode({ ...FORMAT, random_length: 16 }).length, 3 + 16 + 4);
});

test("a code format that is too easy to guess is refused", () => {
  assert.deepEqual(checkFormat(FORMAT, 0), {});
  assert.deepEqual(checkFormat(FORMAT, 852_891), {});
  assert.ok(checkFormat(FORMAT, 852_892).random_length);
  assert.ok(checkFormat({ ...FORMAT, charset: "digits", random_length: 9 }, 0).random_length);
  assert.ok(checkFormat({ ...FORMAT, random_length: 17 }, 0).random_length);
  assert.ok(checkFormat({ ...FORMAT, prefix: "SL-V" }, 0).prefix);
});

test("40 coupons use 5 sheets of 8", () => {
  const items = Array.from({ length: 40 }, (_, i) => i + 1);
  assert.equal(sheetsFor(40), 5);
  assert.deepEqual(sheets(items).map((s) => s.length), [8, 8, 8, 8, 8]);
  assert.deepEqual(sheets(items.slice(0, 9)).map((s) => s.length), [8, 1]);
  assert.deepEqual(sheets(items).flat(), items);
});

test("nothing is answered for the user about the printer", () => {
  assert.equal(typeof outcomeBody(null, [], "", 40), "string");
  assert.deepEqual(outcomeBody("all", [3], "ignored", 40), { result: "all", not_printed: [], note: "" });
  assert.deepEqual(outcomeBody("some", [40, 3, 2], " Paper jam ", 40), { result: "some", not_printed: [2, 3, 40], note: "Paper jam" });
  assert.equal(typeof outcomeBody("some", [], "Paper jam", 40), "string");
  assert.equal(typeof outcomeBody("some", [1, 2], "Paper jam", 2), "string");         // all failed is "none"
  assert.equal(typeof outcomeBody("some", [1], "jam", 40), "string");
  assert.equal(typeof outcomeBody("none", [], "", 40), "string");
  assert.deepEqual(outcomeBody("none", [], "No paper", 40), { result: "none", not_printed: [], note: "No paper" });
});
