/**
 * Non-Tag Entry rules (src/features/inventory/nonTagValidation.ts), mirroring the
 * backend's validate_non_tag_entry.  Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { grossWtError, lessWtError, nonTagErrors, serverFieldErrors } from "../src/features/inventory/nonTagValidation.ts";

const valid = { product_type_id: 12, category_id: 9, subcategory_id: 5, purity_id: 3, section_id: 8, gross_wt: 4.5, sale_mc: 12 };

test("a complete entry is valid; Dealer and Product Label are optional", () => {
  assert.deepEqual(nonTagErrors(valid), {});
  assert.deepEqual(nonTagErrors({ ...valid, dealer_id: undefined, product_label_id: null, less_wt: 0.5 }), {});
});

test("every mandatory field is reported when missing", () => {
  for (const f of ["product_type_id", "category_id", "subcategory_id", "purity_id", "section_id"]) {
    const e = nonTagErrors({ ...valid, [f]: undefined });
    assert.deepEqual(Object.keys(e), [f]);
    assert.match(e[f], /is required/);
  }
  const all = nonTagErrors({});
  assert.deepEqual(Object.keys(all).sort(),
    ["category_id", "gross_wt", "product_type_id", "purity_id", "sale_mc", "section_id", "subcategory_id"]);
});

test("Sale MC is required and greater than zero on a direct entry (Phase 3)", () => {
  for (const v of [undefined, null, "", 0, -1, "abc"]) {
    assert.deepEqual(Object.keys(nonTagErrors({ ...valid, sale_mc: v })), ["sale_mc"], `sale_mc=${String(v)}`);
  }
  assert.deepEqual(nonTagErrors({ ...valid, sale_mc: 0.01 }), {});
  // Owner 2026-12-17 (item 6): Sale MC 0 with a Sale Value > 0; never negative.
  assert.deepEqual(nonTagErrors({ ...valid, sale_mc: 0, sale_price: 1500 }), {});
  assert.deepEqual(Object.keys(nonTagErrors({ ...valid, sale_mc: -1, sale_price: 1500 })), ["sale_mc"]);
  assert.deepEqual(Object.keys(nonTagErrors({ ...valid, sale_mc: 0, sale_price: 0 })), ["sale_mc"]);
});

test("Gross Wt must be present and greater than zero", () => {
  for (const g of [undefined, null, 0, -1, -0.001, Number.NaN]) assert.ok(grossWtError(g), `gross=${g}`);
  assert.equal(grossWtError(0.001), null);
});

test("Net Wt rules: Less Wt not negative and not above Gross Wt", () => {
  assert.equal(lessWtError(undefined, 5), null);
  assert.equal(lessWtError(0, 5), null);
  assert.equal(lessWtError(5, 5), null);          // Net Wt 0 is allowed
  assert.match(lessWtError(-1, 5) ?? "", /negative/);
  assert.match(lessWtError(5.001, 5) ?? "", /more than Gross Wt/);
});

test("server field errors are read from the 422 envelope", () => {
  const err = { response: { status: 422, data: { code: "validation_error", message: "x", details: { field_errors: { category_id: "Category is required." } } } } };
  assert.deepEqual(serverFieldErrors(err), { category_id: "Category is required." });
  assert.deepEqual(serverFieldErrors({ response: { status: 500, data: "oops" } }), {});
  assert.deepEqual(serverFieldErrors(null), {});
});
