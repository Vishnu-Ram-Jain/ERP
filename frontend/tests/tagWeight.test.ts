/**
 * GM-012 pre-check of the gm tagging dialog (src/features/inventory/tagWeight.ts).
 * It mirrors the server: pieces rounded to 3 decimals as stored (half to even), summed,
 * compared with the line's Pending G.Wt; zero tolerance. Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkTagWeight, formatGrams, toMilligrams, weightRefusalMessage } from "../src/features/inventory/tagWeight.ts";

test("owner example: 12.000 g purchased, 7.500 g tagged, 5.000 g attempted -> refused", () => {
  assert.deepEqual(checkTagWeight([5], "4.500"), {
    ok: false, attempted: "5.000", available: "4.500",
    message: "Cannot tag 5.000 g. Only 4.500 g is available for tagging against this purchase.",
  });
});

test("exactly the available weight is accepted; one milligram more is refused", () => {
  assert.deepEqual(checkTagWeight([4.5], "4.500"), { ok: true, attemptedMg: 4500 });
  assert.deepEqual(checkTagWeight(["2.000", "2.500"], "4.500"), { ok: true, attemptedMg: 4500 });
  const over = checkTagWeight([4.501], "4.500");
  assert.equal(over.ok, false);
  assert.equal(!over.ok && over.message, weightRefusalMessage("4.501", "4.500"));
});

test("several pieces are summed", () => {
  assert.deepEqual(checkTagWeight([2, 2], "4.500"), { ok: true, attemptedMg: 4000 });
  const r = checkTagWeight([2.5, 2.5], "4.500");
  assert.equal(r.ok, false);
  assert.equal(!r.ok && r.attempted, "5.000");
});

test("pieces count with their stored 3-decimal weight (half to even, like the server)", () => {
  assert.equal(toMilligrams("4.5004"), 4500);
  assert.equal(toMilligrams("4.5006"), 4501);
  assert.equal(toMilligrams("4.5005"), 4500);   // half -> even
  assert.equal(toMilligrams("4.5015"), 4502);   // half -> even
  assert.equal(toMilligrams("4.50051"), 4501);  // more than half
  assert.equal(toMilligrams(4.5004), 4500);
  assert.equal(toMilligrams(4.50050001), 4501);  // numbers: the digits the request sends
  assert.equal(toMilligrams(1e-7), 0);
  assert.equal(toMilligrams("12"), 12000);
  assert.equal(toMilligrams(".5"), 500);
  assert.equal(checkTagWeight([4.5004], "4.500").ok, true);
  assert.equal(checkTagWeight([4.5006], "4.500").ok, false);
});

test("a full line (or an older over-tagged one) has nothing available", () => {
  assert.equal(checkTagWeight([0.001], "0.000").ok, false);
  const r = checkTagWeight([1], "-1.000");
  assert.equal(!r.ok && r.available, "0.000");
});

test("unreadable values never count as available weight", () => {
  for (const v of ["", "abc", null, undefined, NaN, Infinity]) assert.equal(toMilligrams(v), null);
  assert.equal(checkTagWeight([1], "abc").ok, false);
});

test("grams are formatted to 3 decimals", () => {
  assert.equal(formatGrams(4500), "4.500");
  assert.equal(formatGrams(12), "0.012");
  assert.equal(formatGrams(0), "0.000");
  assert.equal(formatGrams(-1000), "-1.000");
});
