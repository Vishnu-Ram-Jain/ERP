/**
 * Purchase-rate display rule shared by the inventory list, the asset details page and
 * the printed asset sheet (src/features/inventory/assetDisplay.ts). INV-015,
 * owner-confirmed 2026-12-01. Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { EXCHANGE, HIDDEN, dealerLabel, purchaseRateDisplay, purchaseRateText } from "../src/features/inventory/assetDisplay.ts";

test("a Piece asset shows its Piece Rate per piece", () => {
  const p = { transaction_type: "piece", purchase_item_id: 11, pcs_rate: "250.00", purchase_rate: "0.00" };
  assert.deepEqual(purchaseRateDisplay(p), { amount: "250.00", unit: "piece" });
  assert.equal(purchaseRateText(p), "₹250.00 / piece");
});

test("a gm asset shows its purchase line's Rate/Grm per gram of pure weight", () => {
  const p = { transaction_type: "gm", purchase_item_id: 12, pcs_rate: "40.00", purchase_rate: "800.00" };
  assert.deepEqual(purchaseRateDisplay(p), { amount: "800.00", unit: "g_pure" });
  assert.equal(purchaseRateText(p), "₹800.00 / g (pure)");
  assert.equal(purchaseRateText({ ...p, purchase_rate: "1250.5" }), "₹1,250.50 / g (pure)");
});

test("a legacy-line asset (no Transaction Type, tagged from a purchase line) is treated as gm", () => {
  for (const transaction_type of [null, undefined, ""]) {
    const p = { transaction_type, purchase_item_id: 13, pcs_rate: "500.00", purchase_rate: "700.00" };
    assert.equal(purchaseRateText(p), "₹700.00 / g (pure)");
  }
});

test("a Non-Tag entry keeps its own Purchase Rate with no unit, in each view's format", () => {
  for (const purchase_item_id of [null, undefined]) {
    const p = { transaction_type: null, purchase_item_id, pcs_rate: "500.00", purchase_rate: "125.5" };
    assert.deepEqual(purchaseRateDisplay(p), { amount: "125.5", unit: null });
    assert.equal(purchaseRateText(p), "125.50");
    assert.equal(purchaseRateText(p, (v) => Number(v).toFixed(2)), "125.50");
  }
  assert.equal(purchaseRateText({ pcs_rate: "0", purchase_rate: "1500" }, (v) => Number(v).toFixed(2)), "1500.00");
});

test("the list and the details show the same text for Piece and gm assets", () => {
  const listFormat = (v: string) => Number(v).toFixed(2);
  const detailsFormat = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2 });
  for (const p of [
    { transaction_type: "piece", purchase_item_id: 1, pcs_rate: "1250.00", purchase_rate: "0.00" },
    { transaction_type: "gm", purchase_item_id: 2, pcs_rate: "0.00", purchase_rate: "820.00" },
  ]) assert.equal(purchaseRateText(p, listFormat), purchaseRateText(p, detailsFormat));
});

test("only the exact value 'piece' selects the per-piece rate", () => {
  for (const transaction_type of ["Piece", "PIECE", "pieces", "flat", "per piece"]) {
    assert.equal(purchaseRateDisplay({ transaction_type, purchase_item_id: 5, pcs_rate: "1.00", purchase_rate: "2.00" }).unit, "g_pure");
  }
});

test("a piece retagged from old silver shows Exchange in place of a dealer (owner 2026-12-20)", () => {
  assert.equal(dealerLabel({ dealer: { name: "Kaldan" }, old_silver_line_id: null }), "Kaldan");
  assert.equal(dealerLabel({ dealer: null, old_silver_line_id: 7 }), EXCHANGE);
  assert.equal(EXCHANGE, "Exchange");
  assert.equal(dealerLabel({ dealer: null, old_silver_line_id: null }), "");   // Non-Tag entry without a dealer
});

// Owner 2026-12-24: a Piece item's Purchase Piece Price is its cost; the server sends null without sale:view_cost.
test("a hidden Piece price shows as Hidden, never as 0", () => {
  for (const purchase_item_id of [7, null]) {
    const p = { transaction_type: "piece", purchase_item_id, pcs_rate: null, purchase_rate: "0.00" };
    assert.equal(purchaseRateDisplay(p).amount, null);
    assert.equal(purchaseRateText(p), HIDDEN);
  }
});
