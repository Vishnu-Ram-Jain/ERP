/** Purchase Return settlement rules (owner-approved 2026-12-16). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { formatMg, formatPaise } from "../src/features/dealerTransactions/settlementRules.ts";
import {
  blockFigures, itemDefaultAmount, itemMetal, methodLabel, methodProblem, share, untaggedProblem,
} from "../src/features/purchaseReturns/returnRules.ts";

const owner = { weighted: true, gross_wt: "20", pure_wt: "18.5", mc_amount: "200", purchase_value: "1865" };
const piece = { weighted: false, gross_wt: "0", pure_wt: "0", mc_amount: "0", purchase_value: "1000" };

test("the owner's method examples: gross 20, pure 18.5, MC 200, Purchase Value 1,865", () => {
  const f = (m: "gross" | "pure" | "value" | "metal_value", b: "gross" | "pure" | null = null) =>
    [formatMg(itemMetal(owner, m, b)), formatPaise(itemDefaultAmount(owner, m))];
  assert.deepEqual(f("gross"), ["20.000", "0.00"]);
  assert.deepEqual(f("pure"), ["18.500", "0.00"]);
  assert.deepEqual(f("value"), ["0.000", "1865.00"]);
  assert.deepEqual(f("metal_value", "gross"), ["20.000", "200.00"]);
  assert.deepEqual(f("metal_value", "pure"), ["18.500", "200.00"]);
  assert.equal(methodLabel("metal_value", "pure"), "Pure Weight + Value");
  assert.equal(methodLabel("value"), "Value");
});

test("weightless items: no Gross / Pure; Metal + Value takes their Purchase Value, no MC twice", () => {
  assert.match(methodProblem([owner, piece], "gross", null)!, /priced per piece/);
  assert.match(methodProblem([owner, piece], "pure", null)!, /priced per piece/);
  assert.match(methodProblem([owner, piece], "metal_value", null)!, /choose Gross Weight or Pure Weight/);
  assert.equal(methodProblem([owner, piece], "metal_value", "gross"), null);
  const b = blockFigures([owner, piece], "metal_value", "pure", "", "");
  assert.equal(formatPaise(b.defaultAmount), "1200.00");
  assert.equal(formatMg(b.metal), "18.500");
  assert.deepEqual(b.shares.map(formatPaise), ["200.00", "1000.00"]);
});

test("share matches the backend: exact, half up, remainder to the largest (first of equals)", () => {
  assert.deepEqual(share(10000, [1, 1, 1]), [3334, 3333, 3333]);
  assert.equal(share(100001, [97500, 5000, 0]).reduce((a, b) => a + b, 0), 100001);
  assert.deepEqual(share(1000, [0, 0]), [500, 500]);
  assert.deepEqual(share(0, [5, 7]), [0, 0]);
  assert.deepEqual(share(1, [1, 3]), [0, 1]);
  assert.deepEqual(share(99_999_999_99, [99_999_999_99, 1]), [99_999_999_98, 1]);   // no float overflow
});

test("agreed amount: default, reason when different, never on Gross / Pure", () => {
  const base = blockFigures([owner], "value", null, "", "");
  assert.equal(formatPaise(base.settleAmount), "1865.00");
  assert.equal(base.amountProblem, null);
  const changed = blockFigures([owner], "value", null, "1800", "");
  assert.match(changed.amountProblem!, /differs from the default 1865.00/);
  assert.equal(blockFigures([owner], "value", null, "1800", "Agreed with dealer").amountProblem, null);
  assert.match(blockFigures([owner], "pure", null, "10", "").amountProblem!, /metal only/);
  assert.equal(blockFigures([owner], "pure", null, "", "").settleAmount, 0);
  assert.match(blockFigures([owner], "value", null, "abc", "").amountProblem!, /valid agreed amount/);
  const none = { ...piece, purchase_value: null };
  assert.match(blockFigures([none], "value", null, "", "").amountProblem!, /Nothing to settle/);
});

test("untagged limits mirror the backend (D7)", () => {
  const line = { line_no: 1, weighted: true, pending_qty: 2, pending_g_wt: "6.000" };
  assert.match(untaggedProblem(line, 3, "6")!, /only 2 untagged piece/);
  assert.match(untaggedProblem(line, 1, "6.5")!, /only 6.000 g/);
  assert.match(untaggedProblem(line, 2, "5")!, /with no piece/);
  assert.match(untaggedProblem(line, 1, "6")!, /with no weight/);
  assert.match(untaggedProblem(line, 1, "")!, /enter the gross weight/);
  assert.equal(untaggedProblem(line, 1, "3"), null);
  assert.equal(untaggedProblem(line, 2, "6"), null);
  const pieces = { line_no: 2, weighted: false, pending_qty: 4, pending_g_wt: "0" };
  assert.equal(untaggedProblem(pieces, 2, ""), null);
  assert.match(untaggedProblem(pieces, 2, "1")!, /only the quantity/);
  assert.match(untaggedProblem(pieces, 0, "")!, /at least 1/);
});
