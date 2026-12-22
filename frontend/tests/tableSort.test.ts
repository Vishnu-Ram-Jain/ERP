/**
 * Header-click sorting for every table (owner 2026-12-20). Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { compareValues, displaySortValue, rawSortValue, sortRows, textOf } from "../src/core/tableSort.ts";

test("money, weights, balances and dates shown as text compare as numbers and dates", () => {
  assert.equal(displaySortValue("₹1,23,456.50"), 123456.5);
  assert.equal(displaySortValue("1.250 g"), 1.25);
  assert.equal(displaySortValue("₹500.00 Dr"), -500);
  assert.equal(displaySortValue("₹500.00 Cr"), 500);
  assert.equal(displaySortValue("-2.125 g"), -2.125);
  assert.equal(displaySortValue("12 pcs"), 12);
  assert.equal(displaySortValue("05-03-2026"), "2026-03-05T00:00:00");
  assert.equal(displaySortValue("05-03-2026 02:15 pm"), "2026-03-05T14:15:00");
  assert.equal(displaySortValue("—"), null);
  assert.equal(displaySortValue("Sree Mayuri"), "Sree Mayuri");
});

test("numbers sort numerically, text naturally, empty cells last in both directions", () => {
  const rows = ["10.50", "9", null, "100", ""];
  assert.deepEqual(sortRows(rows, (v) => v, "asc"), ["9", "10.50", "100", null, ""]);
  assert.deepEqual(sortRows(rows, (v) => v, "desc"), ["100", "10.50", "9", null, ""]);
  assert.deepEqual(sortRows(["PR10", "pr2", "PR1"], (v) => v, "asc"), ["PR1", "pr2", "PR10"]);
  assert.ok(compareValues(false, true) < 0);
  assert.ok(compareValues("2026-01-02", "2025-12-31") > 0);
});

test("equal values keep their order", () => {
  const rows = [{ k: 1, id: "a" }, { k: 0, id: "b" }, { k: 1, id: "c" }];
  assert.deepEqual(sortRows(rows, (r) => r.k, "desc").map((r) => r.id), ["a", "c", "b"]);
});

test("the text of a rendered cell and raw field values", () => {
  const el = (children: unknown) => ({ props: { children } });
  assert.equal(textOf(el([el("₹"), "1,000.00", el(el(" Cr"))])), "₹ 1,000.00  Cr");
  assert.equal(textOf(null), "");
  assert.equal(rawSortValue({ id: 3, label: "Silver" }), "Silver");
  assert.equal(rawSortValue("  "), null);
  assert.equal(rawSortValue(4), 4);
});
