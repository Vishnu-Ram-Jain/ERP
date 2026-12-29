/**
 * Dealer Ledger Account layout (owner 2026-12-20, point 7). Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { type DealerStatement, closingText, fyOptions, layoutRows, statementHtml } from "../src/features/reports/ledgerStatement.ts";

// The owner's example in our signs: the dealer owes 7,01,770 at the start (Debit), then sales, credit notes
// and receipts; closing 13,85,379 Debit, written "By Closing Balance" so both columns total 27,97,901.
const ST: DealerStatement = {
  dealer_id: 1, dealer_name: "Sree Mayuri Jewellery", dealer_code: "MDLR000001", address_lines: ["Lic Colony", "Hyderabad"],
  gstin: "", contact: "", date_from: "2025-04-01", date_to: "2026-03-10", opening_value: "-701770.00", opening_metal: "0.000",
  closing_value: "-1385379.00", closing_metal: "0.000",
  lines: [
    { date: "2025-04-08", side: "By", particulars: "Credit note", vch_type: "Purchase Return", vch_no: "KJCN2526-0001",
      source_type: "purchase_return", source_id: 1, debit_value: "0.00", credit_value: "1412522.00", debit_metal: "0.000",
      credit_metal: "0.000", narration: "" },
    { date: "2025-06-16", side: "To", particulars: "Sale bill balance due", vch_type: "Sale", vch_no: "KJ2526-0054",
      source_type: "sale", source_id: 2, debit_value: "2096131.00", credit_value: "0.00", debit_metal: "0.000",
      credit_metal: "0.000", narration: "" },
  ],
  total_debit_value: "2797901.00", total_credit_value: "1412522.00", total_debit_metal: "0.000", total_credit_metal: "0.000",
  closing_value_side: "By", closing_metal_side: "To", grand_total_value: "2797901.00", grand_total_metal: "0.000", has_metal: false,
};

test("financial years run 1 April to 31 March; the current one ends today", () => {
  const [cur, prev] = fyOptions("2026-12-20");
  assert.deepEqual(cur, { value: 2026, label: "FY 2026-27", from: "2026-04-01", to: "2026-12-20" });
  assert.deepEqual(prev, { value: 2025, label: "FY 2025-26", from: "2025-04-01", to: "2026-03-31" });
  assert.equal(fyOptions("2027-02-01")[0].from, "2026-04-01");
});

test("opening, lines, totals, closing and grand totals are laid out as in the example", () => {
  const rows = layoutRows(ST);
  assert.deepEqual(rows.map((r) => [r.kind, r.side, r.debit, r.credit]), [
    ["opening", "To", "701770.00", ""],
    ["line", "By", "", "1412522.00"],
    ["line", "To", "2096131.00", ""],
    ["total", "", "2797901.00", "1412522.00"],
    ["closing", "By", "", "1385379.00"],
    ["grand", "", "2797901.00", "2797901.00"],
  ]);
  assert.equal(closingText(ST), "Sree Mayuri Jewellery owes the shop ₹13,85,379.00.");
});

test("the printed Ledger Account carries the shop, the dealer, the period and the balanced totals", () => {
  const html = statementHtml(ST, { name: "Shop & Co", address: "Manikonda", gstin: "36ABCDE1234F1Z1" }, "20-12-2026 10:00");
  for (const part of ["Shop &amp; Co", "Sree Mayuri Jewellery", "Ledger Account", "Lic Colony", "01-04-2025 to 10-03-2026",
    "Opening Balance", "Closing Balance", "27,97,901.00", "13,85,379.00", "7,01,770.00", "KJ2526-0054"]) {
    assert.ok(html.includes(part), part);
  }
  assert.ok(!html.includes("Debit metal"));                       // no metal columns without metal
  assert.ok(statementHtml({ ...ST, has_metal: true }, null, "x").includes("Debit metal (g)"));
});

test("the closing note states the metal balance apart from the value", () => {
  assert.equal(closingText({ ...ST, closing_value: "401770.00", closing_metal: "5.250" }),
    "The shop owes Sree Mayuri Jewellery ₹4,01,770.00. The shop owes Sree Mayuri Jewellery 5.250 g of metal.");
  assert.equal(closingText({ ...ST, closing_value: "0.00", closing_metal: "-1.000" }), "Sree Mayuri Jewellery owes the shop 1.000 g of metal.");
  assert.equal(closingText({ ...ST, closing_value: "0.00", closing_metal: "0.000" }), "Settled: nothing is owed either way.");
});
