/**
 * Non-Tag Entry Purchase Value and default Sale Wastage (owner 2026-12-22, item 9) — the
 * same figures as the server (backend tests/test_inventory_costing.py).
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { nonTagCost, nonTagPieceProblems, nonTagSaleWastage, perPiece } from "../src/features/inventory/nonTagCost.ts";

const base = { gross: 10, purity: 92.5, wastage: 3, rate: 95, pcs: 1 };

test("the owner's example: 9.550 g, Rs 907.25 + Rs 200.00 = Rs 1,107.25", () => {
  const c = nonTagCost({ ...base, mc: 20, mcType: "/gm" });
  assert.deepEqual([c.netWt, c.chargeableWt, c.metalValue, c.mcAmount, c.purchaseValue], [10, 9.55, 907.25, 200, 1107.25]);
});

test("MC by type: /pcs x pieces, % of the Metal Value (to the paisa)", () => {
  const p = nonTagCost({ ...base, pcs: 3, mc: 20, mcType: "/pcs" });
  assert.deepEqual([p.mcAmount, p.purchaseValue, p.perPiece], [60, 967.25, 322.42]);
  assert.equal(nonTagCost({ ...base, mc: 10, mcType: "%" }).mcAmount, 90.73);
});

test("chargeable weight rounds 3 dp half up (as the server)", () => {
  assert.equal(nonTagCost({ ...base, gross: 4.5, wastage: 0, mc: 0, mcType: "/gm" }).chargeableWt, 4.163);
});

test("default Sale Wastage = 100 - (Purity + Wastage); none above 100 % (no negative, no silent 0)", () => {
  assert.equal(nonTagSaleWastage(92.5, 3), 4.5);
  assert.equal(nonTagSaleWastage(92.5, 7.5), 0);
  assert.equal(nonTagSaleWastage(92.5, 10), null);
});

// Piece Rate (owner 2026-12-24): the server's charges.non_tag_piece_errors and piece_rate_of
// (backend tests/test_non_tag_piece_rate.py).
test("piece rate: the per-piece figure rounds, the totals never do", () => {
  assert.equal(perPiece(450, 1), 450);
  assert.equal(perPiece(1000, 4), 250);
  assert.equal(perPiece(1000, 3), 333.33);
  assert.equal(perPiece(100.01, 7), 14.29);
  assert.equal(perPiece(1000, 0), 1000);           // never divided by 0
});

test("piece rate: Purchase Value and Sale Value > 0, Pcs >= 1", () => {
  assert.deepEqual(nonTagPieceProblems({ purchaseValue: 450, saleValue: 700, pcs: 1 }), {});
  const bad = nonTagPieceProblems({ purchaseValue: 0, saleValue: null, pcs: 0 });
  assert.deepEqual(Object.keys(bad).sort(), ["pcs", "purchase_value", "sale_price"]);
  assert.match(bad.purchase_value, /greater than 0/);
  assert.deepEqual(Object.keys(nonTagPieceProblems({ purchaseValue: -5, saleValue: "", pcs: 2 })).sort(), ["purchase_value", "sale_price"]);
});
