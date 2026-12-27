/** GST Phase 1A: GSTIN rules, the purchase's saved tax and the display rules of Settings → GST. */
import assert from "node:assert/strict";
import test from "node:test";
import { gstinCheckCharacter, gstinProblem, gstinState } from "../src/core/gstin.ts";
import { endedYears, OPTIONS, optionText, period, pct, purposeLabel, silverCodeOptions } from "../src/features/gst/gstRules.ts";
import {
  keptTaxRates, lineHsnCodes, matchingSgst, purchaseTaxOptions, taxAppliesOn, taxRowProblems, type SavedTax, type TaxRow,
} from "../src/features/purchases/purchaseRules.ts";

test("GSTIN: the last character is checked, as the backend does", () => {
  assert.equal(gstinCheckCharacter("36ABCDE1234F1Z"), "1");
  assert.equal(gstinCheckCharacter("27AAPFU0939F1Z"), "V");
  assert.equal(gstinProblem(" 36abcde1234f1z1 "), null);
  assert.equal(gstinProblem(""), null);
  assert.match(gstinProblem("36ABCDE1234F1Z5")!, /last character/);
  assert.match(gstinProblem("36ABCDE1234F1Z")!, /15-character/);
  assert.equal(gstinProblem("36ABCDE1234F1Z5", "36ABCDE1234F1Z5"), null); // an old value never blocks a save
  assert.equal(gstinState("27AAPFU0939F1ZV"), "27");
  assert.equal(gstinState("27AAPFU0939F1ZX"), null);
});

const row = (id: number, tax_type: string, rate: string, more: Partial<TaxRow> = {}): TaxRow =>
  ({ id, label: `${tax_type} ${rate}`, tax_type, rate, purpose: "Purchase", is_active: true, valid_from: null, valid_to: null, ...more });
const ROWS = [
  row(1, "CGST", "1.5", { valid_to: "2026-12-31" }), row(2, "SGST", "1.5", { valid_to: "2026-12-31" }),
  row(3, "CGST", "2.5", { valid_from: "2027-01-01" }), row(4, "SGST", "2.5", { valid_from: "2027-01-01" }),
  row(5, "CGST", "9", { is_active: false }),
];

test("only the tax rows that apply on the supplier's invoice date can be chosen", () => {
  assert.deepEqual([taxAppliesOn(ROWS[0], "2026-12-31"), taxAppliesOn(ROWS[0], "2027-01-01"), taxAppliesOn(ROWS[4], "2026-12-31")], [true, false, false]);
  assert.deepEqual(purchaseTaxOptions(ROWS, "CGST", null, "2026-12-25").map((t) => t.id), [1]);
  assert.deepEqual(purchaseTaxOptions(ROWS, "CGST", null, "2027-01-01").map((t) => t.id), [3]);
  assert.equal(matchingSgst(ROWS, ROWS[2], "2027-01-01")?.id, 4);
  assert.equal(taxRowProblems("CGST + SGST", ROWS[0], ROWS[1], "2026-12-25").length, 0);
  assert.match(taxRowProblems("CGST + SGST", ROWS[0], ROWS[1], "2027-01-01")[0], /choose another tax/);
  assert.equal(taxRowProblems("CGST + SGST", ROWS[4], ROWS[1], "2027-01-01", true).length, 0); // the purchase keeps its own saved rates
});

