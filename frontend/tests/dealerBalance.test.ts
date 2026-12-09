/** Dealer Current Balance display (ERP-DEV-011). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { balanceColor, balanceText } from "../src/features/dealers/balance.ts";

test("value balances show Cr / Dr with Indian grouping; zero has neither", () => {
  assert.equal(balanceText("105000.5", "value"), "₹1,05,000.50 Cr");
  assert.equal(balanceText("-1200.4", "value"), "₹1,200.40 Dr");
  assert.equal(balanceText("0.00", "value"), "₹0.00");
  assert.equal(balanceText("-0.001", "value"), "₹0.00");          // rounds to zero: no Dr
  assert.equal(balanceText(null, "value"), "₹0.00");
});

test("metal balances keep 3 decimals in grams", () => {
  assert.equal(balanceText("9.25", "metal"), "9.250 gm Cr");
  assert.equal(balanceText("-100.5", "metal"), "100.500 gm Dr");
  assert.equal(balanceText("0", "metal"), "0.000 gm");
});

test("balance colour follows the sign", () => {
  assert.equal(balanceColor("1"), "#b45309");
  assert.equal(balanceColor("-1"), "#047857");
  assert.equal(balanceColor("0"), undefined);
});
