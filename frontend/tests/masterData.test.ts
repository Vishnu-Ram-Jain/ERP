/** A new ERP without product master data (src/features/products/masterData.ts).  Run with:  npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import { firstEntry, silverTypes } from "../src/features/products/masterData.ts";

test("an empty list says where its first entry is made; a loading or filled one says nothing", () => {
  assert.equal(firstEntry([], "Category"), "None yet. Add the first one under Products > Master Data > Category.");
  assert.equal(firstEntry(undefined, "Category"), undefined);
  assert.equal(firstEntry([{ id: 1 }], "Category"), undefined);
});

test("a purity belongs to a silver product type, whatever the shop calls it", () => {
  const named = (...labels: string[]) => labels.map((label) => ({ label }));
  assert.deepEqual(silverTypes(named("Gold", "Silver", "SILVER COINS", "Silver Articles")).map((t) => t.label), ["Silver", "SILVER COINS", "Silver Articles"]);
  assert.deepEqual(silverTypes(named("Jewellery", "Coins")).map((t) => t.label), ["Jewellery", "Coins"]);
  assert.deepEqual(silverTypes([]), []);
});
