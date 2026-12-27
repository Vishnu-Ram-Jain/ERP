/** Input credit, GSTR-2B files and the GST bill block (GST Phase 2, batch 1). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { daysText, filingYears, interestDifference, urgency,
  actionsOf, billBody, billForm, billProblems, billServerErrors, billTotal, CREDIT_STATE, fileProblem, newBill, otherState, partProblem, RESULT_2B, RESULT_ORDER, withTax,
} from "../src/features/gst/creditRules.ts";
import { caseValue, OPTIONS, optionText } from "../src/features/gst/gstRules.ts";

const TODAY = "2027-04-20", OURS = "36AABCU9603R1ZO", OTHER = "27AAPFU0939F1ZV";
const bill = (kw = {}) => withTax(newBill({ supplier_name: "Test Supplies", supplier_gstin: OURS, invoice_no: "T-1", invoice_date: "2027-04-01", taxable: "1000", ...kw }), "36");

test("the tax split follows the supplier's State and is rounded half up", () => {
  const b = bill({ taxable: "1000.25", rate: "3" });
  assert.deepEqual([b.cgst, b.sgst, b.igst, billTotal(b)], ["15.00", "15.00", "", "1030.25"]);
  const o = bill({ supplier_gstin: OTHER, taxable: "1000.50", rate: "5" });
  assert.deepEqual([o.cgst, o.igst, billTotal(o)], ["", "50.03", "1050.53"]);
  assert.equal(otherState(newBill({ state_code: "27" }), "36"), true);
  assert.equal(otherState(newBill(), "36"), false);                                       // no State: ours
  assert.deepEqual(billProblems(b, "36", "1030.25", TODAY), {});
});

test("a wrong bill names its field, like the server", () => {
  const bad = (kw: object, paid: string | null = "1180") => Object.keys(billProblems({ ...bill(), ...kw }, "36", paid, TODAY));
  assert.deepEqual(bad({}), []);
  assert.deepEqual(bad({ cgst: "80" }), ["sgst", "taxable"]);
  assert.deepEqual(bad({ cgst: "0", sgst: "0", igst: "180" }), ["igst"]);
  assert.deepEqual(bad({ rate: "12" }), ["rate"]);
  assert.deepEqual(bad({ cgst: "90.40", sgst: "90.40" }, null), []);                        // within one rupee
  assert.deepEqual(bad({ cgst: "", sgst: "" }, null), ["cgst", "rate"]);
  assert.deepEqual(bad({ invoice_no: " ", invoice_date: null }), ["invoice_no", "invoice_date"]);
  assert.deepEqual(bad({ invoice_date: "2027-04-21" }), ["invoice_date"]);
  assert.deepEqual(bad({}, "1000"), ["taxable"]);
  assert.deepEqual(bad({ supplier_gstin: "36AABCU9603R1ZX" }), ["supplier_gstin"]);
  assert.deepEqual(bad({ round_off: "1.01" }, null), ["round_off"]);
  assert.deepEqual(bad({ claim: "no" }), ["reason"]);
  assert.deepEqual(bad({ claim: "part", reason: "Half private", claim_cgst: "90", claim_sgst: "90" }), ["claim_cgst"]);
  assert.deepEqual(bad({ claim: "part", reason: "Half private", claim_cgst: "45", claim_sgst: "45" }), []);
});

test("under reverse charge the supplier gets the value only and no tax is typed", () => {
  const b = withTax(newBill({ supplier_name: "The Landlord", taxable: "10000", reverse_charge_case: "rcm_rent", rate: "18" }), "36");
  assert.deepEqual([b.cgst, billTotal(b), billProblems(b, "36", "10000", TODAY)], ["", "10000.00", {}]);
  const body = billBody(b);
  assert.deepEqual([body.rate, body.cgst, body.invoice_no, body.round_off], ["0", "0", "", "0"]);
  assert.deepEqual(Object.keys(billProblems({ ...b, supplier_gstin: OURS }, "36", "10000", TODAY)), ["invoice_no"]);
  const saved = billForm({ ...b, cgst: "900.00", sgst: "900.00", rate: "18", invoice_no: "EXP-1", invoice_date: "2027-04-02" });
  assert.deepEqual([saved.cgst, saved.invoice_no, saved.invoice_date], ["", "", null]);       // a made-up number is not sent back
});

test("a saved bill comes back as it was entered, and the reason goes only with a refusal", () => {
  const b = { ...bill(), claim: "no" as const, reason: "Food for the staff" };
  assert.deepEqual(billForm({ ...b, version: 3 }), b);
  assert.equal(billBody({ ...b, claim: "yes" }).reason, "");
  assert.equal(billBody(b).claim_cgst, "0");
  assert.deepEqual(billServerErrors({ "gst_bill.rate": "wrong", amount: "x" }), { rate: "wrong" });
});

test("a part of the credit is above 0, within each head, CGST = SGST", () => {
  const most = { cgst: "90.00", sgst: "90.00", igst: "0.00" };
  assert.equal(partProblem({ cgst: "90", sgst: "90", igst: "0" }, most), null);
  for (const [c, s, i] of [["0", "0", "0"], ["10", "20", "0"], ["90.01", "90.01", "0"], ["1", "1", "1"], ["-1", "-1", "3"]]) assert.ok(partProblem({ cgst: c, sgst: s, igst: i }, most), `${c}/${s}/${i}`);
});

test("only the steps that fit a record are offered", () => {
  const t = (kw: Record<string, string>) => Object.fromEntries(Object.keys(CREDIT_STATE).map((k) => [k, { total: kw[k] ?? "0.00" }]));
  const on = (a: object) => Object.entries(a).filter(([, v]) => v).map(([k]) => k);
  assert.deepEqual(on(actionsOf(t({ pending: "180.00" }), t({}), "180.00", "0.00")), ["confirm", "block"]);
  assert.deepEqual(on(actionsOf(t({ claimed: "180.00" }), t({}), "0.00", "180.00")), ["takeBack", "block"]);
  assert.deepEqual(on(actionsOf(t({ claimed: "180.00" }), t({ claimed: "180.00" }), "0.00", "0.00")), ["block", "reverse"]);
  assert.deepEqual(on(actionsOf(t({ temporarily_reversed: "180.00" }), t({ claimed: "180.00" }), "0.00", "0.00")), ["reverse", "giveUp"]);
  assert.deepEqual(on(actionsOf(t({ blocked: "180.00" }), t({}), "0.00", "0.00")), ["unblock"]);
});

test("only the portal's JSON file is taken", () => {
  assert.equal(fileProblem([{ name: "returns_R2B.JSON", size: 10 }]), null);
  assert.match(fileProblem([{ name: "2b.xlsx", size: 10 }])!, /not the JSON file/);
  assert.match(fileProblem([{ name: "2b.zip", size: 10 }])!, /ZIP must be opened/);
  assert.match(fileProblem([{ name: "a.json", size: 11 * 1024 * 1024 }])!, /larger than 10 MB/);
  assert.ok(fileProblem([]) && fileProblem(Array.from({ length: 21 }, () => ({ name: "a.json", size: 1 }))));
  assert.deepEqual([...RESULT_ORDER].sort(), Object.keys(RESULT_2B).sort());                   // every result has a place
});

test("a reverse charge case is saved as code@rate and is off until then", () => {
  assert.equal(caseValue(" 997212 ", "18.0"), "997212@18");
  for (const [c, r] of [["", "18"], ["99", "18"], ["997212", ""], ["997212", "0"], ["997212", "101"]]) assert.equal(caseValue(c, r), null);
  assert.equal(optionText("rcm_rent", "997212@18"), "On: code 997212, 18%");
  assert.equal(optionText("match_tolerance", "2.50"), "₹2.5");
  assert.equal(OPTIONS.filter((o) => o.kind === "case").length, 4);
});

test("the 180-day list counts days and offers the years to check", () => {
  assert.deepEqual([daysText(12), daysText(1), daysText(0), daysText(-1), daysText(-5), daysText(null)], ["in 12 days", "in 1 day", "today", "1 day ago", "5 days ago", ""]);
  assert.deepEqual([urgency(-3), urgency(6), urgency(7), urgency(30)], ["#dc2626", "#dc2626", "#ea580c", "#64748b"]);
  assert.deepEqual(filingYears("2027-03-31"), ["2026-27", "2025-26", "2024-25", "2023-24"]);
  assert.equal(filingYears("2027-04-01")[0], "2027-28");
  assert.equal(filingYears("2099-04-01")[0], "2099-00");
});

test("an adjusted interest shows its difference with the sign", () => {
  assert.equal(interestDifference("20.50", "25.00"), "+4.50");
  assert.equal(interestDifference("20.50", "0"), "-20.50");
  assert.equal(interestDifference("20.10", "20.10"), "0.00");
});
