/** Phase 3 tagging rules (items 9–11): Sale MC, per-piece classification, Multi-tag. */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  checkMultiTag, classProblem, saleMcProblem, saleMcText, subcategoriesFor, trayProblem, withCategory,
} from "../src/features/inventory/tagRows.ts";

const subs = [
  { id: 1, category: { id: 10 } },
  { id: 2, category: { id: 20 } },
  { id: 3, category: null },
];

test("Sale MC must be more than 0", () => {
  const need = "Sale MC must be more than 0 (it may be 0 only when a Sale Value is set).";
  assert.equal(saleMcProblem(0), need);
  assert.equal(saleMcProblem(-1, null, "Piece 2: "), "Piece 2: Sale MC cannot be negative.");
  assert.equal(saleMcProblem(null), need);
  assert.equal(saleMcProblem(Number.NaN), need);
  // Owner 2026-12-17 (item 6): 0 is allowed when a Sale Value > 0 is set; negative never.
  assert.equal(saleMcProblem(0, 1500), null);
  assert.equal(saleMcProblem(0, "1500.00"), null);
  assert.equal(saleMcProblem(0, 0), need);
  assert.equal(saleMcProblem(-1, 1500), "Sale MC cannot be negative.");
  assert.equal(saleMcProblem(null, 1500, "Piece 1: "), `Piece 1: ${need}`);
  assert.equal(saleMcProblem(0.01), null);
});

test("pieces without a Sale MC show Not Set", () => {
  assert.equal(saleMcText("0.00", "/gm"), "Not Set");
  assert.equal(saleMcText(undefined, "/gm"), "Not Set");
  assert.equal(saleMcText("12.5", "/gm"), "12.50 /gm");
  assert.equal(saleMcText("40", "/pcs"), "40.00 /pcs");
  assert.equal(saleMcText("12", "%"), "12.00 %");   // "%": the percentage is shown as entered
});

test("Subcategories offered are the Category's own and the unassigned ones", () => {
  assert.deepEqual(subcategoriesFor(subs, 10).map((s) => s.id), [1, 3]);
  assert.deepEqual(subcategoriesFor(subs, null), []);
});

test("changing the Category clears a Subcategory that does not belong to it", () => {
  const cls = { category_id: 10, subcategory_id: 1, section_id: 5 };
  assert.deepEqual(withCategory(cls, 20, subs), { category_id: 20, subcategory_id: null, section_id: 5 });
  assert.deepEqual(withCategory({ ...cls, subcategory_id: 3 }, 20, subs), { category_id: 20, subcategory_id: 3, section_id: 5 });
});

test("Category, Subcategory and Section are all required and must match", () => {
  assert.equal(classProblem({ category_id: null, subcategory_id: 1, section_id: 5 }, subs), "Category is required.");
  assert.equal(classProblem({ category_id: 10, subcategory_id: null, section_id: 5 }, subs, "Piece 3: "), "Piece 3: Subcategory is required.");
  assert.equal(classProblem({ category_id: 10, subcategory_id: 1, section_id: null }, subs), "Section is required.");
  assert.match(classProblem({ category_id: 10, subcategory_id: 2, section_id: 5 }, subs) ?? "", /does not belong/);
  assert.equal(classProblem({ category_id: 10, subcategory_id: 1, section_id: 5 }, subs), null);
});

test("Multi-tag expands into one weight per piece within the pending count and weight", () => {
  const ok = checkMultiTag(4, 2.5, 4, "10.000");
  assert.deepEqual(ok, { ok: true, count: 4, weights: ["2.5", "2.5", "2.5", "2.5"] });
  const many = checkMultiTag(5, 1, 4, "10.000");
  assert.ok(!many.ok && /Number of Pieces|Only 4 piece/.test(many.message));
  const heavy = checkMultiTag(4, 2.501, 4, "10.000");
  assert.ok(!heavy.ok && /Cannot tag 10.004 g/.test(heavy.message));
  assert.ok(!checkMultiTag(2, 0, 4, "10").ok);
  assert.ok(!checkMultiTag(2, null, 4, "10").ok);
  assert.ok(!checkMultiTag(1.5, 1, 4, "10").ok);
  assert.ok(!checkMultiTag(0, 1, 4, "10").ok);
});

test("Tray Number: optional, letters and digits, leading zeroes kept (mirror of the server)", () => {
  for (const ok of ["", "007", "T01", "T-1", "RING-01", "A-12", "  B12 ", "a".repeat(30)]) assert.equal(trayProblem(ok), null, ok);
  for (const bad of ["-T1", "T1-", "T--1", "A 1", "0/2", "a".repeat(31)]) assert.match(trayProblem(bad, "Piece 2: ") ?? "", /^Piece 2: Tray Number/, bad);
});
