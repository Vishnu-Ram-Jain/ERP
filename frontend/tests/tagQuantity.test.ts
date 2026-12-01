/**
 * "Pieces to tag" validation of a Piece line (src/features/inventory/tagQuantity.ts).
 * The entry is never clamped or rounded: invalid input is reported, nothing is sent.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { checkTagQuantity } from "../src/features/inventory/tagQuantity.ts";

test("valid quantities: 1, a middle value and exactly the pending quantity", () => {
  assert.deepEqual(checkTagQuantity(1, 4), { ok: true, quantity: 1 });
  assert.deepEqual(checkTagQuantity(2, 4), { ok: true, quantity: 2 });
  assert.deepEqual(checkTagQuantity(4, 4), { ok: true, quantity: 4 });
});

test("zero is rejected (never turned into 1)", () => {
  const r = checkTagQuantity(0, 4);
  assert.equal(r.ok, false);
  assert.ok(!r.ok && /at least 1/.test(r.message) && /1 to 4/.test(r.message));
});

test("negative quantities are rejected", () => {
  for (const q of [-1, -4, -0.5]) assert.equal(checkTagQuantity(q, 4).ok, false);
});

test("fractional quantities are rejected (never rounded)", () => {
  for (const q of [1.5, 0.5, 3.999, 2.0000001]) {
    const r = checkTagQuantity(q, 4);
    assert.ok(!r.ok && /whole number/.test(r.message), `q=${q}`);
  }
});

test("more than pending is rejected (never clamped to pending)", () => {
  for (const q of [5, 9, 1000]) {
    const r = checkTagQuantity(q, 4);
    assert.ok(!r.ok && /Only 4 piece\(s\) are pending/.test(r.message), `q=${q}`);
  }
});

test("empty or non-numeric input is rejected", () => {
  for (const q of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
    assert.equal(checkTagQuantity(q as number | null | undefined, 4).ok, false);
  }
});

test("nothing can be tagged when nothing is pending", () => {
  const r = checkTagQuantity(1, 0);
  assert.ok(!r.ok && /No pieces are pending/.test(r.message));
});
