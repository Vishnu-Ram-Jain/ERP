/**
 * Printed payment receipts (owner 2026-12-22): customer collections and Dealer Transaction vouchers.
 * Run with:  npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { collectionReceipt, collections, invoiceAtPayment } from "../src/features/sales/paymentReceipt.ts";
import { dealerVoucher } from "../src/features/dealerTransactions/txnReceipt.ts";

const pay = (event_no: number, event_kind: string, mode: string, amount: string, date = "2026-12-22") =>
  ({ event_no, event_kind, date, kind: "payment", mode, amount, reference: mode === "UPI" ? "UTR1" : "" });
const collected = (event_no: number, date: string, before: string, got: string, after: string, payments: object[], delivered: object[] = []) =>
  ({ event_no, kind: "collection", date, details: { previous: { amount_due: before }, collected: got, amount_due: after, payments, delivered } });

const item = (product_id: number, tag: string, is_active = true) =>
  ({ product_id, is_active, tag_number: tag, item_name: `Ring ${tag}`, category_name: "Ring", purity: "92.500", net_wt: "5.000" });
const sale = {
  bill_no: "S2627-00004", bill_date: "2026-12-20", status: "active", bill_total: "10500.00", net_payable: "10500.00",
  items: [item(1, "10000131"), item(2, "10000132")],
  payments: [pay(1, "sale", "Cash", "4000", "2026-12-20"), pay(2, "collection", "UPI", "3000", "2026-12-21"),
    pay(3, "collection", "Cash", "2000"), pay(3, "collection", "UPI", "500")],
  events: [{ event_no: 1, kind: "sale", date: "2026-12-20", details: null },
    collected(2, "2026-12-21", "6500.00", "3000.00", "3500.00", [{ mode: "UPI", amount: "3000.00", reference: "UTR1" }]),
    collected(3, "2026-12-22", "3500.00", "2500.00", "1000.00",
      [{ mode: "Cash", amount: "2000.00", reference: "" }, { mode: "UPI", amount: "500.00", reference: "UTR1" }], [{ tag: "10000131" }])],
};

test("collections are listed newest first with their totals; payments made with the bill are not collections", () => {
  assert.deepEqual(collections(sale), [{ eventNo: 3, date: "2026-12-22", total: 2500 }, { eventNo: 2, date: "2026-12-21", total: 3000 }]);
});

test("a collection receipt prints the figures recorded with it and refers to the tax invoice", () => {
  const r = collectionReceipt(sale, 3);
  assert.deepEqual([r.receiptNo, r.date, r.billNo, r.billDate], ["S2627-00004/R3", "2026-12-22", "S2627-00004", "2026-12-20"]);
  assert.deepEqual([r.dueBefore, r.received, r.dueAfter], ["3500.00", "2500.00", "1000.00"]);
  assert.deepEqual(r.payments, [{ mode: "Cash", amount: "2000.00", reference: "" }, { mode: "UPI", amount: "500.00", reference: "UTR1" }]);
  assert.deepEqual(r.deliveredNow, ["10000131"]);
  assert.deepEqual(r.laterChanges, []);
  assert.throws(() => collectionReceipt(sale, 1));
});

test("later payments, a revision or a cancellation never change an earlier receipt's figures; they are stated", () => {
  const later = { ...sale, status: "cancelled", events: [...sale.events,
    { event_no: 4, kind: "edit", date: "2026-12-23", details: { previous: { bill_total: "10500.00", net_payable: "10500.00" }, removed: [], added: [] } },
    { event_no: 5, kind: "cancel", date: "2026-12-24", details: null }] };
  const r = collectionReceipt(later, 2);
  assert.deepEqual([r.dueBefore, r.received, r.dueAfter], ["6500.00", "3000.00", "3500.00"]);
  assert.equal(r.cancelled, true);
  assert.equal(r.atPayment.revisedAfter, "2026-12-23");
  assert.deepEqual(r.laterChanges, ["Further payment received on 22-12-2026.", "The invoice was revised on 23-12-2026.",
    "The invoice was CANCELLED on 24-12-2026; money received was refunded or kept as credit at the cancellation."]);
});

test("the invoice at a payment is rebuilt from later revisions: pieces then and the total then, apart from today's", () => {
  // Paid at event 2; event 4 swapped piece 2 for piece 3 and lowered the total; event 5 added piece 4.
  const revised = { ...sale, bill_total: "9000.00", net_payable: "9000.00",
    items: [item(1, "10000131"), item(2, "10000132", false), item(3, "10000133"), item(4, "10000134")],
    events: [...sale.events,
      { event_no: 4, kind: "edit", date: "2026-12-23", details: { previous: { bill_total: "10500.00", net_payable: "10500.00" }, removed: [{ product_id: 2 }], added: [{ product_id: 3 }] } },
      { event_no: 5, kind: "edit", date: "2026-12-24", details: { previous: { bill_total: "8000.00", net_payable: "8000.00" }, removed: [], added: [{ product_id: 4 }] } }] };
  const at = invoiceAtPayment(revised, 2);
  assert.deepEqual([at.revisedAfter, at.billTotal, at.netPayable], ["2026-12-23", "10500.00", "10500.00"]);
  assert.deepEqual(at.items?.map((x) => x.tag).sort(), ["10000131", "10000132"]);
  assert.deepEqual(invoiceAtPayment(revised, 4).items?.map((x) => x.tag).sort(), ["10000131", "10000133"]);
  // Not revised after the payment: the invoice is today's.
  assert.deepEqual(invoiceAtPayment(revised, 5), { revisedAfter: null, billTotal: "9000.00", netPayable: "9000.00",
    items: invoiceAtPayment(revised, 5).items });
  assert.equal(invoiceAtPayment(revised, 5).items?.length, 3);
  // A revision that did not record its pieces: nothing of the old invoice is shown rather than a guess.
  const unknown = { ...revised, events: [...sale.events, { event_no: 4, kind: "edit", date: "2026-12-23", details: {} }] };
  assert.deepEqual([invoiceAtPayment(unknown, 2).billTotal, invoiceAtPayment(unknown, 2).items], [null, null]);
});

const alloc = (ref: string, vbm: string, vbme: string, mbm: string, mbmo: string, rate: string | null = null) =>
  ({ ref, value_by_money: vbm, value_by_metal: vbme, metal_by_metal: mbm, metal_by_money: mbmo, conversion_rate: rate });
const txn = {
  txn_no: "DT2627-00003", txn_date: "2026-12-22", dealer_name: "Sree Traders", short_code: "STR", direction: "pay" as const,
  status: "active", remark: "Part payment", cancel_reason: "", cancelled_at: null, version: 1,
  current: {
    conversion_rate: "95.50",
    allocations: [alloc("Y2627STR0001", "5000", "0", "10", "0"), alloc("Y2627STR0002", "1000", "955", "0", "2", "95.50")],
    payments: [{ mode: "Bank", amount: "6000", reference: "UTR123" }],
    metals: [{ gross_wt: "10.5", purity_pct: "95.238", pure_wt: "10" }],
  },
};

test("a voucher keeps money and metal apart, with the conversion and its rate", () => {
  const v = dealerVoucher(txn);
  assert.deepEqual([v.title, v.pay, v.moneyTotal, v.metalPure], ["Payment Voucher", true, "6000.00", "10.000"]);
  assert.deepEqual(v.metals, [{ gross: "10.500", purity: "95.24", pure: "10.000" }]);
  assert.deepEqual(v.rows[1], { ref: "Y2627STR0002", valueByMoney: "1000.00", valueByMetal: "955.00", valueByGst: "0.00", metalByMetal: "0.000", metalByMoney: "2.000", rate: "95.50", owedBy: "" });
  assert.deepEqual(v.totals, { valueByMoney: "6000.00", valueByMetal: "955.00", valueByGst: "0.00", metalByMetal: "10.000", metalByMoney: "2.000", value: "6955.00", metal: "12.000" });
  assert.equal(v.conversion, true);
  assert.equal(dealerVoucher({ ...txn, current: { ...txn.current, allocations: [alloc("Y1", "10", "0", "1", "0")] } }).conversion, false);
});

test("the GST of the silver is part of the value a voucher settles (GST Phase 1B, example 8)", () => {
  const v = dealerVoucher({ ...txn, current: { ...txn.current, allocations: [{ ...alloc("Y3", "0", "0", "500", "0"), value_by_gst: "2775" }] } });
  assert.deepEqual([v.rows[0].valueByGst, v.totals.valueByGst, v.totals.value, v.conversion], ["2775.00", "2775.00", "2775.00", false]);
});

test("a gift in the bill's history is not a revision of the invoice", () => {
  const given = { ...sale, events: [...sale.events, { event_no: 4, kind: "edit", date: "2026-12-23", details: { gift: { action: "issued", item: "Cup", quantity: 1 } } }] };
  assert.deepEqual(collectionReceipt(given, 2), collectionReceipt(sale, 2));
});

test("a receive transaction is a Receipt; a cancelled or amended one says so", () => {
  assert.equal(dealerVoucher({ ...txn, direction: "receive" }).title, "Receipt");
  assert.deepEqual(dealerVoucher({ ...txn, status: "cancelled", cancel_reason: "Wrong dealer", cancelled_at: "2026-12-23T05:00:00" }).cancelled,
    { reason: "Wrong dealer", at: "2026-12-23T05:00:00" });
  assert.equal(dealerVoucher({ ...txn, version: 2 }).version, 2);
});

test("an Adjust entry is a Set-off Note: what was set off counts once and nothing changes hands (GST Phase 2)", () => {
  const side = (ref: string, value: string, metal: string, s: string) => ({ ...alloc(ref, value, "0", metal, "0"), side: s });
  const v = dealerVoucher({ ...txn, direction: "adjust", current: { conversion_rate: null, payments: [], metals: [],
    allocations: [side("Y1", "300", "2", "credit"), side("Y2", "200", "0", "credit"), side("PR1", "500", "2", "debit")] } });
  assert.deepEqual([v.title, v.setOff, v.totals.value, v.totals.metal, v.moneyTotal, v.conversion], ["Set-off Note", true, "500.00", "2.000", "0.00", false]);
  assert.deepEqual(v.rows.map((r) => r.owedBy), ["The shop", "The shop", "The dealer"]);
});

test("receipts carry no internal cost: no purchase value, markup or cost field anywhere", () => {
  const text = JSON.stringify([collectionReceipt(sale, 3), dealerVoucher(txn)]).toLowerCase();
  for (const word of ["purchase_value", "markup", "cost"]) assert.ok(!text.includes(word), word);
});
