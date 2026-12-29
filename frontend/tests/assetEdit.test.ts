/**
 * Editing inventory assets (src/features/inventory/assetEdit.ts, ERP-DEV-033), mirroring the
 * backend's inventory/editing.py.  Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  addSpecification, specificationText,
  assetKind, canEditAsset, editPayload, editReasonProblem, formValues, historyRows, lockedFields, mcTypesFor,
  salePriceLabel, salePriceProblem,
} from "../src/features/inventory/assetEdit.ts";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
const asset = (over: Record<string, any> = {}) => ({
  id: 7, tag_number: "RNG-925-000007", transaction_type: "gm", rfid_tag_number: "", huid: "", receipt_number: "Y2627ABC001",
  inward_date: "2026-12-09", age_days: 0, name: "Ring", pcs: 1, pcs_rate: "0.00", purchase_rate: "100.00",
  gross_wt: "4.000", less_wt: "0.000", net_wt: "4.000", pure_wt: "3.700", avail_wt: "4.000",
  product_type: { id: 1, label: "Silver" }, category: { id: 2, name: "Rings" }, subcategory: { id: 3, name: "Plain" },
  purity: { id: 4, label: "92.5" }, net_mc: "40.00", mc: "10.00", mc_type: "/gm", sale_mc: "12.00", wastage: "0",
  wastage_type: "%", sale_mc_type: "/gm", sale_wastage: "0.000", sale_wastage_type: "%", hm_charge: "0.00", hm_tax_pct: "0", hm_with_tax: "0.00", total_amount: "0.00",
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
  // Acquired directly for a Product Order: edited like a piece from a purchase (backend editing.kind_of).
  assert.equal(assetKind(asset({ purchase_item_id: null, order_item_id: 7, transaction_type: "gm" })), "weight");
  assert.equal(assetKind(asset({ purchase_item_id: null, order_item_id: 7, transaction_type: "piece" })), "piece");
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
  // Owner 2026-12-12: the purchase charges come from the purchase line; the sale ones are edited.
  for (const f of ["product_type_id", "purchase_rate", "pcs_rate", "pcs", "less_wt", "net_mc", "total_amount",
    "mc", "mc_type", "wastage", "wastage_type"]) assert.ok(weight.has(f), f);
  for (const f of ["gross_wt", "purity_id", "sale_mc", "sale_mc_type", "sale_wastage", "sale_wastage_type", "sale_price",
    "category_id"]) assert.ok(!weight.has(f), f);
  assert.ok(!direct.has("mc") && !direct.has("wastage"));
  const piece = lockedFields("piece");
  for (const f of ["gross_wt", "purity_id", "mc", "mc_type", "sale_mc", "sale_mc_type", "wastage", "sale_wastage"]) assert.ok(piece.has(f), f);
  // Sales Stage 2: the Purchase Piece Price comes from the purchase; the Sale Piece Price is edited.
  assert.ok(piece.has("pcs_rate") && !piece.has("sale_price") && !piece.has("section_id"));
  assert.ok(!direct.has("pcs_rate") && !direct.has("sale_price"));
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
  assert.deepEqual(editPayload("piece", { ...original, gross_wt: 9, pcs_rate: 300, sale_price: 650 }, original), { sale_price: "650" });
  // Purchase charges are never sent for a tagged piece; sale charges are; H/M is never sent.
  assert.deepEqual(editPayload("weight", { ...original, mc: 99, wastage: 3, sale_mc_type: "%", sale_wastage: 0.5, hm_charge: 9 }, original),
    { sale_mc_type: "%", sale_wastage: "0.5" });
});

test("Sale Value (weight / direct) and Sale Piece Price (Piece line)", () => {
  assert.equal(formValues(asset({ sale_price: "150.00" })).sale_price, 150);
  assert.equal(formValues(asset({ transaction_type: "piece", sale_price: null })).sale_price, null);   // Not Set
  assert.equal(salePriceLabel("weight"), "Sale Value");
  assert.equal(salePriceLabel("piece"), "Sale Piece Price");
  assert.equal(salePriceProblem("weight", 0), null);                   // 0 = priced at sale
  assert.ok(salePriceProblem("weight", null));
  assert.ok(salePriceProblem("direct", -1));
  for (const bad of [null, 0, ""]) assert.ok(salePriceProblem("piece", bad));
  assert.equal(salePriceProblem("piece", 650), null);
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

test("Purchase Value recalculations say what caused them", () => {
  const [voided, amended] = historyRows([
    { id: 3, action: "purchase_value_recalc", created_at: "2026-12-11T10:00:00Z", actor_name: "Admin",
      before: { tag: "Y", purchase_value: "109.17" }, after: { purchase_value: "109.16", after_void_of: "X" } },
    { id: 4, action: "purchase_value_amend", created_at: "2026-12-11T11:00:00Z", actor_name: "Admin",
      before: { tag: "Y", purchase_value: "1135.32" }, after: { purchase_value: "1190.40", receipt_no: "Y2627ABC001", line_no: 1 } },
  ]);
  assert.equal(voided.action, "Purchase Value recalculated");
  assert.equal(voided.reason, "After Tag X was voided");
  assert.deepEqual(voided.changes, [{ field: "Purchase Value", from: "109.17", to: "109.16" }]);
  assert.equal(amended.action, "Purchase Value changed by purchase amendment");
  assert.equal(amended.reason, "Purchase Y2627ABC001 amended");
});

// Piece Rate Non-Tag Entry (owner 2026-12-24), backend editing.kind_of "direct_piece".
test("a Piece Rate Non-Tag Entry edits Pcs, Purchase Value and Sale Value only", () => {
  assert.equal(assetKind(asset({ purchase_item_id: null, transaction_type: "piece" })), "direct_piece");
  const k = lockedFields("direct_piece");
  for (const f of ["gross_wt", "purity_id", "mc", "sale_mc", "wastage", "sale_wastage", "purchase_rate", "pcs_rate",
    "total_amount", "less_wt", "net_mc", "dealer_id"]) assert.ok(k.has(f), f);
  for (const f of ["pcs", "purchase_value", "sale_price", "category_id", "section_id"]) assert.ok(!k.has(f), f);
  // The Purchase Value is typed only here, and only with sale:view_cost.
  assert.ok(lockedFields("direct_piece", false).has("purchase_value"));
  for (const kind of ["direct", "weight", "piece"] as const) assert.ok(lockedFields(kind).has("purchase_value"), kind);
  const original = { pcs: 3, purchase_value: 1000, sale_price: 1500, pcs_rate: 333.33, gross_wt: 0 };
  assert.deepEqual(editPayload("direct_piece", { ...original, pcs: 4, purchase_value: 1001, pcs_rate: 1, gross_wt: 5 }, original),
    { pcs: "4", purchase_value: "1001" });
  assert.deepEqual(editPayload("direct_piece", { ...original, purchase_value: 900, sale_price: 1600 }, original, false),
    { sale_price: "1600" });
  assert.equal(editPayload("direct", { ...original, purchase_value: 5 }, original).purchase_value, undefined);
  for (const bad of [null, 0, ""]) assert.ok(salePriceProblem("direct_piece", bad));
  assert.equal(salePriceProblem("direct_piece", 1500), null);
});

test("a chosen specification is copied to the item once, beside what it already has", () => {
  const typed = [{ name: "Size", value: "5" }];
  const entry = { id: 9, name: "SIZE 1.14", value: "1.14" };
  const both = addSpecification(typed, entry);
  assert.deepEqual(both, [{ name: "Size", value: "5" }, { name: "SIZE 1.14", value: "1.14" }]);
  assert.equal(addSpecification(both, entry), both);
  assert.deepEqual(both.map(specificationText), ["Size: 5", "SIZE 1.14"]);
  assert.equal(specificationText({ name: "Plain", value: "" }), "Plain");
});