test("an amendment calculates with the purchase's saved rates until another tax is chosen", () => {
  const p: SavedTax = { tax_source: "saved", tax_type: "CGST + SGST", tax_detail_id: 1, tax_detail_sgst_id: 2,
    cgst_rate: "1.500", sgst_rate: "1.500", igst_rate: "0.000" };
  const same = { basis: "Whole Purchase", type: "CGST + SGST", mainId: 1, sgstId: 2 };
  assert.deepEqual([...keptTaxRates(p, same)!], [[1, 1.5], [2, 1.5]]);
  assert.equal(keptTaxRates(p, { ...same, mainId: 3, sgstId: 4 }), null);
  assert.equal(keptTaxRates({ ...p, tax_source: "" }, same), null); // posted before the rates were kept: never inferred
  assert.equal(keptTaxRates({ ...p, cgst_rate: null }, same), null);
  assert.equal(keptTaxRates(null, same), null);
  const igst = { ...p, tax_type: "IGST", tax_detail_id: 9, tax_detail_sgst_id: null, cgst_rate: "0", sgst_rate: "0", igst_rate: "3.000" };
  assert.deepEqual([...keptTaxRates(igst, { basis: "Whole Purchase", type: "IGST", mainId: 9, sgstId: null })!], [[9, 3]]);
  const none = { ...p, tax_type: "", tax_detail_id: null, tax_detail_sgst_id: null };
  assert.equal(keptTaxRates(none, { basis: "", type: "", mainId: null, sgstId: null })?.size, 0);
});

test("a purchase line may use its product type's codes or its category's own code", () => {
  const codes = [
    { id: 1, is_active: true, product_type: { id: 12 } }, { id: 2, is_active: false, product_type: { id: 12 } },
    { id: 3, is_active: true, product_type: { id: 8 } }, { id: 4, is_active: true, product_type: null },
  ];
  const ids = (cat: number | null, held: number | null) => lineHsnCodes(codes, 12, cat, held).map((c) => c.id);
  assert.deepEqual(ids(null, null), [1]);
  assert.deepEqual(ids(3, null), [1, 3]);
  assert.deepEqual(ids(null, 2), [1, 2]); // a code the line already has stays listed
});

test("periods, rates and uses as shown in Settings → GST", () => {
  assert.deepEqual([period("2026-04-01", "2026-12-31"), period("2026-04-01", null), period(null, "2026-12-31"), period(null, null)],
    ["01-04-2026 to 31-12-2026", "from 01-04-2026", "until 31-12-2026", "always"]);
  assert.deepEqual([pct("1.500"), pct("3.000"), pct(null)], ["1.5%", "3%", "—"]);
  assert.deepEqual([purposeLabel("Sale_Others"), purposeLabel("")], ["Sale, other State", "—"]);
});

test("interest and note table are settings a professional confirms (GST Phase 2)", () => {
  assert.equal(optionText("interest_method", "b"), "Method B: on the part really used, from its use");
  assert.equal(optionText("note_table", "4b2"), "4(B)(2): given back, may come again");
  assert.equal(optionText("reversal_interest", "18"), "18% a year");
  assert.equal(optionText("register", "on"), "On");
});

test("silver to a dealer: the two codes with their descriptions", () => {
  assert.deepEqual(silverCodeOptions([{ code: "7106", description: "Silver bars" }, { code: "7112", description: "" }]),
    [{ value: "7106", label: "7106 – Silver bars" }, { value: "7112", label: "7112" }]);
  assert.deepEqual(silverCodeOptions(undefined), []);
});

test("the turnover group of a year: only years that have ended can be chosen", () => {
  assert.deepEqual(endedYears("2027-04-01", 2), [{ value: "2627", label: "2026-27" }, { value: "2526", label: "2025-26" }]);
  assert.deepEqual(endedYears("2027-03-31", 1), [{ value: "2526", label: "2025-26" }]);
  assert.equal(optionText("turnover_band", "2627@medium"), "2026-27: above ₹1.5 crore, up to ₹5 crore");
  assert.deepEqual([optionText("late_fee_cap_small", "2000"), optionText("late_fee_cap", "10000"), optionText("late_fee_day", "50")], ["₹2,000", "₹10,000", "₹50 a day"]);
});

test("a late return follows the law until another amount is saved; the turnover group is never assumed", () => {
  assert.deepEqual(Object.fromEntries(OPTIONS.filter((o) => o.legal).map((o) => [o.key, o.legal])), { late_interest: "18", late_fee_day: "50", late_fee_nil_day: "20",
    late_fee_cap_nil: "500", late_fee_cap_small: "2000", late_fee_cap_medium: "5000", late_fee_cap: "10000" });      // options.LEGAL of the backend
});
