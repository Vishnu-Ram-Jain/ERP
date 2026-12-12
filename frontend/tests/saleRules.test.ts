/** Sale pricing rules (Sales Stage 3). Mirrors backend tests/test_sales.py. Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  amountInWords, defaultDueDate, defaultExchangeRate, dueDateProblem, exchangeRow, formatMg, formatPaise, isValidGstin, lineDiscount, markup, maxFinalAmount,
  paymentProblems, priceLine, totals, allocate, ownExchangeRow, invoiceRates, editMoneySplit, editRefundProblems, collectionProblems, isOverdue,
} from "../src/features/sales/saleRules.ts";

const piece = {
  tag_number: "T1", transaction_type: "gm", sale_price: "0", purity: "92.5", net_wt: "6.000",
  // The design's 5 % wastage as weight (0.3 g /pcs): a % Sale Wastage is purity points (ERP-DEV-068).
  wastage: "0.3", wastage_type: "/pcs", sale_mc: "15", mc_type: "/gm",
};
const intra = { cgst: "1.5", sgst: "1.5", igst: "0" };
const inter = { cgst: "0", sgst: "0", igst: "3" };

test("the design's worked example to the paisa", () => {
  const r = priceLine(piece, "185");
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(formatPaise(r.price.lineRate!), "171.13");
  assert.equal(formatMg(r.price.wastageMg), "0.300");
  assert.equal(formatPaise(r.price.metal), "1078.12");
  assert.equal(formatPaise(r.price.mc), "90.00");
  assert.equal(formatPaise(r.price.saleValue), "1168.12");
  const ex = exchangeRow({ gross_wt: "10", less_wt: "0.5", purity_pct: "80", rate_per_g: formatPaise(defaultExchangeRate("185", "80")!) });
  assert.ok(ex.ok);
  if (!ex.ok) return;
  assert.equal(formatPaise(ex.value), "1406.00");
  assert.equal(formatMg(ex.pureMg), "7.600");
  const t = totals([116812, 50000], [0, 0], { mode: "percent", rates: intra, discountPct: "2", exchange: ex.value });
  assert.ok(t.ok);
  if (!t.ok) return;
  assert.deepEqual([t.totals.billDiscount, t.totals.taxable, t.totals.cgst, t.totals.sgst, t.totals.billTotal, t.totals.netPayable],
    [3336, 163476, 2452, 2452, 168380, 27780]);
});

test("Final Amount and line discounts match the backend", () => {
  const f = totals([116812, 50000], [0, 0], { mode: "final", rates: intra, finalAmount: "1650", exchange: 140600 });
  assert.ok(f.ok && f.totals.taxable === 160194 && f.totals.cgst === 2403 && f.totals.billDiscount === 6618 && f.totals.netPayable === 24400);
  const d = lineDiscount(116812, "pct", "5");
  assert.ok(d.ok && d.amount === 5841);
  const l = totals([116812, 50000], [5841, 0], { mode: "line", rates: intra });
  assert.ok(l.ok && l.totals.taxable === 160971 && l.totals.cgst === 2415 && l.totals.billTotal === 165801);
  assert.equal(lineDiscount(50000, "amount", "600").ok, false);
});

test("a Final Amount always ends exactly at the amount, never above the undiscounted total", () => {
  for (const rates of [intra, inter]) {
    const cap = maxFinalAmount(166812, rates);
    for (let f = 1; f <= cap; f += 97) {
      const t = totals([166812], [0], { mode: "final", rates, finalAmount: formatPaise(f) });
      assert.ok(t.ok);
      if (!t.ok) return;
      assert.equal(t.totals.billTotal, f);
      assert.equal(t.totals.cgst, t.totals.sgst);
      assert.ok(t.totals.billDiscount >= 0);
    }
    assert.equal(totals([166812], [0], { mode: "final", rates, finalAmount: formatPaise(cap + 1) }).ok, false);
  }
  assert.equal(maxFinalAmount(166812, intra), 171816);
});

test("units of wastage and Sale MC; fixed prices; refusals", () => {
  const a = priceLine({ ...piece, wastage: "0.1", wastage_type: "/gm", mc_type: "/pcs" }, "185");
  assert.ok(a.ok && a.price.wastageMg === 600 && a.price.mc === 1500);
  const b = priceLine({ ...piece, wastage: "0.25", wastage_type: "/pcs", sale_mc: "10", mc_type: "%" }, "185");
  assert.ok(b.ok && b.price.wastageMg === 250 && b.price.mc === 10696);
  const fixed = priceLine({ ...piece, sale_price: "1500" }, null);
  assert.ok(fixed.ok && fixed.price.pricing === "fixed" && fixed.price.saleValue === 150000);
  assert.equal(priceLine(piece, "").ok, false);
  assert.equal(priceLine({ ...piece, transaction_type: "piece" }, "185").ok, false);
});

test("markup needs a known cost", () => {
  assert.deepEqual(markup(116812, "1135.32"), { amount: 3280, pct: 289 });
  assert.equal(markup(50000, null), null);
  assert.equal(markup(50000, "0"), null);
});

test("payments", () => {
  const opts = { partyType: "customer" as const, availableCredit: 0 };
  assert.deepEqual(paymentProblems([{ mode: "Cash", amount: "100", reference: "" }], 168380, opts), []);
  assert.equal(paymentProblems([{ mode: "Cash", amount: "1", reference: "" }, { mode: "Cash", amount: "1", reference: "" }], 168380, opts).length, 1);
  assert.match(paymentProblems([{ mode: "Cash", amount: "1683.81", reference: "" }], 168380, opts)[0], /more than the Net Payable/);
  assert.match(paymentProblems([{ mode: "Customer Balance", amount: "1", reference: "" }], 168380, opts)[0], /only 0.00 of credit/);
  assert.match(paymentProblems([{ mode: "Customer Balance", amount: "1", reference: "" }], 168380, { partyType: "dealer", availableCredit: 0 })[0], /only on customer bills/);
});

test("GSTIN format", () => {
  assert.ok(isValidGstin("36abcde1234f1z5"));
  assert.ok(!isValidGstin("36ABCDE1234F1Z"));
});

test("amount in words (Indian system)", () => {
  assert.equal(amountInWords(168380), "Rupees One Thousand Six Hundred Eighty Three and Eighty Paise Only");
  assert.equal(amountInWords(1234567800), "Rupees One Crore Twenty Three Lakh Forty Five Thousand Six Hundred Seventy Eight Only");
  assert.equal(amountInWords(0), "Rupees Zero Only");
});

test("due date: bill date + 30 by default, required when due, never before the bill date", () => {
  assert.equal(defaultDueDate("2026-12-12"), "2027-01-11");
  assert.equal(defaultDueDate("2027-02-15"), "2027-03-17");
  assert.equal(dueDateProblem(null, "2026-12-12", 0), null);
  assert.match(dueDateProblem(null, "2026-12-12", 50000) ?? "", /Choose the due date for the 500.00/);
  assert.equal(dueDateProblem("2026-12-11", "2026-12-12", 50000), "The due date cannot be before the bill date.");
  assert.equal(dueDateProblem("2026-12-12", "2026-12-12", 50000), null);
});

test("bill edit: Customer Balance comes back first, then money (owner 2026-12-12)", () => {
  // Worked example: the coin taken off; Net Payable 0, UPI 200 paid -> 200 to refund or credit.
  assert.deepEqual(editMoneySplit(0, 20000, 0), { paid: 0, credit: 0, due: 0, moneyExcess: 20000, creditReturned: 0 });
  // Net 500, paid 300, credit 400: the credit stays, 100 of the money stays, 200 is excess.
  assert.deepEqual(editMoneySplit(50000, 30000, 40000), { paid: 10000, credit: 40000, due: 0, moneyExcess: 20000, creditReturned: 0 });
  // Net 300: 100 of credit comes back and all 200 money is excess.
  assert.deepEqual(editMoneySplit(30000, 20000, 40000), { paid: 0, credit: 30000, due: 0, moneyExcess: 20000, creditReturned: 10000 });
  // A higher Net Payable (discount reduced): everything stays, more is due.
  assert.deepEqual(editMoneySplit(90000, 20000, 0), { paid: 20000, credit: 0, due: 70000, moneyExcess: 0, creditReturned: 0 });
});

test("bill edit refunds: per mode, no more than paid, adding up exactly", () => {
  const paid = [{ mode: "UPI", amount: "200.00" }];
  assert.deepEqual(editRefundProblems([{ mode: "UPI", amount: "200", reference: "" }], 20000, paid), []);
  assert.match(editRefundProblems([{ mode: "Cash", amount: "200", reference: "" }], 20000, paid)[0], /more than was paid/);
  assert.match(editRefundProblems([{ mode: "UPI", amount: "150", reference: "" }], 20000, paid)[0], /add up to 200.00/);
});

test("collection: money modes once each, > 0, at most the outstanding amount (Stage 4)", () => {
  const row = (mode: string, amount: string) => ({ mode, amount, reference: "" });
  assert.deepEqual(collectionProblems([row("UPI", "300"), row("Cheque", "100")], 100000), []);
  assert.deepEqual(collectionProblems([row("Cash", "1000")], 100000), []);
  assert.match(collectionProblems([row("Cash", "1000.01")], 100000)[0], /more than the amount outstanding \(1000.00\)/);
  assert.match(collectionProblems([row("Cash", "10"), row("Cash", "5")], 100000)[0], /entered twice/);
  assert.match(collectionProblems([row("Customer Balance", "10")], 100000)[0], /cannot be used/);
  assert.match(collectionProblems([row("UPI", "0")], 100000)[0], /greater than 0/);
  assert.match(collectionProblems([], 100000)[0], /at least one/);
});

test("overdue: something due and the Due Date before today", () => {
  assert.equal(isOverdue("2026-12-11", "10.00", "2026-12-12"), true);
  assert.equal(isOverdue("2026-12-12", "10.00", "2026-12-12"), false);
  assert.equal(isOverdue("2026-12-11", "0.00", "2026-12-12"), false);
  assert.equal(isOverdue(null, "10.00", "2026-12-12"), false);
});

test("ERP-DEV-068: purity points (mirror of backend test_purity_point_pricing)", () => {
  const p = (over: Record<string, string>, rate: string) => {
    const r = priceLine({ ...piece, net_wt: "10.000", sale_mc: "0", ...over }, rate);
    assert.ok(r.ok);
    return r.ok ? [formatPaise(r.price.lineRate!), formatMg(r.price.wastageMg), formatPaise(r.price.metal),
      formatPaise(r.price.mc), formatPaise(r.price.saleValue)] : [];
  };
  // 70 + purchase 10 % + Sale 20 % = 100 points.
  assert.deepEqual(p({ purity: "70", wastage: "20", wastage_type: "%", purchase_wastage: "10", purchase_wastage_type: "%" }, "156.50"),
    ["156.50", "0.000", "1565.00", "0.00", "1565.00"]);
  assert.deepEqual(p({ wastage: "0", wastage_type: "%" }, "156.50"), ["144.76", "0.000", "1447.60", "0.00", "1447.60"]);
  assert.deepEqual(p({ wastage: "5", wastage_type: "%", sale_mc: "15" }, "185"), ["180.38", "0.000", "1803.80", "150.00", "1953.80"]);
  assert.deepEqual(p({ purity: "80", wastage: "0.05", wastage_type: "/gm", sale_mc: "15", purchase_wastage: "10" }, "150"),
    ["135.00", "0.500", "1417.50", "150.00", "1567.50"]);
  assert.deepEqual(p({ purity: "80", wastage: "0.3", wastage_type: "/pcs", sale_mc: "15", purchase_wastage: "0.1", purchase_wastage_type: "/gm" }, "150"),
    ["120.00", "0.300", "1236.00", "150.00", "1386.00"]);
  assert.deepEqual(p({ purity: "70", wastage: "20", wastage_type: "%", sale_mc: "10", mc_type: "%", purchase_wastage: "10" }, "156.50"),
    ["156.50", "0.000", "1565.00", "156.50", "1721.50"]);
  assert.deepEqual(p({ wastage: "10", wastage_type: "%", purchase_wastage: "5" }, "100"), ["107.50", "0.000", "1075.00", "0.00", "1075.00"]);
});

test("ERP-DEV-074: bill discount shares (mirror of backend test_bill_discount_shares)", () => {
  assert.deepEqual(allocate(13333, [100000, 33333]), [10000, 3333]);
  assert.deepEqual(allocate(10000, [100000, 50000]), [6667, 3333]);
  assert.deepEqual(allocate(2, [100, 100, 100]), [0, 1, 1]);
  assert.deepEqual(allocate(4, [100, 100, 100]), [2, 1, 1]);
  assert.deepEqual(allocate(1000, [0, 500, 500]), [0, 500, 500]);
  assert.deepEqual(allocate(0, [500, 500]), [0, 0]);
});

test("ERP-DEV-075: own-product exchange value (mirror of backend test_own_product_exchange_lifecycle)", () => {
  const r = ownExchangeRow("1051.31", "6.000", "90");
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.equal(formatPaise(r.value), "946.18");
  assert.equal(formatPaise(r.ratePerG!), "175.22");
  assert.equal(formatMg(r.pureMg), "5.400");
  assert.equal(ownExchangeRow("1051.31", "6.000", "101").ok, false);
  assert.equal(ownExchangeRow("", "6.000", "90").ok, false);
});

test("ERP-DEV-070: a revised invoice lists each Silver Rate with its items", () => {
  const l = (serial: number, pricing: string, silver_rate: string | null) => ({ serial, pricing, silver_rate });
  // One rate (older lines without a saved rate count as the header's): the header label alone.
  assert.deepEqual(invoiceRates("185.00", [l(1, "calculated", null), l(2, "calculated", "185.00"), l(3, "fixed", null)]), []);
  // Items added later at 200: both rates, each with its items; the fixed-price line is not listed.
  assert.deepEqual(invoiceRates("185.00", [l(1, "calculated", "185.00"), l(2, "fixed", null), l(3, "calculated", "200")]),
    [["185.00", [1]], ["200.00", [3]]]);
});
