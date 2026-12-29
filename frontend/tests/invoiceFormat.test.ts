/** Invoice formats (owner 2026-12-24): the A4 layouts' rules. Mirrors backend tests/test_invoice_formats.py.
 *  Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import type { Invoice, PrintSettings } from "../src/features/sales/invoiceTypes.ts";
import {
  clampMm, documentDescription, gapPt, GAP_LINES, LINE_PT, pageBodyMm, pageCss, parseTerms, placeOfSupply, registeredSeller,
  sheetMode, silverRateLine, PHYSICAL_LIMITS,
} from "../src/features/sales/invoiceFormat.ts";
import { pagesNeeded, type FlowUnit } from "../src/features/sales/invoicePaging.ts";
import { CELL, repairCell, totalRows } from "../src/features/sales/invoiceParts.ts";
import { SAMPLE_INVOICE } from "../src/features/sales/invoiceSample.ts";

const physical = { letterhead: true, top_mm: 45, bottom_mm: 30, left_mm: 12, right_mm: 12 };
const settings = (letterhead: boolean) => ({ physical: { ...physical, letterhead } }) as unknown as PrintSettings;
const inv = (over: Partial<Invoice> = {}): Invoice => ({ ...SAMPLE_INVOICE, ...over });

test("the copy decides the layout: digital always branded; physical by the letterhead setting", () => {
  assert.equal(sheetMode("digital", settings(true)), "digital");
  assert.equal(sheetMode("digital", settings(false)), "digital");
  assert.equal(sheetMode("physical", settings(true)), "letterhead");
  assert.equal(sheetMode("physical", settings(false)), "plain");
});

test("the letterhead page keeps the configured space free on every page (the @page margin), A4 only", () => {
  const css = pageCss("letterhead", { ...physical, top_mm: 50, bottom_mm: 28, left_mm: 10, right_mm: 14 });
  assert.match(css, /size: A4 portrait; margin: 50mm 14mm 28mm 10mm;/);
  assert.match(css, /@top-right \{ content: "Page " counter\(page\) " of " counter\(pages\)/);
  assert.match(pageCss("plain", physical), /size: A4 portrait; margin: 10mm 12mm 12mm 12mm;/);
  assert.match(pageCss("digital", physical), /size: A4 portrait; margin: 0 0 7mm 0;/);
  for (const mode of ["letterhead", "plain", "digital"] as const) assert.doesNotMatch(pageCss(mode, physical), /A5/);
});

test("millimetre settings are whole numbers within their limits", () => {
  const [lo, hi, def] = PHYSICAL_LIMITS.top_mm;
  assert.equal(clampMm(45.6, lo, hi, def), 46);
  assert.equal(clampMm(500, lo, hi, def), 120);
  assert.equal(clampMm(-3, lo, hi, def), 0);
  assert.equal(clampMm(null, lo, hi, def), 0);
  assert.equal(clampMm(Number.NaN, lo, hi, def), 45);
  assert.equal(clampMm(2, ...PHYSICAL_LIMITS.left_mm), 5);
});

test("the description under the title follows the transaction: a sale with old silver, a repair, a plain sale", () => {
  assert.equal(documentDescription(inv()), "Sales and Purchase");
  assert.equal(documentDescription(inv({ exchange: [] })), "");
  assert.equal(documentDescription(inv({ lines: [], exchange: [], repair_charge: "500.00" })), "Repair Service");
});

test("place of supply is the bill's own: the buyer's state and supply type, never an assumed delivery", () => {
  assert.equal(placeOfSupply(inv()), "Telangana (Intra-state supply)");
  assert.equal(placeOfSupply(inv({ supply: "inter", buyer: { ...SAMPLE_INVOICE.buyer, state: "Karnataka" } })), "Karnataka (Inter-state supply)");
  assert.equal(placeOfSupply(inv({ buyer: { ...SAMPLE_INVOICE.buyer, state: "" } })), "Intra-state supply");
});

test("the Terms text becomes bold numbered headings and bullets; wrapped wording joins its bullet", () => {
  const lines = parseTerms("1. Product Authenticity\n• All silver jewellery sold is genuine.\n• Any claims must be supported\n  within 7 days of purchase.\n\n2) Pricing\n- Prices are exclusive of taxes.\nThank you.");
  assert.deepEqual(lines, [
    { kind: "heading", text: "1. Product Authenticity" },
    { kind: "bullet", text: "All silver jewellery sold is genuine." },
    { kind: "bullet", text: "Any claims must be supported within 7 days of purchase." },
    { kind: "heading", text: "2) Pricing" },
    { kind: "bullet", text: "Prices are exclusive of taxes." },
    { kind: "text", text: "Thank you." },
  ]);
  assert.deepEqual(parseTerms(""), []);
  assert.deepEqual(parseTerms("   \n\n"), []);
});

test("the letterhead's seven Terms parse into seven headings, wording unchanged", () => {
  const standard = "1. Product Authenticity\n• All silver jewellery sold is of genuine silver, with purity details mentioned on the invoice.\n2. Pricing and Payment\n• Prices are exclusive of taxes (as applicable and mentioned on the invoice).";
  const parsed = parseTerms(standard);
  assert.equal(parsed.filter((l) => l.kind === "heading").length, 2);
  assert.equal(parsed[1].text, "All silver jewellery sold is of genuine silver, with purity details mentioned on the invoice.");
  assert.equal(parsed[3].text, "Prices are exclusive of taxes (as applicable and mentioned on the invoice).");
});

test("the gaps are whole empty lines, the same in every format", () => {
  assert.deepEqual(GAP_LINES, { aboveTitle: 1, belowTitle: 2, aboveItems: 2, aboveOldSilver: 2 });
  assert.equal(LINE_PT, 13);
  assert.equal(gapPt("aboveTitle"), "13pt");
  assert.equal(gapPt("aboveOldSilver"), "26pt");
});

test("the invoice's page height ends above the reserved footer of each format and follows the letterhead margins", () => {
  assert.equal(pageBodyMm("letterhead", physical), 222);
  assert.equal(pageBodyMm("letterhead", { ...physical, top_mm: 50, bottom_mm: 35 }), 212);
  assert.equal(pageBodyMm("plain", physical), 275);
  assert.equal(pageBodyMm("digital", physical), 254);
});

test("the closing block goes on the last page: under the items when it fits, else on the next page, never split", () => {
  const rows = (n: number): FlowUnit[] => [{ gap: 0, height: 50 }, ...Array.from({ length: n }, () => ({ gap: 0, height: 7, head: 8 }))];
  assert.equal(pagesNeeded(rows(1), 60, 220), 1);
  assert.equal(pagesNeeded(rows(15), 60, 220), 1); // 50 + 105 + 60 = 215
  assert.equal(pagesNeeded(rows(16), 60, 220), 2); // 222: the whole block moves
  assert.equal(pagesNeeded(rows(24), 60, 220), 2); // 218 of items fill page 1
  assert.equal(pagesNeeded(rows(45), 60, 220), 2); // page 2: heading 8 + 21 rows = 155, and 60 fits
  assert.equal(pagesNeeded(rows(46), 60, 220), 3); // page 2: heading 8 + 22 rows = 162, no room for 60
});

test("gaps count towards the page, are dropped at a page's start, and a part taller than a page is spread", () => {
  assert.equal(pagesNeeded([{ gap: 0, height: 100 }, { gap: 21, height: 100 }], 0, 220), 2);
  assert.equal(pagesNeeded([{ gap: 0, height: 100 }, { gap: 21, height: 100 }], 120, 220), 2);
  assert.equal(pagesNeeded([{ gap: 0, height: 500 }], 50, 220), 3);
  assert.equal(pagesNeeded([], 60, 220), 1);
});

test("the silver rate prints as one line, the bill's own rate, also on a revised bill, and not at all when switched off", () => {
  const l = SAMPLE_INVOICE.lines[0];
  // ERP-DEV-070: an item added by a later edit has its own saved rate; the invoice still shows the bill's one rate.
  const revised = inv({ revised_on: "2026-12-24", lines: [{ ...l, serial: 1, silver_rate: "185.00" }, { ...l, serial: 2, silver_rate: "160.00" }] });
  for (const b of [inv(), revised]) {
    assert.equal(silverRateLine(b, { silver_rate: true }), "Silver rate: ₹185.00/g");
    assert.equal(silverRateLine(b, {}), "Silver rate: ₹185.00/g"); // settings saved before the option
    assert.equal(silverRateLine(b, { silver_rate: false }), null);
  }
  assert.equal(silverRateLine(inv({ silver_rate: null }), { silver_rate: true }), null); // fixed-price items only
});

test("totals keep the bill's order and saved figures; no figure is computed", () => {
  const rows = totalRows(inv(), { payment_breakdown: true });
  assert.deepEqual(rows.map((r) => r.label), [
    "Subtotal", "Less: Discount", "Taxable Value", "CGST @ 1.5%", "SGST @ 1.5%", "Bill Total", "Less: Old silver",
    "Net Payable", "Paid", "Balance Due"]);
  assert.deepEqual(rows.map((r) => r.value), ["1668.12", "33.36", "1634.76", "24.52", "24.52", "1683.80", "1406.00", "277.80", "200.00", "77.80"]);
  const coupon = totalRows(inv({ line_discount: "50.00" }), { payment_breakdown: false }, "SM-ABCD");
  assert.ok(coupon.some((r) => r.label.includes("SM-ABCD")) && !coupon.some((r) => r.label === "Paid"));
  const inter = totalRows(inv({ supply: "inter", igst_rate: "3.000", igst: "49.04" }), { payment_breakdown: false });
  assert.deepEqual(inter.filter((r) => /GST/.test(r.label)).map((r) => [r.label, r.value]), [["IGST @ 3%", "49.04"]]);
  const order = totalRows(inv({ order_advance: "100.00", order_no: "O1", scheme_paid: "50.00", scheme_ref: "D1 / C1" }), { payment_breakdown: true });
  assert.deepEqual(order.slice(7, 10).map((r) => r.label), ["Net Payable", "Less: Advance (Order O1)", "Less: Chit (D1 / C1)"]);
});

test("the Qty column shows the saved piece count; a repair line leaves it empty", () => {
  assert.equal(CELL.pcs(SAMPLE_INVOICE.lines[0]), "1");
  assert.equal(repairCell("pcs", inv({ repair_charge: "500.00" }), true), "");
  assert.equal(repairCell("amount", inv({ repair_charge: "500.00" }), true), "500.00");
});

test("the registered trade name prints beside the GSTIN with the address of the branch, once; an older bill prints as before", () => {
  const seller = { name: "Silver House", address: "Shop 1\nManikonda", gstin: "36ABCDE1234F1Z1", state_code: "36",
    trade_name: "Silver House Registered", registered_address: "Shop 1\nManikonda, Telangana - 500089" };
  const name = "Silver House Registered", registered = "Shop 1, Manikonda, Telangana - 500089";
  // Saved before 2026-12-29, or by a branch without an own address: the registered address, as always.
  for (const mode of ["letterhead", "plain", "digital"] as const) {
    assert.deepEqual(registeredSeller(seller, mode), [name, registered]);
    assert.deepEqual(registeredSeller({ ...seller, issued_from: "" }, mode), [name, registered]);
  }
  // A branch with its own address: only that one, and on the plain copy only in the heading.
  const branch = { ...seller, address: "5 Lake Road, Hyderabad - 500032", issued_from: "5 Lake Road, Hyderabad - 500032" };
  assert.deepEqual(registeredSeller(branch, "letterhead"), [name, "5 Lake Road, Hyderabad - 500032"]);
  assert.deepEqual(registeredSeller(branch, "digital"), [name, "5 Lake Road, Hyderabad - 500032"]);
  assert.deepEqual(registeredSeller(branch, "plain"), [name]);
  assert.equal(registeredSeller({ name: "Silver House", address: "Shop 1", gstin: "" }, "plain"), null);
  assert.equal(registeredSeller({ ...seller, trade_name: "", registered_address: "" }, "plain"), null);
});

test("a repair line prints the service code saved on the bill", () => {
  assert.equal(repairCell("hsn", inv({ repair_charge: "500.00", repair_code: "9987" }), true), "9987");
  assert.equal(repairCell("hsn", inv({ repair_charge: "500.00" }), true), ""); // a bill saved before the code was kept
});
