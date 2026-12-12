// Mirrors backend tests/test_piece_charges.py (owner 2026-12-12, decisions D and E).
import { test } from "node:test";
import assert from "node:assert/strict";
import { chargeText, defaultSaleWastage, purchaseCharges, saleMcAmount, wastageGrams } from "../src/features/inventory/pieceCharges.ts";

const flat = { total_g_wt: "10.000", mc_units: "flat", mc_value: "200", mc: "200.00", wst_type: "flat", wastage: "0.5", wst: "0.500" };

test("a whole-line MC and wastage are shared by weight", () => {
  assert.deepEqual(purchaseCharges(flat, 6), { mc: 120, mcType: "/pcs", netMc: 120, wastage: 0.3, wastageType: "/pcs", wastageGrams: 0.3 });
  assert.deepEqual(purchaseCharges(flat, 4), { mc: 80, mcType: "/pcs", netMc: 80, wastage: 0.2, wastageType: "/pcs", wastageGrams: 0.2 });
  const odd = purchaseCharges(flat, 3.333);
  assert.equal(odd.mc, 66.66);
  assert.equal(odd.wastage, 0.167);
});

test("a per-gram MC and a % wastage are copied", () => {
  const c = purchaseCharges({ ...flat, mc_units: "gm", mc_value: "15", wst_type: "%", wastage: "5" }, 6);
  assert.deepEqual(c, { mc: 15, mcType: "/gm", netMc: 90, wastage: 5, wastageType: "%", wastageGrams: 0.3 });
});

test("no line weight: nothing to share", () => {
  const c = purchaseCharges({ ...flat, total_g_wt: "0" }, 6);
  assert.equal(c.mc, 0);
  assert.equal(c.wastage, 0);
});

test("wastage grams and sale MC amounts", () => {
  assert.equal(wastageGrams(5, "%", 6), 0.3);
  assert.equal(wastageGrams(0.1, "/gm", 6), 0.6);
  assert.equal(wastageGrams(0.25, "/pcs", 6), 0.25);
  assert.equal(saleMcAmount(15, "/gm", 6), 90);
  assert.equal(saleMcAmount(40, "/pcs", 6), 40);
  assert.equal(saleMcAmount(10, "%", 6), null);
  assert.equal(chargeText("15", "/gm"), "15.00 /gm");
  assert.equal(chargeText("10", "%"), "10 %");
});

test("ERP-DEV-066: Silver Articles start with Sale Wastage = max(0, 100 − purity − purchase wastage %)", () => {
  assert.deepEqual(defaultSaleWastage("Silver Articles", "70", { wst_type: "%", wastage: "10" }), { wastage: 20, type: "%" });
  assert.deepEqual(defaultSaleWastage("Silver Articles", "92.5", { wst_type: "%", wastage: "10" }), { wastage: 0, type: "%" });
  assert.deepEqual(defaultSaleWastage("Silver Articles", "80", { wst_type: "%", wastage: "0" }), { wastage: 0, type: "%" });
  assert.deepEqual(defaultSaleWastage("Silver Articles", "80", { wst_type: "/gm", wastage: "0.5" }), { wastage: 0, type: "/gm" });
  assert.deepEqual(defaultSaleWastage("Silver Articles", "80", { wst_type: "flat", wastage: "1" }), { wastage: 0, type: "/pcs" });
  assert.deepEqual(defaultSaleWastage("Silver", "80", { wst_type: "%", wastage: "10" }), { wastage: 0, type: "%" });
  assert.deepEqual(defaultSaleWastage("Silver Articles", "85.5", { wst_type: "%", wastage: "4.25" }), { wastage: 10.25, type: "%" });
});
