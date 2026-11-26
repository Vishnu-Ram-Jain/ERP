/**
 * Purchase-rate display rule shared by the inventory list and the asset details page
 * (src/features/inventory/assetDisplay.ts). Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { purchaseRateDisplay } from "../src/features/inventory/assetDisplay.ts";

test("a Piece asset shows its Piece Rate as a per-piece purchase rate", () => {
  assert.deepEqual(
    purchaseRateDisplay({ transaction_type: "piece", pcs_rate: "250.00", purchase_rate: "0.00" }),
    { amount: "250.00", perPiece: true },
  );
});

test("a gm asset keeps its purchase rate, unchanged", () => {
  assert.deepEqual(
    purchaseRateDisplay({ transaction_type: "gm", pcs_rate: "40.00", purchase_rate: "125.50" }),
    { amount: "125.50", perPiece: false },
  );
  assert.deepEqual(
    purchaseRateDisplay({ transaction_type: "gm", pcs_rate: "0.00", purchase_rate: "0.00" }),
    { amount: "0.00", perPiece: false },
  );
});

test("legacy and Non-Tag Entry assets (no Transaction Type) keep the legacy display", () => {
  for (const transaction_type of [null, undefined, ""]) {
    assert.deepEqual(
      purchaseRateDisplay({ transaction_type, pcs_rate: "500.00", purchase_rate: "80.00" }),
      { amount: "80.00", perPiece: false },
    );
  }
  assert.deepEqual(purchaseRateDisplay({ pcs_rate: "500.00", purchase_rate: "80.00" }), { amount: "80.00", perPiece: false });
});

test("only the exact value 'piece' switches to the per-piece display", () => {
  for (const transaction_type of ["Piece", "PIECE", "pieces", "flat", "per piece"]) {
    assert.equal(purchaseRateDisplay({ transaction_type, pcs_rate: "1.00", purchase_rate: "2.00" }).perPiece, false);
  }
});
