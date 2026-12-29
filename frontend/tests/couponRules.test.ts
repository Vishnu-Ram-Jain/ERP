/** Coupon rules (ERP-DEV-094): the frontend mirror of the backend checks, the sheets and the printer answer. */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildCode, type CodeFormat, checkFormat, checkPrintQuantity, checkQuantity, checkTerms, combinations, couponLabel, type CouponOffer, couponProblem,
  couponShares, defaultPrint, exampleCode, outcomeBody,
  sheets, sheetsFor, termsBody, type TermsForm, when,
} from "../src/features/coupons/couponRules.ts";
import { totals } from "../src/features/sales/saleRules.ts";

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
  assert.equal(exampleCode(FORMAT, "B"), "BSLV-7K4M-Q9XT");                 // another instance than Main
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

const OFFER: CouponOffer = { code: "SLV-7K4M-Q9XT", amount: "500.00", min_bill: null, valid_from: T, valid_until: "2027-01-31", description: "" };
const RATES = { cgst: "1.5", sgst: "1.5", igst: "0" };

test("5,000 less a coupon of 500 is 4,500 taxable, 135 GST and 4,635 to pay", () => {
  const values = [300_000, 200_000];
  const off = couponShares(OFFER, "none", values);
  assert.deepEqual(off, [30_000, 20_000]);
  const t = totals(values, off!, { mode: "line", rates: RATES });
  assert.ok(t.ok);
  assert.deepEqual([t.totals.subtotal, t.totals.lineDiscount, t.totals.taxable, t.totals.cgst, t.totals.sgst, t.totals.netPayable],
    [500_000, 50_000, 450_000, 6_750, 6_750, 463_500]);
});

test("the coupon is named the same on the new bill, the saved bill and the invoice", () => {
  assert.equal(couponLabel(OFFER.code), "Less: Coupon SLV-7K4M-Q9XT");
});

test("a coupon counts only below the Subtotal and without another discount", () => {
  assert.equal(couponShares(null, "none", [500_000]), null);
  for (const mode of ["line", "percent", "final"] as const) assert.equal(couponShares(OFFER, mode, [500_000]), null);
  assert.equal(couponShares(OFFER, "none", []), null);
  assert.equal(couponShares(OFFER, "none", [50_000]), null);
  assert.deepEqual(couponShares(OFFER, "none", [50_001]), [50_000]);
});

test("why an applied coupon stops fitting the bill", () => {
  const bill = { billDate: T, partyType: "customer", b2b: false, discountMode: "none" as const, subtotal: 500_000, oldSilverExcess: 0 };
  const why = (b: object, o: Partial<CouponOffer> = {}) => couponProblem({ ...OFFER, ...o }, { ...bill, ...b });
  assert.equal(why({}), null);
  assert.match(why({ partyType: "dealer" })!, /not for dealers/);
  assert.match(why({ b2b: true })!, /B2B/);
  assert.match(why({ orderBill: true })!, /Product Order bill/);
  assert.equal(why({ orderBill: false }), null);
  assert.match(why({ discountMode: "final" })!, /another discount/);
  assert.match(why({ billDate: "2026-12-20" })!, /21-12-2026 to 31-01-2027/);
  assert.equal(why({ billDate: "2027-01-31" }), null);
  assert.match(why({ billDate: "2027-02-01" })!, /outside the coupon's dates/);
  assert.match(why({ subtotal: 50_000 })!, /₹500\.00 must be less than the Subtotal, ₹500\.00/);
  assert.equal(why({ subtotal: 50_001 }), null);
  assert.match(why({ subtotal: 180_000 }, { min_bill: "2000.00" })!, /at least ₹2,000\.00; this bill has ₹1,800\.00/);
  assert.equal(why({ subtotal: 200_000 }, { min_bill: "2000.00" }), null);
  assert.match(why({ oldSilverExcess: 1 })!, /₹0\.01 more than the bill after the coupon/);
});

test("a moment is shown in local time, and nothing for none", () => {
  assert.equal(when(new Date(2026, 11, 1, 9, 5, 59).toISOString()), "01-12-2026 09:05");
  for (const none of [null, undefined, "", "not a date"]) assert.equal(when(none), "");
});
