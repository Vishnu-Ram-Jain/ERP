/**
 * Frontend money convention (src/core/money.ts) — must match the backend
 * (app/common/money.py): 2 decimals, nearest paisa, ROUND_HALF_UP.  Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { moneyInput, roundMoney } from "../src/core/money.ts";

test("exact half-paisa values round up (not to even, not down by binary error)", () => {
  assert.equal(roundMoney(0.045), 0.05);      // 3.00 x 1.5% — half-even / toFixed would give 0.04
  assert.equal(roundMoney(14.625), 14.63);    // 975.00 x 1.5%
  assert.equal(roundMoney(10.125), 10.13);    // Piece Rate entered with 3 decimals
  assert.equal(roundMoney(1.005), 1.01);
  assert.equal(roundMoney(162.565), 162.57);
});

test("values below a half round down; whole and 2-dp values are unchanged", () => {
  assert.equal(roundMoney(14.624), 14.62);
  assert.equal(roundMoney(0.044999), 0.04);
  assert.equal(roundMoney(250), 250);
  assert.equal(roundMoney(1000.1), 1000.1);
  assert.equal(roundMoney(0), 0);
});

test("negative amounts (e.g. round-off) round half away from zero, no -0", () => {
  assert.equal(roundMoney(-0.125), -0.13);
  assert.equal(roundMoney(-0.004), 0);
  assert.ok(!Object.is(roundMoney(-0.004), -0));
});

test("Piece line example: 10.125 x 2 = 20.26 once the rate is normalised", () => {
  assert.equal(roundMoney(moneyInput("10.125") * 2), 20.26);
});

test("moneyInput treats empty / invalid input as 0", () => {
  assert.equal(moneyInput(undefined), 0);
  assert.equal(moneyInput(""), 0);
  assert.equal(moneyInput("abc"), 0);
  assert.equal(moneyInput("99.999"), 100);
});
