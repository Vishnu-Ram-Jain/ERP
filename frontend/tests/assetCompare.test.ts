import { test } from "node:test";
import assert from "node:assert/strict";
import { purchaseVsSale } from "../src/features/inventory/assetCompare.ts";

const weight = {
  transaction_type: "gm", net_wt: "6.000", pcs_rate: "0.00", purchase_rate: "100.00", mc: "120.00", mc_type: "/pcs",
  net_mc: "120.00", wastage: "5", wastage_type: "%", sale_mc: "15.00", sale_mc_type: "/gm", sale_wastage: "0.250",
  sale_wastage_type: "/pcs", sale_price: "0.00", purchase_value: "1135.32",
};
const row = (rows: { field: string; purchase: string; sale: string }[], f: string) => rows.find((r) => r.field === f);

test("a weight piece: purchase and sale charges side by side", () => {
  const rows = purchaseVsSale(weight, false);
  assert.deepEqual(rows.map((r) => r.field), ["MC", "MC Type", "Total MC", "Wastage", "Wst Type", "Wastage (g)", "Rate"]);
  assert.deepEqual(row(rows, "Total MC"), { field: "Total MC", purchase: "₹120.00", sale: "₹90.00" });
  assert.deepEqual(row(rows, "Wastage (g)"), { field: "Wastage (g)", purchase: "0.300", sale: "0.250" });
  assert.equal(row(rows, "Rate")?.sale, "Priced at sale");
});

test("cost rows only with sale:view_cost; markup only when both values are known", () => {
  assert.deepEqual(row(purchaseVsSale(weight, true), "Value"), { field: "Value", purchase: "₹1,135.32", sale: "At sale" });
  assert.equal(row(purchaseVsSale(weight, true), "Markup"), undefined);
  const fixed = purchaseVsSale({ ...weight, sale_price: "1500.00" }, true);
  assert.equal(row(fixed, "Markup")?.sale, "₹364.68");
  assert.equal(row(fixed, "Rate")?.sale, "₹1,500.00 (fixed)");
});

test("a % Sale MC has no amount before the sale; a Piece-line piece compares prices", () => {
  assert.equal(row(purchaseVsSale({ ...weight, sale_mc: "10", sale_mc_type: "%" }, false), "Total MC")?.sale,
    "% of the metal value, at sale");
  const piece = purchaseVsSale({ ...weight, transaction_type: "piece", pcs_rate: "350.00", sale_price: "500.00", purchase_value: "350.00" }, true);
  assert.deepEqual(piece.map((r) => [r.field, r.purchase, r.sale]), [
    ["Piece Price", "₹350.00", "₹500.00"], ["Value", "₹350.00", "₹500.00"], ["Markup", "", "₹150.00"]]);
  // GST that can never be claimed is part of the cost.
  const lost = purchaseVsSale({ ...weight, transaction_type: "piece", pcs_rate: "350.00", sale_price: "500.00", purchase_value: "350.00", gst_cost: "10.50" }, true);
  assert.deepEqual(lost.slice(-2).map((r) => [r.field, r.purchase, r.sale]), [["GST in cost", "₹10.50", ""], ["Markup", "", "₹139.50"]]);
});

test("a Piece Rate entry of several pieces compares per piece", () => {
  const entry = { ...weight, transaction_type: "piece", pcs: 3, pcs_rate: "333.33", sale_price: "1500.00", purchase_value: "1000.00" };
  assert.deepEqual(row(purchaseVsSale(entry, false), "Piece Price"), { field: "Piece Price", purchase: "₹333.33", sale: "₹500.00" });
  // The totals: the whole entry's cost against its whole Sale Value.
  assert.deepEqual(row(purchaseVsSale(entry, true), "Value"), { field: "Value", purchase: "₹1,000.00", sale: "₹1,500.00" });
});

test("a Piece item's purchase price hidden without sale:view_cost", () => {
  const entry = { ...weight, transaction_type: "piece", pcs: 1, pcs_rate: null, sale_price: "500.00", purchase_value: null };
  assert.deepEqual(row(purchaseVsSale(entry, false), "Piece Price"), { field: "Piece Price", purchase: "Hidden", sale: "₹500.00" });
  assert.equal(row(purchaseVsSale(entry, false), "Value"), undefined);
});
