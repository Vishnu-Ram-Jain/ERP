/** GST Phase 1A: GSTIN rules, the purchase's saved tax and the display rules of Settings → GST. */
import assert from "node:assert/strict";
import test from "node:test";
import { gstinCheckCharacter, gstinProblem, gstinState } from "../src/core/gstin.ts";
import { endedYears, inParts, isOff, nowAndNext, OPTIONS, optionText, period, pct, purposeLabel, silverCodeOptions, toMake } from "../src/features/gst/gstRules.ts";
import {
  keptTaxRates, lineHsnCode, matchingSgst, purchaseTaxOptions, taxAppliesOn, taxRowProblems, type SavedTax, type TaxRow,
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

test("the HSN code of a purchase line is the one of its category", () => {
  const cats = [{ id: 1, hsn_code: "7113" }, { id: 2, hsn_code: "7118" }, { id: 3, hsn_code: "" }];
  const line = (category_id: number | null, saved_hsn = "", saved_category_id: number | null = null) => ({ category_id, saved_hsn, saved_category_id });
  assert.deepEqual([line(1), line(2), line(3), line(null)].map((l) => lineHsnCode(l, false, cats)), ["7113", "7118", "", ""]);
  assert.equal(lineHsnCode(line(1, "7114", 1), false, cats), "7113"); // a draft follows its category
  assert.equal(lineHsnCode(line(1, "7114", 1), true, cats), "7114"); // a posted line keeps its code
  assert.equal(lineHsnCode(line(2, "7114", 1), true, cats), "7118"); // until it is moved to another category
  assert.equal(lineHsnCode(line(1, "", 1), true, cats), "7113");
});

test("periods, rates and uses as shown in Settings → GST", () => {
  assert.deepEqual([period("2026-04-01", "2026-12-31"), period("2026-04-01", null), period(null, "2026-12-31"), period(null, null)],
    ["01-04-2026 to 31-12-2026", "from 01-04-2026", "until 31-12-2026", "always"]);
  assert.deepEqual([pct("1.500"), pct("3.000"), pct(null)], ["1.5%", "3%", "—"]);
  assert.deepEqual([purposeLabel("Sale_Others"), purposeLabel("")], ["Sale, other State", "—"]);
});

test("the settings that are left: no code of Metal Invoices, job work, interest method or note table", () => {
  assert.deepEqual(OPTIONS.filter((o) => !o.legal).map((o) => o.key), ["register", "metal_two_supply", "reverse_charge", "rcm_rent", "rcm_transport", "rcm_advocate", "rcm_security",
    "cash_limit", "match_tolerance", "turnover_band"]);
  assert.deepEqual(OPTIONS.filter((o) => o.under).map((o) => o.under), Array(4).fill("reverse_charge"));
  assert.deepEqual([optionText("reversal_interest", "18"), optionText("register", "on"), optionText("register", "off"), optionText("register", "off@2027-04-10"),
    optionText("cash_limit", "off"), optionText("rcm_rent", "997212@18")], ["18% a year", "On", "Off", "Off", "Off", "On: code 997212, 18%"]);
  assert.deepEqual([undefined, "off", "off@2027-04-10", "on", "10000"].map(isOff), [true, true, true, false, false]);
});

test("the value of today and the one saved for a later day", () => {
  const row = (value: string, valid_from: string, valid_to: string | null) => ({ value, valid_from, valid_to });
  const rows = [row("on", "2027-01-01", null), row("off", "2026-12-01", "2026-12-31")];
  assert.deepEqual([nowAndNext(rows, "2026-12-27").now?.value, nowAndNext(rows, "2026-12-27").next?.value], ["off", "on"]);
  assert.deepEqual([nowAndNext(rows, "2027-01-01").now?.value, nowAndNext(rows, "2027-01-01").next], ["on", undefined]);
  assert.deepEqual(nowAndNext([], "2027-01-01"), { now: undefined, next: undefined });
});

test("missing invoices: a bill somebody explained is not ticked, and the server gets at most 200 at once", () => {
  const b = (sale_id: number, can_make: boolean, explained: string) => ({ sale_id, can_make, explained });
  assert.deepEqual(toMake([b(1, true, ""), b(2, true, "Reported in Zinger"), b(3, false, "")]), [1]);
  assert.deepEqual(inParts(Array.from({ length: 401 }, (_x, i) => i)).map((p) => p.length), [200, 200, 1]);
  assert.deepEqual(inParts([]), []);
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
  assert.deepEqual(Object.fromEntries(OPTIONS.filter((o) => o.legal).map((o) => [o.key, o.legal])), { late_interest: "18", reversal_interest: "18", late_fee_day: "50", late_fee_nil_day: "20",
    late_fee_cap_nil: "500", late_fee_cap_small: "2000", late_fee_cap_medium: "5000", late_fee_cap: "10000" });      // options.LEGAL of the backend
});
