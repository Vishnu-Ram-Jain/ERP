/** The complete GSTR-3B: credit use, the form of what was filed, and the links of the Overview cards. */
import { test } from "node:test";
import assert from "node:assert/strict";
import { asCalculated, cardLink, cashOf, creditAndDue, type CreditUse, differing, FILED_ROWS, headsTotal, holdsUp, interestOf, lateFeeSteps, type Line3b, netOf, NONE, useProblems, yearsOf } from "../src/features/gst/gstr3bRules.ts";

const h = (igst: string, cgst: string, sgst: string) => ({ igst, cgst, sgst });
const none: CreditUse = { igst_igst: "0", igst_cgst: "0", igst_sgst: "0", cgst_cgst: "0", cgst_igst: "0", sgst_sgst: "0", sgst_igst: "0" };
const line = (table: string, igst: string, cgst: string, sgst: string, taxable = "0.00"): Line3b => ({ table, title: table, calculated: { taxable, igst, cgst, sgst }, portal: null, filed: null });
// Example 13 of the design.
const lines = [line("3.1a", "0.00", "15600.00", "15600.00", "1040000.00"), line("3.1d", "0.00", "1800.00", "1800.00", "20000.00"), line("4A3", "0.00", "1800.00", "1800.00"),
  line("4A5", "6000.00", "7080.00", "7080.00"), line("4B1", "0.00", "207.00", "207.00"), line("4B2", "0.00", "300.00", "300.00")];
const use: CreditUse = { ...none, igst_cgst: "3000.00", igst_sgst: "3000.00", cgst_cgst: "9373.00", sgst_sgst: "9373.00" };

test("example 13: net credit, what can be used, and the cash", () => {
  const f = asCalculated(lines, use);
  assert.deepEqual(netOf(f), h("6000.00", "8373.00", "8373.00"));
  const { available, due } = creditAndDue(h("0", "1000", "1000"), f);
  assert.deepEqual([available, due], [h("6000.00", "9373.00", "9373.00"), h("0.00", "15600.00", "15600.00")]);
  assert.deepEqual(useProblems(use, available, due), []);
  const cash = cashOf(use, due, f.reverse);
  assert.deepEqual([cash, headsTotal(cash)], [h("0.00", "5027.00", "5027.00"), "10054.00"]);
  assert.deepEqual(f.interest, NONE);                                             // a table the ERP has nothing for
});

test("the credit rules", () => {
  const says = (u: Partial<CreditUse>, have: ReturnType<typeof h>, due: ReturnType<typeof h>) => useProblems({ ...none, ...u }, have, due).join(" ");
  assert.match(says({ cgst_cgst: "11" }, h("0", "10", "0"), h("0", "20", "0")), /More CGST credit is used/);
  assert.match(says({ cgst_cgst: "11" }, h("0", "20", "0"), h("0", "10", "0")), /More CGST is paid/);
  assert.match(says({ igst_cgst: "10" }, h("10", "0", "0"), h("5", "20", "0")), /IGST credit pays IGST first/);
  assert.match(says({ cgst_cgst: "10" }, h("5", "10", "0"), h("0", "20", "0")), /used up before/);
  assert.match(says({ cgst_igst: "10" }, h("0", "10", "0"), h("10", "10", "0")), /CGST credit pays CGST before IGST/);
  assert.match(says({ sgst_igst: "10" }, h("0", "0", "10"), h("10", "0", "10")), /SGST credit pays SGST before IGST/);
  assert.match(says({ sgst_sgst: "-1" }, h("0", "0", "10"), h("0", "0", "10")), /below zero/);
});

test("credit given back above the balance is tax to pay", () => {
  const f = { ...asCalculated([line("4B2", "0.00", "900.00", "900.00")], none) };
  assert.deepEqual(creditAndDue(h("0", "500", "900"), f), { available: h("0.00", "0.00", "0.00"), due: h("0.00", "400.00", "0.00") });
});

test("what was filed with other figures is named", () => {
  const f = asCalculated(lines, use);
  assert.deepEqual(differing(f, lines, use), []);
  assert.deepEqual(differing({ ...f, late_fee: h("0", "25", "25"), outward: { ...f.outward, taxable: "1" }, use: { ...use, igst_cgst: "1" } }, lines, use), ["3.1a", "5.1f", "Credit use"]);
  assert.equal(FILED_ROWS.length, 10);
});

test("only blocking and unexplained points hold up a return", () => {
  assert.deepEqual([["blocking", "explained"], ["to_explain", "open"], ["to_explain", "explained"], ["information", "open"]].map(([type, state]) => holdsUp({ type, state })), [true, true, false, false]);
});

test("a card opens its list with the same filters", () => {
  const url = new URL(cardLink("pending", ["2027-04"], { supplier: "A & B", state: "27", source: "bill", result: "exact" }), "http://x");
  assert.deepEqual(Object.fromEntries(url.searchParams), { month: "2027-04", tab: "input-credit", all: "1", state: "pending", supplier: "A & B", place: "27", source: "bill", result: "exact" });
  assert.match(cardLink("unmatched", ["2027-04"], { result: "exact" }), /result=none/);
  assert.match(cardLink("claimed", ["2027-04", "2027-05"], {}), /month=2027-05.*claimed_in=2027-04%2C2027-05/);
  assert.equal(cardLink("not_filed", [], {}), "/gst/periods");
  assert.deepEqual(yearsOf(["2028-04", "2028-03", "2027-04"]), ["2829", "2728"]);
});

test("table 5.1 adds the interest of a late return, of credit given back and of missed sales", () => {
  const d = { interest_late: h("0.00", "3.70", "3.70"), interest_reversals: h("0.10", "0.00", "0.20"), interest_missed: h("0.00", "2.15", "2.14") };
  assert.deepEqual(interestOf(d), h("0.10", "5.85", "6.04"));
  assert.deepEqual(interestOf({ interest_late: NONE, interest_reversals: NONE, interest_missed: NONE }), h("0.00", "0.00", "0.00"));
});

test("the late fee in words: nil only without tax to pay, and never a guessed limit", () => {
  const rs = (v: string) => `₹${Number(v)}`;
  const w = { days: 50, tax: "3000.00", nil: false, turnover_year: "2025-26", per_day: "50.00", before_limit: "2500.00", limit: "2000.00", limit_name: "turnover up to ₹1.5 crore", fee: "2000.00", missing: [] };
  assert.deepEqual(lateFeeSteps(w, rs), ["Tax to pay before credit: ₹3000. This is not a nil return, also when credit pays all of it.", "50 days × ₹50 = ₹2500",
    "Highest fee: ₹2000 (turnover up to ₹1.5 crore, year 2025-26)", "Late fee: ₹2000, half central and half state"]);
  const nil = lateFeeSteps({ ...w, tax: "0", nil: true, days: 30, per_day: "20", before_limit: "600", limit: "500", limit_name: "a return without tax to pay", fee: "500" }, rs);
  assert.deepEqual([nil[0], nil[2]], ["No tax to pay before credit: the fee of a nil return.", "Highest fee: ₹500 (a return without tax to pay)"]);
  const open = lateFeeSteps({ ...w, limit: null, limit_name: "", fee: "2500.00", missing: ["the turnover group of 2025-26"] }, rs);
  assert.deepEqual(open.slice(2), ["Late fee: ₹2500, half central and half state", "Not entered in Settings yet: the turnover group of 2025-26"]);
});
