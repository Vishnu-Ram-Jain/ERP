/**
 * Typed Purity (owner 2026-12-22, item 5): matched to the active purity of the product type.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { matchPurity, normalisePurity, purityText } from "../src/features/products/purityMatch.ts";

const SILVER = 12, ARTICLES = 8;
const rows = [
  { id: 1, value: "92.500", label: "92.5", is_active: true, product_type: { id: SILVER } },
  { id: 2, value: "92.50", label: "92.5", is_active: true, product_type: { id: ARTICLES } },
  { id: 3, value: "80", label: "80", is_active: false, product_type: { id: SILVER } },
];

test("92.5 and 92.50 are the same purity", () => {
  assert.equal(normalisePurity("92.50"), "92.5");
  assert.equal(normalisePurity("100.0"), "100");
  assert.equal(normalisePurity(".5"), "0.5");
  assert.equal(normalisePurity("9x"), null);
  const m = matchPurity(rows, SILVER, "92.50");
  assert.ok(m && "row" in m && m.row.id === 1);
});

test("never the same percentage of another product type", () => {
  const m = matchPurity(rows, ARTICLES, "92.5");
  assert.ok(m && "row" in m && m.row.id === 2);
  const none = matchPurity(rows.filter((r) => r.id !== 2), ARTICLES, "92.5");
  assert.ok(none && "error" in none && none.error.includes("not set up"));
});

test("an inactive purity is refused, except the record's own existing one", () => {
  const m = matchPurity(rows, SILVER, "80");
  assert.ok(m && "error" in m);
  const kept = matchPurity(rows, SILVER, "80", 3);
  assert.ok(kept && "row" in kept && kept.row.id === 3);
  assert.equal(purityText(rows, 3), "80");
});

test("nothing typed / no product type / not a number", () => {
  assert.equal(matchPurity(rows, SILVER, " "), null);
  const t = matchPurity(rows, null, "92.5");
  assert.ok(t && "error" in t && t.error.includes("Category"));
  const x = matchPurity(rows, SILVER, "abc");
  assert.ok(x && "error" in x && x.error.includes("number"));
});
