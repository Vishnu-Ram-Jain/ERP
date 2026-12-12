/** Purchase Value allocation (Sales Stage 2). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { allocatePurchaseValue, purchaseValueText, salePriceText } from "../src/features/inventory/purchaseValue.ts";

test("the owner's example: 6 g then 4 g of a 10 g line with Sub Total 1,892.20", () => {
  assert.deepEqual(allocatePurchaseValue("1892.20", "10.000", ["6"]), ["1135.32"]);
  assert.deepEqual(allocatePurchaseValue("1892.20", "10.000", ["4"], "6"), ["756.88"]);
  assert.deepEqual(allocatePurchaseValue("1892.20", "10", ["6", "4"]), ["1135.32", "756.88"]);
});

test("rounding is exact to the paisa in tagging order", () => {
  assert.deepEqual(allocatePurchaseValue("100.00", "3", ["1", "1", "1"]), ["33.33", "33.34", "33.33"]);
  assert.deepEqual(allocatePurchaseValue("100.00", "3", ["1"], "1"), ["33.34"]);
});

test("a Piece line is shared by count", () => {
  assert.deepEqual(allocatePurchaseValue("1400.00", 4, [1, 1]), ["350.00", "350.00"]);
});

test("an unknown cost is never 0", () => {
  assert.deepEqual(allocatePurchaseValue("0", "10", ["1"]), [null]);
  assert.deepEqual(allocatePurchaseValue("500", "0", ["1"]), [null]);
  assert.deepEqual(allocatePurchaseValue("500", "10", ["abc"]), [null]);
  assert.equal(purchaseValueText(null), "Not Available");
  assert.equal(salePriceText(null), "Not Set");
  assert.equal(salePriceText("0.00"), "0.00");
});
