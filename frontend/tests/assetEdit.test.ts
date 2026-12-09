/**
 * Editing inventory assets (src/features/inventory/assetEdit.ts, ERP-DEV-033), mirroring the
 * backend's inventory/editing.py.  Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  assetKind, canEditAsset, editPayload, editReasonProblem, formValues, historyRows, lockedFields, mcTypesFor,
} from "../src/features/inventory/assetEdit.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const asset = (over: Record<string, any> = {}) => ({
  id: 7, tag_number: "RNG-925-000007", transaction_type: "gm", rfid_tag_number: "", huid: "", receipt_number: "Y2627ABC001",
  inward_date: "2026-12-09", age_days: 0, name: "Ring", pcs: 1, pcs_rate: "0.00", purchase_rate: "100.00",
  gross_wt: "4.000", less_wt: "0.000", net_wt: "4.000", pure_wt: "3.700", avail_wt: "4.000",
  product_type: { id: 1, label: "Silver" }, category: { id: 2, name: "Rings" }, subcategory: { id: 3, name: "Plain" },
  purity: { id: 4, label: "92.5" }, net_mc: "40.00", mc: "10.00", mc_type: "/gm", sale_mc: "12.00", wastage: "0",
  wastage_type: "%", hm_charge: "0.00", hm_tax_pct: "0", hm_with_tax: "0.00", total_amount: "0.00",
  inward_type: null, floor: null, section: { id: 5, label: "Front" }, weight_range: null, order_type: null,
  product_label: null, dealer: { id: 9, name: "D" }, purchase_order_number: "INV-1", is_stone_product: false,
  stone_pcs: 0, stone_wt: "0.000", stone_cost: "0.00", specifications: [], additional_charges: [],
  portrait_image_path: "", landscape_image_path: "", product_video: "", brand: "", description: "", placeholder1: "",
  placeholder2: "", likes: 0, wish: 0, allow_ecatalogue: false, status: "in_stock", added_by_name: "", reason_for_edit: "",
  purchase_item_id: 11, ...over,
});

test("the kind follows how the asset was created", () => {
  assert.equal(assetKind(asset()), "weight");
  assert.equal(assetKind(asset({ transaction_type: null })), "weight"); // legacy line
  assert.equal(assetKind(asset({ transaction_type: "piece" })), "piece");
  assert.equal(assetKind(asset({ purchase_item_id: null, transaction_type: null })), "direct");
});

test("only items in stock can be edited", () => {
  assert.equal(canEditAsset(asset()), true);
  assert.equal(canEditAsset(asset({ status: "voided" })), false);
  assert.equal(canEditAsset(asset({ status: "reversed" })), false);
});

test("locked fields by kind; Dealer and Inward Date always", () => {
  const direct = lockedFields("direct");
  assert.ok(direct.has("dealer_id") && direct.has("inward_date") && !direct.has("net_mc") && !direct.has("gross_wt"));
  const weight = lockedFields("weight");
  for (const f of ["product_type_id", "purchase_rate", "pcs", "less_wt", "net_mc", "total_amount"]) assert.ok(weight.has(f), f);
  for (const f of ["gross_wt", "purity_id", "mc", "sale_mc", "pcs_rate", "category_id"]) assert.ok(!weight.has(f), f);
  const piece = lockedFields("piece");
  for (const f of ["gross_wt", "purity_id", "mc", "mc_type", "sale_mc", "wastage", "hm_charge"]) assert.ok(piece.has(f), f);
  assert.ok(!piece.has("pcs_rate") && !piece.has("section_id"));
  assert.deepEqual(mcTypesFor("weight"), ["/gm", "/pcs"]);
  assert.deepEqual(mcTypesFor("direct"), ["/gm", "%", "/pcs"]);
});

test("only changed, editable fields are sent; numbers as strings", () => {
  const original = formValues(asset());
  const values = { ...original, gross_wt: 4.5, category_id: 8, sale_mc: 12, net_mc: 99, dealer_id: 1 };
  assert.deepEqual(editPayload("weight", values, original), { gross_wt: "4.5", category_id: 8 });
  // Same numbers in another form are not a change; a cleared id is sent as null.
  assert.deepEqual(editPayload("weight", { ...original, sale_mc: "12.00", floor_id: undefined }, original), {});
  assert.deepEqual(editPayload("direct", { ...original, total_amount: null, net_mc: 50 }, original), { total_amount: null, net_mc: "50" });
  assert.deepEqual(editPayload("piece", { ...original, gross_wt: 9, pcs_rate: 300 }, original), { pcs_rate: "300" });
});

test("the reason needs at least 5 characters", () => {
  assert.ok(editReasonProblem(""));
  assert.ok(editReasonProblem("  abc  "));
  assert.equal(editReasonProblem("Wrong weight"), null);
});

test("history rows show who changed what, from and to, and why (never the internal Sale MC amount)", () => {
  const rows = historyRows([
    { id: 1, action: "create", created_at: "2026-12-09T10:00:00Z", actor_name: "Admin", before: null, after: { tag: "X", name: "Ring" } },
    { id: 2, action: "edit", created_at: "2026-12-09T11:00:00Z", actor_name: "Ravi",
      before: { tag: "X", gross_wt: "4.000", category_id: "Rings (#2)", net_sale_mc: "48.00" },
      after: { gross_wt: "5.000", category_id: "Bangles (#8)", net_sale_mc: "60.00", reason: "Weighed again" } },
  ]);
  assert.equal(rows[0].action, "Added (Non-Tag Entry)");
  assert.deepEqual(rows[0].changes, []);
  assert.equal(rows[1].action, "Edited");
  assert.equal(rows[1].reason, "Weighed again");
  assert.deepEqual(rows[1].changes, [
    { field: "Gross Wt", from: "4.000", to: "5.000" },
    { field: "Category", from: "Rings (#2)", to: "Bangles (#8)" },
  ]);
});
