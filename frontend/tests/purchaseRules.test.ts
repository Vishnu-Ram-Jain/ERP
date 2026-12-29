/**
 * Purchase header rules (src/features/purchases/purchaseRules.ts): the Cash and Carry
 * credit rule and split payments, the required line fields (Category / Subcategory / Section), the withdrawn Txn Adjust Types and the settlement rules (mirror of the
 * backend service._compute_settlement / lifecycle.settlement_problems). Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  basisIsWhole, gstBasisProblems,
  calculationPurity, isPurityCorrection,
  ADJUST_BY_TXN, CASH_AND_CARRY, LEGACY_ADJUST_TYPES, SETTLEMENT, TAX_COMPONENTS, adjustTypeOptions, chargeWeight,
  CREDIT_PAYMENT_MODE_NOTE, PAYMENT_MODES, availableModes, creditDateFor, creditDaysFor, creditFields, crDr, defaultPaymentAmount, initialPayments,
  invoiceTotal, isAdjustTypeAllowed, matchingSgst, netAfterSilver, paymentBalance, paymentEntryProblems, paymentProblems, paymentSummary,
  paymentsApply, paymentsPayload, type PaymentRow,
  commonRatePerGram, purchaseTaxOptions, ratePerGramProblems, roundOffProblems, roundWeight, roundWeightHalfEven, settle,
  settlementProblems, taxComplete, taxRowProblems, tdsProblems,
  SUBCATEGORY_MASTER, keepSubcategory, lineClassificationProblems, mismatchedSubcategory, missingLineFields,
  subcategoriesFor, type ClassifiedLine,
  type NonMetalTotals, type SettlementInput, type SettlementLine, type TaxRow, type TaxSelection,
} from "../src/features/purchases/purchaseRules.ts";

const WITHDRAWN = ["Pure Wt With Mc&Tax", "Pure Wt Mc Add.ch & Tax"];

// ------------------------------------------------------------------ Cash and Carry
test("Cash and Carry disables Cr.Days and Credit Date: 0 days, Credit Date = Transaction Date", () => {
  assert.deepEqual(creditFields(CASH_AND_CARRY, 0, "2026-12-01", "2026-12-01"),
    { disabled: true, crDays: 0, creditDate: "2026-12-01" });
});

test("stale credit values never reach a Cash and Carry purchase", () => {
  assert.deepEqual(creditFields(CASH_AND_CARRY, 45, "2027-01-15", "2026-12-03"),
    { disabled: true, crDays: 0, creditDate: "2026-12-03" });
  assert.deepEqual(creditFields(CASH_AND_CARRY, 45, "2027-01-15", null),
    { disabled: true, crDays: 0, creditDate: null });
});

test("ERP-DEV-065: Credit Date = Transaction Date + Credit Days, and back, in calendar days", () => {
  assert.equal(creditDateFor("2026-12-12", 30), "2027-01-11");
  assert.equal(creditDateFor("2026-12-12", 0), "2026-12-12");
  assert.equal(creditDateFor("2027-02-27", 2), "2027-03-01");
  assert.equal(creditDateFor("2026-12-12", 2.7), "2026-12-14");   // whole days only
  assert.equal(creditDaysFor("2026-12-12", "2027-01-11"), 30);
  assert.equal(creditDaysFor("2026-03-28", "2026-03-30"), 2);     // no daylight-saving hour drift
  assert.equal(creditDaysFor("2026-12-12", "2026-12-10"), 0);     // never negative
});

test("Credit keeps the entered values editable", () => {
  assert.deepEqual(creditFields("Credit", 30, "2027-01-01", "2026-12-01"),
    { disabled: false, crDays: 30, creditDate: "2027-01-01" });
});

// ------------------------------------------------------------------ Cash and Carry: split payments
const P = (mode: string | null, amount: number | null, reference = ""): PaymentRow => ({ mode, amount, reference });

test("payments apply to Cash and Carry only; Credit has no Payment Mode (ERP-DEV-007/008)", () => {
  assert.equal(paymentsApply(CASH_AND_CARRY), true);
  assert.equal(paymentsApply("Credit"), false);
  assert.deepEqual([...PAYMENT_MODES], ["Cash", "Bank Transfer", "UPI", "Cheque"]);
  assert.equal((PAYMENT_MODES as readonly string[]).includes("Credit"), false);   // "Credit" is never a Payment Mode
  assert.match(CREDIT_PAYMENT_MODE_NOTE, /^Not applicable/);
  assert.deepEqual(paymentProblems("Credit", 1000, []), []);
  assert.deepEqual(paymentsPayload("Credit", [P("Cash", 1000)]), []);
});

test("Total Paid, Remaining and Overpaid are rounded to the paisa", () => {
  assert.deepEqual(paymentBalance(15000, [P("Cash", 5000), P("UPI", 10000)]),
    { net: 15000, paid: 15000, remaining: 0, overpaid: 0 });
  assert.deepEqual(paymentBalance(1000, [P("Cash", 400.005)]), { net: 1000, paid: 400.01, remaining: 599.99, overpaid: 0 });
  assert.deepEqual(paymentBalance(1000, [P("Cash", 0.1), P("UPI", 0.2), P("Cheque", 1000)]),
    { net: 1000, paid: 1000.3, remaining: 0, overpaid: 0.3 });
  assert.deepEqual(paymentBalance(1000, [P(null, null)]), { net: 1000, paid: 0, remaining: 1000, overpaid: 0 });
});

test("posting needs the payments to equal Net Payable exactly (backend payment_problems)", () => {
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 15000, [P("Cash", 5000), P("UPI", 10000)]), []);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 15000, [P("Cash", 5000)]),
    ["Payments total 5000.00 but Net Payable is 15000.00: 10000.00 still to be paid"]);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 1000, [P("Cash", 400), P("UPI", 600.01)]),
    ["Payments total 1000.01 but Net Payable is 1000.00: 0.01 overpaid"]);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 1000, []),
    ["Payments total 0.00 but Net Payable is 1000.00: 1000.00 still to be paid"]);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 1000, [P("Cash", 1000), P("UPI", 0)]),
    ["Payment 2 (UPI): amount must be greater than 0"]);
});

test("Net Payable 0 needs no payment rows; a negative one is refused", () => {
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 0, []), []);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, 0, [P("Cash", 10)]),
    ["No payments are needed: Net Payable is 0.00. Remove the payment rows"]);
  assert.deepEqual(paymentProblems(CASH_AND_CARRY, -5, [P("Cash", 10)]), ["Net Payable (-5.00) cannot be negative"]);
});

test("Cash and Carry with silver as two sales: Net Payable is the invoice less the Metal Invoice, both with GST", () => {
  // Dealer 12,000 + 360 GST; silver 10,000 + 300 GST (owner's example, 2026-12-26). The Txn Adjust Type does not matter.
  const line = { pure: 100, subTotal: 12000, charges: 2000, pieceValue: 0, ratePerGram: 100, transactionType: "gm" } as SettlementLine;
  for (const adjustType of ["Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Bill Value With Tax"]) {
    const s = settle({ lines: [line], adjustType, taxBasis: "Whole Purchase", taxRates: [1.5, 1.5], tcs: 0, roundOff: 0, tds: 0 });
    assert.equal(invoiceTotal(s), 12360);
  }
  assert.deepEqual(netAfterSilver(12360, 10300), { net: 2060, dealerOwes: 0 });
  assert.deepEqual(netAfterSilver(12360, 6180), { net: 6180, dealerOwes: 0 });
  assert.deepEqual(netAfterSilver(12360, 0), { net: 12360, dealerOwes: 0 });
  // Worth more than the invoice: nothing to pay, the dealer owes the rest.
  assert.deepEqual(netAfterSilver(12360, 13390), { net: 0, dealerOwes: 1030 });
  assert.deepEqual(netAfterSilver(12360, 12360), { net: 0, dealerOwes: 0 });
  assert.equal(netAfterSilver(-5, 0).net, -5);                         // refused by paymentProblems, as before
  // TCS adds to the dealer's invoice, Round Off and TDS come off it.
  assert.equal(invoiceTotal({ grossValue: 12000, taxAmount: 360, tcs: 12, roundOff: 0.5, tds: 24 }), 12347.5);
});

test("a mode can be used once: each row offers its own mode and the unused ones", () => {
  const rows = [P("Cash", 5000), P("UPI", 10000), P(null, null)];
  assert.deepEqual(availableModes(rows, 0), ["Cash", "Bank Transfer", "Cheque"]);
  assert.deepEqual(availableModes(rows, 2), ["Bank Transfer", "Cheque"]);
  assert.deepEqual(paymentEntryProblems([P("UPI", 1), P("UPI", 2)]), ["UPI is listed twice: each payment mode can be used once"]);
  assert.deepEqual(paymentEntryProblems([P("Credit", 1)]), ["Payment 1: 'Credit' is not a Cash and Carry payment mode"]);
  assert.deepEqual(paymentEntryProblems([P("Cash", 1), P(null, 5)]), ["Payment 2: choose a payment mode"]);
  assert.deepEqual(paymentEntryProblems([P("Cash", 1), P(null, null), P(null, 0)]), []);
});

test("choosing a mode defaults its amount to what the other rows leave unpaid", () => {
  const rows = [P("Cash", 5000), P("UPI", null)];
  assert.equal(defaultPaymentAmount(15000, rows, 1), 10000);
  assert.equal(defaultPaymentAmount(15000, [P("Cash", 15000), P(null, null)], 1), 0);
  assert.equal(defaultPaymentAmount(15000, [P("Cash", 16000), P(null, null)], 1), 0);   // overpaid: never negative
  assert.equal(defaultPaymentAmount(1000, [P(null, null)], 0), 1000);
});

test("Payment Mode summary and the payload sent to the API", () => {
  assert.equal(paymentSummary([]), "");
  assert.equal(paymentSummary([P("UPI", 1000)]), "UPI");
  assert.equal(paymentSummary([P("Cash", 400), P("UPI", 600)]), "Split");
  assert.deepEqual(paymentsPayload(CASH_AND_CARRY, [P("Cash", 400.005, " CASH-1 "), P(null, null), P("UPI", 599.99)]), [
    { mode: "Cash", amount: "400.01", reference: "CASH-1" }, { mode: "UPI", amount: "599.99", reference: "" }]);
});

test("a saved purchase opens with its payments, or its recorded single mode pre-filled", () => {
  assert.deepEqual(initialPayments([{ mode: "UPI", amount: "600.00", reference: "U-1" }], null, 600),
    [{ mode: "UPI", amount: 600, reference: "U-1" }]);
  assert.deepEqual(initialPayments([], "Bank Transfer", 1500), [{ mode: "Bank Transfer", amount: 1500, reference: "" }]);
  assert.deepEqual(initialPayments([], "Credit", 1500), []);          // must be entered again
  assert.deepEqual(initialPayments([], "", 1500), []);
  assert.deepEqual(initialPayments([], "Cash", 0), []);               // nothing to pay
});

test("switching Credit -> Cash and Carry -> Credit brings the typed values back", () => {
  const typed = { crDays: 15, creditDate: "2026-12-16" };
  const cash = creditFields(CASH_AND_CARRY, typed.crDays, typed.creditDate, "2026-12-01");
  assert.equal(cash.disabled, true);
  assert.equal(cash.crDays, 0);
  const back = creditFields("Credit", typed.crDays, typed.creditDate, "2026-12-01");
  assert.deepEqual(back, { disabled: false, ...typed });
});

test("only the exact Business Model 'Cash and Carry' disables the credit fields", () => {
  for (const bm of ["Credit", "cash and carry", "Cash", ""]) {
    assert.equal(creditFields(bm, 5, "2026-12-06", "2026-12-01").disabled, false);
  }
});

// ------------------------------------------------------------------ Received Metal Details: required line fields
// Master data: Category 1 BAR SILVER has Subcategory 10; Category 2 SILVER COIN has 20; Category 3 LINKS has none.
const CATS = [{ id: 1, name: "BAR SILVER" }, { id: 2, name: "SILVER COIN" }, { id: 3, name: "LINKS" }];
const SUBS = [{ id: 10, name: "Bar Silver", category: { id: 1 } }, { id: 20, name: "Coin 10g", category: { id: 2 } }];
const line = (o: Partial<ClassifiedLine> = {}): ClassifiedLine =>
  ({ category_id: 1, subcategory_id: 10, section_id: 5, locked: [], ...o });

test("a complete line has no problems; each missing field is reported per row", () => {
  assert.deepEqual(lineClassificationProblems([line()], SUBS, CATS), []);
  assert.deepEqual(missingLineFields(line({ category_id: null, subcategory_id: null, section_id: null })),
    ["category_id", "subcategory_id", "section_id"]);
  assert.deepEqual(lineClassificationProblems([line(), line({ subcategory_id: null }), line({ section_id: null })], SUBS, CATS),
    ["Row 2: Subcategory is required", "Row 3: Section is required"]);
});

test("several incomplete lines: every row and every missing field is listed", () => {
  assert.deepEqual(lineClassificationProblems(
    [line({ category_id: null, subcategory_id: null }), line(), line({ subcategory_id: null, section_id: null })], SUBS, CATS),
    ["Row 1: Category is required", "Row 1: Subcategory is required",
     "Row 3: Subcategory is required", "Row 3: Section is required"]);
});

test("a Category with no subcategories says where to add one (nothing is created)", () => {
  assert.deepEqual(lineClassificationProblems([line({ category_id: 3, subcategory_id: null })], SUBS, CATS),
    [`Row 1: Subcategory is required (Category 'LINKS' has no subcategories: add one under ${SUBCATEGORY_MASTER})`]);
  assert.equal(SUBCATEGORY_MASTER, "Products > Master Data > Subcategory");
});

test("a Subcategory of another Category is refused", () => {
  assert.deepEqual(lineClassificationProblems([line({ category_id: 2, subcategory_id: 10 })], SUBS, CATS),
    ["Row 1: Subcategory 'Bar Silver' does not belong to the selected Category"]);
  assert.equal(mismatchedSubcategory(line({ category_id: 1, subcategory_id: 10 }), SUBS), null);
});

test("changing the Category keeps only a Subcategory that belongs to it", () => {
  assert.equal(keepSubcategory(SUBS, 10, 1), 10);
  assert.equal(keepSubcategory(SUBS, 10, 2), null);
  assert.equal(keepSubcategory(SUBS, null, 2), null);
  // A subcategory tied to no Category fits every Category (the backend accepts it).
  const withFree = [...SUBS, { id: 30, name: "Assorted", category: null }];
  assert.equal(keepSubcategory(withFree, 30, 2), 30);
  assert.deepEqual(subcategoriesFor(withFree, 3).map((s) => s.id), [30]);
  assert.deepEqual(subcategoriesFor(SUBS, null).map((s) => s.id), [10, 20]);
});

test("historical tagged line: a missing locked Category/Subcategory is exempt, Section is not", () => {
  const tagged = ["category_id", "purity", "subcategory_id", "transaction_type"];
  assert.deepEqual(missingLineFields(line({ subcategory_id: null, locked: tagged })), []);
  assert.deepEqual(missingLineFields(line({ category_id: null, subcategory_id: null, locked: tagged })), []);
  assert.deepEqual(lineClassificationProblems([line({ subcategory_id: null, section_id: null, locked: tagged })], SUBS, CATS),
    ["Row 1: Section is required"]);
  // A locked pair is never reported as mismatched (it cannot be changed).
  assert.equal(mismatchedSubcategory(line({ category_id: 2, subcategory_id: 10, locked: tagged }), SUBS), null);
  // The same gaps on an untagged (editable) line are reported.
  assert.deepEqual(missingLineFields(line({ subcategory_id: null })), ["subcategory_id"]);
});

// ------------------------------------------------------------------ withdrawn adjust types
test("the two withdrawn types are not offered for a new purchase", () => {
  for (const t of ["Metal", "Value"]) {
    const values = adjustTypeOptions(t).map((o) => o.value);
    for (const w of WITHDRAWN) assert.equal(values.includes(w), false, `${w} offered for ${t}`);
  }
  assert.deepEqual([...ADJUST_BY_TXN.Metal],
    ["Pure Wt", "Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt", "Bill Value", "Bill Value With Tax"]);
  assert.deepEqual([...LEGACY_ADJUST_TYPES.Metal], WITHDRAWN);
});

test("a purchase that already holds a withdrawn type still shows it, marked", () => {
  for (const w of WITHDRAWN) {
    const opts = adjustTypeOptions("Metal", w);
    const held = opts.find((o) => o.value === w);
    assert.ok(held, `${w} not listed for the purchase that holds it`);
    assert.equal(held!.label, `${w} (no longer offered)`);
    assert.equal(opts.length, ADJUST_BY_TXN.Metal.length + 1);
  }
  assert.equal(adjustTypeOptions("Metal", "Pure Wt").length, ADJUST_BY_TXN.Metal.length);  // nothing extra
});

test("a withdrawn type can be kept, never newly chosen", () => {
  const w = WITHDRAWN[0];
  assert.equal(isAdjustTypeAllowed("Metal", w, w), true);            // kept unchanged
  assert.equal(isAdjustTypeAllowed("Metal", w, "Pure Wt"), false);   // newly chosen
  assert.equal(isAdjustTypeAllowed("Metal", w, null), false);        // new purchase
  assert.equal(isAdjustTypeAllowed("Value", w, w), false);           // not under Value
  assert.equal(isAdjustTypeAllowed("Metal", "Pure Wt", null), true);
  assert.equal(isAdjustTypeAllowed("Metal", "", null), true);
});

test("Direct Receipt In Value is withdrawn from Value; only Bill Value and Bill Value With Tax remain", () => {
  assert.deepEqual([...ADJUST_BY_TXN.Value], ["Bill Value", "Bill Value With Tax"]);
  assert.equal(adjustTypeOptions("Value").some((o) => o.value === "Direct Receipt In Value"), false);
  assert.deepEqual([...LEGACY_ADJUST_TYPES.Value], ["Direct Receipt In Value"]);
  // a historical purchase holding it still displays it, marked
  assert.equal(adjustTypeOptions("Value", "Direct Receipt In Value").at(-1)!.label, "Direct Receipt In Value (no longer offered)");
  assert.equal(isAdjustTypeAllowed("Value", "Direct Receipt In Value", null), false);
  assert.equal(SETTLEMENT["Direct Receipt In Value"], undefined);  // never posts under the new rules
});

// ------------------------------------------------------------------ settlement rules
// A gm line: Pure Wt 92.500, Rate/Grm 161, charges 400 (MC 300 + Misc 100).
const GM: SettlementLine = { transactionType: "gm", pure: 92.5, subTotal: 15292.5, charges: 400, pieceValue: 0, ratePerGram: 161 };
// A Piece line: Piece Value 1200 (Piece Rate x Pcs). It is not a charge.
const PIECE: SettlementLine = { transactionType: "piece", pure: 0, subTotal: 1200, charges: 0, pieceValue: 1200, ratePerGram: 0 };
const input = (adjustType: string, lines: SettlementLine[], extra: Partial<SettlementInput> = {}): SettlementInput =>
  ({ adjustType, lines, taxBasis: "", taxRates: [], tcs: 0, roundOff: 0, tds: 0, ...extra });
const NO_TAX: TaxSelection = { basis: "", type: "", mainId: null, sgstId: null };
const IGST3: TaxSelection = { basis: "Whole Purchase", type: "IGST", mainId: 1, sgstId: null };
const MC = (s: { otherCharges: number; pieceValue: number }): NonMetalTotals =>
  ({ mcAmt: s.otherCharges, pieceValue: s.pieceValue, misc: 0, stone: 0 });

test("Summary concepts stay separate: metal value, other charges, gross value", () => {
  const s = settle(input("Bill Value", [GM]));
  assert.equal(s.metalValue, 14892.5);   // 15292.50 - 400
  assert.equal(s.otherCharges, 400);
  assert.equal(s.grossValue, 15292.5);
});

test("each Txn Adjust Type settles metal / money per the mapping table", () => {
  const cases: [string, number, number][] = [
    ["Pure Wt", 92.5, 0],                         // metal only
    ["Pure Wt With Mc(Value)", 92.5, 400],         // pure + charges in money
    ["Pure Wt With Charges As Wt", 94.984, 0],     // pure + 400/161 = 2.484
    ["Bill Value", 0, 15292.5],                    // full value in money
    ["Bill Value With Tax", 0, 15292.5],           // + tax (none selected here)
  ];
  for (const [adj, pure, cost] of cases) {
    const s = settle(input(adj, [GM]));
    assert.equal(s.settlePure, pure, adj);
    assert.equal(s.totalCost, cost, adj);
  }
});

test("Charges as Wt: 400 / 161 = 2.484 g, per line at that line's own rate, then summed", () => {
  assert.equal(chargeWeight(400, 161), 2.484);
  const other: SettlementLine = { transactionType: "gm", pure: 10, subTotal: 1750, charges: 50, pieceValue: 0, ratePerGram: 170 };
  const s = settle(input("Pure Wt With Charges As Wt", [GM, other]));
  assert.deepEqual(s.lineChargesWt, [2.484, 0.294]);   // 50/170 = 0.29411…
  assert.equal(s.chargesWt, 2.778);                     // summed, not 450 / average rate
  assert.equal(s.settlePure, 105.278);
  assert.equal(s.totalCost, 0);
});

test("charge weight is 3 dp ROUND_HALF_UP", () => {
  assert.equal(chargeWeight(1, 2000), 0.001);   // 0.0005 -> 0.001
  assert.equal(chargeWeight(5, 2000), 0.003);   // 0.0025 -> 0.003
  assert.equal(chargeWeight(3, 2000), 0.002);   // 0.0015 -> 0.002
  assert.equal(roundWeight(2.4845), 2.485);
  assert.equal(chargeWeight(0, 161), 0);
  assert.equal(chargeWeight(400, 0), 0);
});

test("Charges as Wt refuses Piece lines and a gm line without Rate/Grm", () => {
  const zeroRate = { ...GM, ratePerGram: 0 };
  const s = settle(input("Pure Wt With Charges As Wt", [GM, PIECE, zeroRate]));
  const p = settlementProblems("Pure Wt With Charges As Wt", [GM, PIECE, zeroRate], s, NO_TAX, MC(s));
  assert.ok(p.some((x) => x.includes("cannot include Piece lines (line 2)")), p.join("|"));
  // A missing Rate/Grm is now reported for every weight line by ratePerGramProblems (ERP-DEV-009).
  assert.ok(ratePerGramProblems([GM, PIECE, zeroRate]).some((x) => x.startsWith("Line 3: Rate/Grm is required")));
});

test("Rate/Grm is required on every weight line; Piece lines are exempt (ERP-DEV-009)", () => {
  assert.deepEqual(ratePerGramProblems([GM, PIECE]), []);
  assert.deepEqual(ratePerGramProblems([PIECE]), []);
  assert.deepEqual(ratePerGramProblems([{ ...GM, ratePerGram: 0 }, PIECE]),
    ["Line 1: Rate/Grm is required on a weight line (enter a value greater than 0)."]);
  // a legacy (null) line is weight-based too
  assert.match(ratePerGramProblems([{ ...GM, transactionType: null, ratePerGram: 0 }])[0], /^Line 1: Rate\/Grm is required/);
});

test("all weight lines share one Rate/Grm, the purchase's Metal Rate (ERP-DEV-010)", () => {
  assert.deepEqual(ratePerGramProblems([GM, PIECE, { ...GM, ratePerGram: 161.0 }]), []);
  assert.deepEqual(ratePerGramProblems([GM, PIECE, { ...GM, ratePerGram: 161.01 }]),
    ["All weight lines must have the same Rate/Grm (line 1 161.00, line 3 161.01): enter one Rate/Grm for the purchase, or record lines at another rate in a separate purchase."]);
  // a missing rate is reported once, not also as a different rate
  assert.equal(ratePerGramProblems([GM, { ...GM, ratePerGram: 0 }]).length, 1);
  assert.equal(commonRatePerGram([GM, PIECE, GM]), 161);
  assert.equal(commonRatePerGram([PIECE]), null);
  assert.equal(commonRatePerGram([GM, { ...GM, ratePerGram: 170 }]), null);
});

test("Tax on Whole Purchase vs Tax Only on Other Charges", () => {
  const whole = settle(input("Bill Value With Tax", [GM], { taxBasis: "Whole Purchase", taxRates: [3] }));
  assert.equal(whole.taxBase, 15292.5);
  assert.equal(whole.taxAmount, 458.78);         // 458.775 half-up
  assert.equal(whole.monetary, 15751.28);
  const charges = settle(input("Pure Wt With Mc(Value)", [GM], { taxBasis: "Other Charges Only", taxRates: [3] }));
  assert.equal(charges.taxBase, 400);
  assert.equal(charges.taxAmount, 12);
  assert.equal(charges.monetary, 412);
});

test("CGST + SGST: each component rounded separately, tax calculated once", () => {
  const line: SettlementLine = { transactionType: "gm", pure: 0, subTotal: 1975, charges: 1975, pieceValue: 0, ratePerGram: 0 };
  const s = settle(input("Bill Value With Tax", [line], { taxBasis: "Whole Purchase", taxRates: [1.5, 1.5] }));
  assert.deepEqual(s.taxLines, [29.63, 29.63]);  // 29.625 each, half-up
  assert.equal(s.taxAmount, 59.26);
  assert.deepEqual([...TAX_COMPONENTS["CGST + SGST"]], ["CGST", "SGST"]);
  assert.equal(taxComplete({ basis: "Whole Purchase", type: "CGST + SGST", mainId: 2, sgstId: null }), false);
  assert.equal(taxComplete({ basis: "Whole Purchase", type: "CGST + SGST", mainId: 2, sgstId: 3 }), true);
  assert.equal(taxComplete({ ...IGST3, basis: "" }), false);
});

test("Charges as Wt: header tax stays money, it is not converted to weight", () => {
  const s = settle(input("Pure Wt With Charges As Wt", [GM], { taxBasis: "Other Charges Only", taxRates: [3] }));
  assert.equal(s.settlePure, 94.984);
  assert.equal(s.taxAmount, 12);
  assert.equal(s.monetary, 12);
});

test("Net Payable = Total Cost + Tax + TCS - Round Off - TDS (no double counting)", () => {
  const s = settle(input("Pure Wt With Mc(Value)", [GM], { taxBasis: "Other Charges Only", taxRates: [3], tcs: 5, roundOff: 0.25, tds: 10 }));
  assert.equal(s.totalCost, 400);
  assert.equal(s.monetary, 416.75);   // 400 + 12 + 5 - 0.25 (Round Off is deducted)
  assert.equal(s.netPayable, 406.75);
  assert.equal(s.grossValue, 15292.5); // gross is reported, not added in
});

test("Round Off is deducted: 15000.43 - 0.43 = 15000.00 (ERP-DEV-005)", () => {
  const piece: SettlementLine = { ...PIECE, pieceValue: 15000.43, subTotal: 15000.43 };
  const s = settle(input("Bill Value", [piece], { roundOff: 0.43 }));
  assert.equal(s.monetary, 15000);
  assert.equal(s.netPayable, 15000);
});

test("Round Off rule: 0 or more; a held negative value is kept; never a negative settlement", () => {
  const s = { monetary: 100, hasMonetary: true };
  assert.deepEqual(roundOffProblems(0, 0, s), []);
  assert.deepEqual(roundOffProblems(0.43, 0, s), []);
  assert.match(roundOffProblems(-0.43, 0, s)[0], /^Round Off cannot be negative \(-0.43\): it is deducted/);
  assert.match(roundOffProblems(-0.01, 0, s)[0], /cannot be negative/);
  // a negative value left by the sign conversion of an older purchase is kept while unchanged
  assert.deepEqual(roundOffProblems(-0.5, -0.5, s), []);
  assert.match(roundOffProblems(-0.4, -0.5, s)[0], /cannot be negative/);
  assert.deepEqual(roundOffProblems(10.01, 0, { monetary: -0.01, hasMonetary: true }),
    ["The monetary settlement cannot be negative: Round Off is more than Total Cost + Tax + TCS."]);
  assert.deepEqual(roundOffProblems(0, 0, { monetary: 0, hasMonetary: false }), []);
});

test("Round Off is only enabled with a monetary settlement", () => {
  assert.equal(settle(input("Pure Wt", [{ ...GM, charges: 0, subTotal: 14892.5 }])).hasMonetary, false);
  assert.equal(settle(input("Pure Wt With Charges As Wt", [GM])).hasMonetary, false);
  assert.equal(settle(input("Pure Wt With Mc(Value)", [GM])).hasMonetary, true);
  assert.equal(settle(input("Pure Wt", [GM], { tcs: 1 })).hasMonetary, true);
  // Round Off alone does not make a settlement monetary
  assert.equal(settle(input("Pure Wt", [{ ...GM, charges: 0 }], { roundOff: 0.5 })).hasMonetary, false);
});

test("posting problems: blank type, Pure Wt with charges, Bill Value tax rules, incomplete tax", () => {
  const s = settle(input("Pure Wt", [GM]));
  assert.deepEqual(settlementProblems("", [GM], s, NO_TAX, MC(s)), ["Choose a Txn Adjust Type before posting."]);
  assert.match(settlementProblems("Pure Wt", [GM], s, NO_TAX, MC(s))[0], /^Pure Wt settles metal only, but this purchase has non-metal values that would not be settled \(MC Value 400.00\)\. Choose Pure Wt With Mc\(Value\) \(paid in money\) or Pure Wt With Charges As Wt/);
  assert.match(settlementProblems("Direct Receipt In Value", [GM], s, NO_TAX, MC(s))[0], /no longer available/);
  assert.match(settlementProblems("Bill Value", [GM], s, IGST3, MC(s))[0], /^Bill Value does not carry purchase tax/);
  assert.match(settlementProblems("Bill Value With Tax", [GM], s, NO_TAX, MC(s))[0], /^Bill Value With Tax requires Tax Details/);
  assert.match(settlementProblems("Pure Wt With Mc(Value)", [GM], s, { ...IGST3, mainId: null }, MC(s))[0], /^Tax Details are incomplete/);
  assert.deepEqual(settlementProblems("Pure Wt With Mc(Value)", [GM], s, IGST3, MC(s)), []);
  const clean = settle(input("Pure Wt", [{ ...GM, charges: 0 }]));
  assert.deepEqual(settlementProblems("Pure Wt", [{ ...GM, charges: 0 }], clean, NO_TAX, MC(clean)), []);
});

test("Cr/Dr display: positive = Cr (shop owes dealer), negative = Dr (dealer owes shop)", () => {
  assert.equal(crDr(5050, 2), "5050.00 Cr");
  assert.equal(crDr(-91.25, 3), "91.250 Dr");
  assert.equal(crDr(0, 2), "0.00");
  assert.equal(crDr(-0.0001, 3), "0.000");
});

// ------------------------------------------------------------------ weight rounding parity
test("weights round 3 dp ROUND_HALF_UP, like the backend (pricing.round_weight)", () => {
  const halfway = (4.5 * 92.5) / 100;            // 4.1625 g: an exact halfway case
  assert.equal(roundWeight(halfway), 4.163);      // half-up (half-even would give 4.162)
  assert.equal(roundWeight((4.5 * 2.5) / 100), 0.113);   // Tot Wst 0.1125
  assert.equal(roundWeight(2.4845), 2.485);
  assert.equal(roundWeight(0.0005), 0.001);
  assert.equal(roundWeight(-4.1625), -4.163);     // symmetric (ROUND_HALF_UP rounds away from zero)
  assert.equal(roundWeight(4.16249), 4.162);
  assert.equal(roundWeight(0.1 + 0.2), 0.3);      // float noise does not leak through
});

test("a historical purchase is shown with its original half-even rounding", () => {
  assert.equal(roundWeightHalfEven((4.5 * 92.5) / 100), 4.162);
  assert.equal(roundWeightHalfEven(4.1635), 4.164);
  assert.equal(roundWeightHalfEven(4.16251), 4.163);
  assert.equal(roundWeightHalfEven(-4.1625), -4.162);
});

test("settlement totals are sums of the rounded line weights (same as stored and posted)", () => {
  const raw = (4.5 * 92.5) / 100;
  const line: SettlementLine = { transactionType: "gm", pure: roundWeight(raw), subTotal: 0, charges: 0, pieceValue: 0, ratePerGram: 0 };
  const s = settle(input("Pure Wt", [line, line]));
  assert.equal(s.pure, 8.326);                    // 4.163 + 4.163, not round(8.325)
  assert.equal(s.settlePure, 8.326);
  assert.notEqual(roundWeight(raw + raw), s.pure); // rounding the raw sum would differ
  // converted charge weight uses the same rule: 0.5 / 200 = 0.0025 -> 0.003
  const caw = settle(input("Pure Wt With Charges As Wt", [{ ...line, charges: 0.5, ratePerGram: 200 }]));
  assert.deepEqual([caw.chargesWt, caw.settlePure], [0.003, 4.166]);
});

// ------------------------------------------------------------------ Piece Value (owner decisions 2026-12-05)
test("Piece Value is its own Summary figure, never an Other Charge", () => {
  const s = settle(input("Bill Value", [GM, PIECE]));
  assert.equal(s.metalValue, 14892.5);
  assert.equal(s.pieceValue, 1200);
  assert.equal(s.otherCharges, 400);               // MC + Misc only
  assert.equal(s.grossValue, 16492.5);             // metal + piece + charges
  assert.equal(s.totalCost, 16492.5);              // Bill Value: everything in money
});

test("Pure Wt With Mc(Value) settles Piece Value in money, beside the charges", () => {
  const s = settle(input("Pure Wt With Mc(Value)", [GM, PIECE]));
  assert.equal(s.settlePure, 92.5);
  assert.equal(s.totalCost, 1600);                 // 1200 Piece Value + 400 Other Charges
});

test("Tax Only on Other Charges excludes metal and Piece Value; Whole Purchase taxes everything", () => {
  const only = settle(input("Bill Value With Tax", [GM, PIECE], { taxBasis: "Other Charges Only", taxRates: [3] }));
  assert.equal(only.taxBase, 400);
  assert.equal(only.taxAmount, 12);
  const whole = settle(input("Bill Value With Tax", [GM, PIECE], { taxBasis: "Whole Purchase", taxRates: [3] }));
  assert.equal(whole.taxBase, 16492.5);
  assert.equal(whole.taxAmount, 494.78);           // 494.775 half-up
});

test("Pure Wt with a Piece line names Piece Value and does not offer Charges As Wt", () => {
  const s = settle(input("Pure Wt", [PIECE]));
  const [msg] = settlementProblems("Pure Wt", [PIECE], s, NO_TAX, MC(s));
  assert.match(msg, /\(Piece Value 1200\.00\)\. Choose Pure Wt With Mc\(Value\) \(paid in money\)\.$/);
  const named = settlementProblems("Pure Wt", [GM], s, NO_TAX, { mcAmt: 300, pieceValue: 0, misc: 100, stone: 0 })[0];
  assert.match(named, /\(MC Value 300\.00, Misc Cost 100\.00\)/);
});

test("Charges As Wt still refuses a Piece line (it has no Rate/Grm)", () => {
  const s = settle(input("Pure Wt With Charges As Wt", [GM, PIECE]));
  assert.ok(settlementProblems("Pure Wt With Charges As Wt", [GM, PIECE], s, NO_TAX, MC(s))
    .some((x) => x.includes("cannot include Piece lines (line 2)")));
  assert.equal(s.chargesWt, 2.484);                // only the gm line's charges are converted
});

// ------------------------------------------------------------------ Metal Value from the stored weight
test("Metal Value uses the stored (rounded) Pure Wt x each line's own rate", () => {
  // 4.5 g x 92.5% = 4.1625 -> 4.163 g stored. 4.163 x 161 = 670.243 -> 670.24
  // (the unrounded weight would give 670.16); 4.163 x 165 = 686.895 -> 686.90 (not 686.81).
  const a: SettlementLine = { transactionType: "gm", pure: 4.163, subTotal: 670.24, charges: 0, pieceValue: 0, ratePerGram: 161 };
  const b: SettlementLine = { transactionType: "gm", pure: 4.163, subTotal: 686.9, charges: 0, pieceValue: 0, ratePerGram: 165 };
  const s = settle(input("Bill Value", [a, b]));
  assert.equal(s.metalValue, 1357.14);
  assert.equal(s.grossValue, 1357.14);
  assert.equal(s.totalCost, 1357.14);
  assert.equal(Math.round(roundWeight(4.1625) * 161 * 100) / 100, 670.24);
  assert.notEqual(Math.round(4.1625 * 161 * 100) / 100, 670.24);
});

// ------------------------------------------------------------------ TDS
test("TDS: valid, equal to the monetary settlement, exceeding it, and on a metal-only purchase", () => {
  const mc = (tds: number) => settle(input("Pure Wt With Mc(Value)", [GM], { tds }));
  assert.deepEqual(tdsProblems(mc(10)), []);
  assert.equal(mc(10).netPayable, 390);
  assert.deepEqual(tdsProblems(mc(400)), []);                     // equal: Net Payable 0
  assert.equal(mc(400).netPayable, 0);
  assert.deepEqual(tdsProblems(mc(401)),
    ["TDS (401.00) is more than the available monetary settlement (400.00): reduce TDS Applicable Amt or Slab."]);
  const metal = settle(input("Pure Wt With Charges As Wt", [GM], { tds: 1 }));
  assert.match(tdsProblems(metal)[0], /^TDS \(1\.00\) can only be deducted from a monetary settlement/);
  assert.ok(settlementProblems("Pure Wt With Charges As Wt", [GM], metal, NO_TAX, MC(metal))
    .some((x) => x.startsWith("TDS (1.00) can only")));
});

test("TDS never changes the metal settled", () => {
  for (const adj of ["Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt"]) {
    assert.equal(settle(input(adj, [GM], { tds: 50 })).settlePure, settle(input(adj, [GM])).settlePure, adj);
  }
});

// ------------------------------------------------------------------ Purchase tax rows
const TAXES: TaxRow[] = [
  { id: 1, label: "IGST - 3 (Purchase)", tax_type: "IGST", rate: "3.000", purpose: "Purchase" },
  { id: 2, label: "IGST - 3 (Sale_Others)", tax_type: "IGST", rate: "3.000", purpose: "Sale_Others" },
  { id: 3, label: "CGST - 1.5 (Purchase)", tax_type: "CGST", rate: "1.500", purpose: "Purchase" },
  { id: 4, label: "SGST - 1.5 (Purchase)", tax_type: "SGST", rate: "1.500", purpose: "Purchase" },
  { id: 5, label: "CGST - 1.5 (Sale)", tax_type: "CGST", rate: "1.500", purpose: "Sale" },
  { id: 6, label: "SGST - 9 (Accessories)", tax_type: "SGST", rate: "9.000", purpose: "Accessories" },
  { id: 7, label: "SGST - 2.5 (Purchase)", tax_type: "SGST", rate: "2.500", purpose: "Purchase" },
];
const row = (id: number) => TAXES.find((t) => t.id === id)!;

test("tax dropdowns list Purchase rows only; SGST only at the CGST rate", () => {
  assert.deepEqual(purchaseTaxOptions(TAXES, "IGST").map((t) => t.id), [1]);
  assert.deepEqual(purchaseTaxOptions(TAXES, "CGST").map((t) => t.id), [3]);
  assert.deepEqual(purchaseTaxOptions(TAXES, "SGST").map((t) => t.id), [4, 7]);
  assert.deepEqual(purchaseTaxOptions(TAXES, "SGST", row(3)).map((t) => t.id), [4]);
  assert.deepEqual(purchaseTaxOptions(TAXES, undefined), []);
});

test("choosing CGST pre-selects the only matching Purchase SGST", () => {
  assert.equal(matchingSgst(TAXES, row(3))?.id, 4);
  assert.equal(matchingSgst(TAXES, null), null);
  // two Purchase SGST rows at the same rate: nothing is guessed
  const twin = [...TAXES, { id: 8, label: "SGST - 1.5 (Purchase) B", tax_type: "SGST", rate: "1.5", purpose: "Purchase" }];
  assert.equal(matchingSgst(twin, row(3)), null);
});

test("taxRowProblems mirrors the backend: wrong purpose and mismatched CGST/SGST rates", () => {
  assert.deepEqual(taxRowProblems("CGST + SGST", row(3), row(4)), []);
  assert.deepEqual(taxRowProblems("IGST", row(1), null), []);
  assert.deepEqual(taxRowProblems("IGST", row(2), null),
    ["Tax Details must be a Purchase tax ('IGST - 3 (Sale_Others)' is for Sale_Others)."]);
  assert.deepEqual(taxRowProblems("CGST + SGST", row(3), row(7)),
    ["CGST and SGST rates must be equal: 'CGST - 1.5 (Purchase)' is 1.5% and 'SGST - 2.5 (Purchase)' is 2.5%."]);
  const both = taxRowProblems("CGST + SGST", row(5), row(6));
  assert.equal(both.length, 3);                    // two purposes + the rate mismatch
});

test("purity correction: a tagged line keeps calculating from the billed purity (owner 2026-12-12)", () => {
  const saved = { purity: 92.5, billed_purity: null, saved_purity: 92.5, tagged_qty: 2 };
  assert.equal(calculationPurity(saved), 92.5);
  const corrected = { ...saved, purity: 80 };
  assert.equal(calculationPurity(corrected), 92.5);          // figures stay as billed
  assert.ok(isPurityCorrection(corrected));
  // Saved after a correction: purity 80, billed 92.5; a further correction keeps 92.5.
  assert.equal(calculationPurity({ purity: 80, billed_purity: 92.5, saved_purity: 80, tagged_qty: 2 }), 92.5);
  assert.equal(calculationPurity({ purity: 70, billed_purity: 92.5, saved_purity: 80, tagged_qty: 2 }), 92.5);
  // An untagged line, or a new one, is recalculated from what is entered.
  assert.equal(calculationPurity({ ...saved, purity: 80, tagged_qty: 0 }), 80);
  assert.ok(!isPurityCorrection({ ...saved, purity: 80, tagged_qty: 0 }));
  assert.equal(calculationPurity({ purity: 80, billed_purity: null, saved_purity: null, tagged_qty: 0 }), 80);
});

test("silver settlement as two sales fixes the tax basis of purchases that settle grams (GST Phase 1B)", () => {
  for (const t of ["Pure Wt", "Pure Wt With Mc(Value)", "Pure Wt With Charges As Wt"]) {
    assert.equal(basisIsWhole(true, t), true);
    assert.equal(gstBasisProblems(true, t, "Other Charges Only").length, 1);
    assert.deepEqual([gstBasisProblems(true, t, "Whole Purchase"), gstBasisProblems(true, t, "")], [[], []]);
    assert.deepEqual([gstBasisProblems(false, t, "Other Charges Only"), gstBasisProblems(null, t, "Other Charges Only")], [[], []]);
  }
  assert.deepEqual([basisIsWhole(true, "Bill Value"), gstBasisProblems(true, "Bill Value", "Other Charges Only")], [false, []]);
});
