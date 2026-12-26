import { test } from "node:test";
import assert from "node:assert/strict";
import { suggestSupply } from "../src/features/gst/supplyRules.ts";
import { totalRows } from "../src/features/sales/invoiceParts.ts";
import { placeOfSupply } from "../src/features/sales/invoiceFormat.ts";
import type { Invoice } from "../src/features/sales/invoiceTypes.ts";

// The same cases as backend/tests/test_gst_notes.py::test_place_of_supply.
const CASES: [Parameters<typeof suggestSupply>[1], string, string, string][] = [
  [{}, "intra", "counter", "36"],
  [{ buyerState: "27" }, "intra", "counter_other_state", "36"],
  [{ buyerState: "27", deliveryMode: "courier", deliveryState: "27" }, "inter", "delivered", "27"],
  [{ buyerState: "27", deliveryMode: "delivered", deliveryState: "36" }, "intra", "delivered", "36"],
  [{ gstin: "27AAPFU0939F1ZV" }, "inter", "registered", "27"],
  [{ gstin: "36AABCU9603R1ZO", deliveryMode: "courier", deliveryState: "27" }, "intra", "registered", "36"],
  [{ buyerState: "27", repair: true }, "inter", "service", "27"],
  [{ repair: true }, "intra", "service", "36"],
];

test("the tax type follows the place of supply", () => {
  for (const [input, supply, rule, place] of CASES) {
    assert.deepEqual(suggestSupply("36", input), { supply, rule, place }, JSON.stringify(input));
  }
});

const invoice = {
  supply: "intra", cgst_rate: "1.5", sgst_rate: "1.5", igst_rate: "0", subtotal: "3000", line_discount: "0", bill_discount: "0",
  taxable_value: "3000", cgst: "45", sgst: "45", igst: "0", bill_total: "3090", exchange_value: "0", net_payable: "3090",
  exchange_excess: "0", amount_paid: "0", credit_used: "0", amount_due: "0", buyer: { state: "Telangana" },
} as unknown as Invoice;

test("an invoice added to a bill shows its own total and no payments", () => {
  const labels = totalRows({ ...invoice, added_to: "S2627-00040" }, { payment_breakdown: true }).map((r) => r.label);
  assert.deepEqual(labels, ["Subtotal", "Taxable Value", "CGST @ 1.5%", "SGST @ 1.5%", "Bill Total"]);
  assert.ok(totalRows(invoice, { payment_breakdown: true }).some((r) => r.label === "Balance Due"));
});

test("the place of supply of a tax invoice is the saved one", () => {
  assert.equal(placeOfSupply({ ...invoice, place_of_supply: "36-Telangana" }), "36-Telangana (Intra-state supply)");
  assert.equal(placeOfSupply(invoice), "Telangana (Intra-state supply)");
});
