import test from "node:test";
import assert from "node:assert/strict";
import {
  addMonths, addRupees, chitAmountProblem, chitLineOff, chitNo, chitProblem, quotePaise, closureInr, dueDate, gramsFor, groupCodeError, instalmentsAmount, maturityDate, paymentProblems, roundingBound, schemeEditNote, valueOf,
} from "../src/features/schemes/schemeRules.ts";

test("Chit ID: group code + exactly 4 digits", () => {
  assert.equal(chitNo("WS5", 2), "WS50002");
  assert.equal(chitNo("WS5", 9999), "WS59999");
  assert.throws(() => chitNo("WS5", 10000));
  assert.equal(groupCodeError("WS5"), null);
  assert.ok(groupCodeError("5WS"));
  assert.ok(groupCodeError("W"));
  assert.ok(groupCodeError("WS-5"));
});

test("dates: dues and maturity (the owner's WS50002)", () => {
  assert.equal(dueDate("2026-11-16", 1), "2026-11-16");
  assert.equal(dueDate("2026-11-16", 5), "2027-03-16");
  assert.equal(maturityDate("2026-11-16", 5), "2027-04-16");
  assert.equal(addMonths("2027-01-31", 1), "2027-02-28");
  assert.equal(addMonths("2028-01-31", 1), "2028-02-29");
});

test("grams once per receipt, 3 dp half-up, same as the server", () => {
  assert.equal(gramsFor("2000", "140.01"), "14.285");
  assert.equal(gramsFor("10000", "140.01"), "71.423");
  assert.equal(gramsFor("2000", "155"), "12.903");
  assert.equal(gramsFor("2000", "165"), "12.121");
  assert.equal(gramsFor("2000", "0"), null);
  assert.equal(gramsFor("abc", "150"), null);
  assert.equal(roundingBound(12), "0.0060");
});

test("payment checks", () => {
  const base = { entryKind: "current" as const, paymentDate: "2026-12-23", today: "2026-12-23", enrolDate: "2026-12-01",
    instalments: 2, amount: "4000.00", instalment: "2000.00", openDues: 3, mode: "Cash", kind: "money" as const, rate: "", grams: "" };
  assert.equal(instalmentsAmount("2000", 3), "6000.00");
  assert.deepEqual(paymentProblems(base), []);
  assert.match(paymentProblems({ ...base, amount: "3000.00" })[0], /4000.00/);
  assert.match(paymentProblems({ ...base, instalments: 4 })[0], /1 to 3/);
  assert.match(paymentProblems({ ...base, paymentDate: "2026-12-20" })[0], /Late entry/);
  assert.deepEqual(paymentProblems({ ...base, entryKind: "late", paymentDate: "2026-12-20" }), []);
  assert.match(paymentProblems({ ...base, kind: "weight" })[0], /rate/);
  assert.match(paymentProblems({ ...base, openDues: 0 })[0], /already paid/);
});

test("closure in rupees of a Weight chit", () => {
  assert.equal(valueOf("24.265", "172.87"), "4194.69");
  assert.equal(valueOf("1.000", "170"), "170.00");
  assert.equal(valueOf("0.005", "1"), "0.01");                         // half up
  assert.equal(valueOf("abc", "1"), null);
  assert.deepEqual(closureInr("24.265", "1.000", "172.87", ""), { principal: "4194.69", bonus: "172.87", total: "4367.56" });
  assert.equal(addRupees("8000.00", "250.5"), "8250.50");
  assert.equal(addRupees("x", "1"), null);
  assert.deepEqual(closureInr("24.265", "0", "172.87", "250"), { principal: "4194.69", bonus: "0.00", total: "4444.69" });
});

const q = { waiver: "320.40", lines: [{ index: 1, waiver: "320.40" }] };
test("Chit on a bill: puts the server's waiver on its line only", () => {
  assert.deepEqual(chitLineOff(q, 3), [0, 32040, 0]);
  assert.equal(chitLineOff({ waiver: "0.00", lines: [] }, 2), null);
  assert.equal(chitLineOff(null, 2), null);
});
test("Chit on a bill: refuses what the server refuses", () => {
  const base = { orderBill: false, repair: false, partyType: "customer", discountMode: "none", waives: true, coupon: false, ownLineDiscount: false };
  assert.equal(chitProblem(base), null);
  assert.match(chitProblem({ ...base, repair: true })!, /Repair/);
  assert.match(chitProblem({ ...base, orderBill: true })!, /transfer the scheme/);
  assert.match(chitProblem({ ...base, partyType: "dealer" })!, /customer/);
  assert.match(chitProblem({ ...base, discountMode: "final" })!, /Final Amount/);
  assert.equal(chitProblem({ ...base, waives: false, discountMode: "final" }), null);
  assert.match(chitProblem({ ...base, coupon: true })!, /coupon/);
  assert.match(chitProblem({ ...base, ownLineDiscount: true })!, /manual discount/);
});
test("Chit on a bill: checks a typed scheme amount exactly", () => {
  assert.equal(chitAmountProblem("", "500.00"), null);
  assert.equal(chitAmountProblem("500", "500.00"), null);
  assert.match(chitAmountProblem("500.01", "500.00")!, /at most/);
  assert.match(chitAmountProblem("0", "500.00")!, /more than zero/);
  assert.match(chitAmountProblem("1.234", "500.00")!, /2 decimals/);
  assert.equal(quotePaise("1433.86"), 143386);
});

test("Sale Edit of a scheme bill: the dialog's note", () => {
  assert.equal(schemeEditNote(null), null);
  assert.equal(schemeEditNote({ scheme_disb_no: "" }), null);
  assert.equal(schemeEditNote({ scheme_disb_no: "M2627DISB0003", scheme_before: "2867.72", scheme_paid: "1433.86", scheme_returned: "1433.86",
    scheme_waiver_before: "640.80", scheme_waiver: "320.40", scheme_rate: "150.50", scheme_grams_before: "19.055", scheme_grams: "9.527" }),
  "Savings scheme M2627DISB0003: ₹2867.72 → ₹1433.86 (19.055 g → 9.527 g at the bill's ₹150.50/g). ₹1433.86 goes back to the disbursement (not money). Waiver ₹640.80 → ₹320.40.");
  assert.equal(schemeEditNote({ scheme_disb_no: "D1", scheme_before: "1000.00", scheme_paid: "1000.00", scheme_returned: "0.00",
    scheme_waiver_before: "0.00", scheme_waiver: "0.00", scheme_rate: null, scheme_grams_before: null, scheme_grams: null }),
  "Savings scheme D1 still pays ₹1000.00.");
});
