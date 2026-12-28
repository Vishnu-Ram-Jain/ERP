import test from "node:test";
import assert from "node:assert/strict";
import {
  repairTotals, startingPrices,
  bookedElsewhere, dueText, isOldSilverReceiptNo, isOrderNo, looksLikeOrderNo, moneyRowProblems, orderTotals, splitAdvance, toOrderTagBody, workflowAction
} from "../src/features/orders/orderRules.ts";

const INTRA = { cgst: "1.5", sgst: "1.5", igst: "0" };
const row = (mode: string, amount: string) => ({ mode, amount, reference: "" });

test("order totals: the approved examples", () => {
  const two = orderTotals(["5200", "3100"], INTRA);
  assert.ok(two.ok);
  assert.deepEqual([two.totals.taxable, two.totals.cgst, two.totals.sgst, two.totals.billTotal], [805826, 12087, 12087, 830000]);
  assert.deepEqual(two.lines, [504855, 300971]);
  const one = orderTotals(["5200"], INTRA);
  assert.ok(one.ok);
  assert.equal(one.totals.taxable, 504854);
  assert.equal(one.totals.cgst + one.totals.sgst, 15146);
});

test("order totals always add up to the prices entered", () => {
  for (let n = 1; n < 4000; n += 7) {
    const prices = [n / 100, (n * 3) / 100, 99.99].map((x) => x.toFixed(2));
    for (const rates of [INTRA, { cgst: "0", sgst: "0", igst: "3" }]) {
      const t = orderTotals(prices, rates);
      assert.ok(t.ok);
      const { taxable, cgst, sgst, igst, billTotal } = t.totals;
      assert.equal(taxable + cgst + sgst + igst, billTotal);
      assert.equal(t.lines.reduce((a, b) => a + b, 0), taxable);
    }
  }
});

test("old silver above the bill leaves an excess; a missing price is refused", () => {
  const t = orderTotals(["1000"], INTRA, 120000);
  assert.ok(t.ok);
  assert.deepEqual([t.totals.netPayable, t.totals.exchangeExcess], [0, 20000]);
  assert.equal(orderTotals(["1000", ""], INTRA).ok, false);
  assert.equal(orderTotals([], INTRA).ok, false);
});

test("the advance settles the bill first and only the rest is left over", () => {
  assert.deepEqual(splitAdvance(200000, 520000), { applied: 200000, excess: 0 });
  assert.deepEqual(splitAdvance(600000, 520000), { applied: 520000, excess: 80000 });
});

test("source IDs are told apart", () => {
  assert.ok(isOrderNo(" o2627-00001 "));
  assert.ok(!isOrderNo("OS2627-0001") && !isOrderNo("Y2627AMA0001"));
  assert.ok(isOrderNo("BO2627-00001") && isOrderNo("O2627-02-00001") && isOrderNo("BO2627-02-00001") && !isOrderNo("XO2627-00001"));
  assert.ok(isOldSilverReceiptNo("BOS2627-02-0001") && looksLikeOrderNo("BO2627-02-0") && !looksLikeOrderNo("BY2627"));
  assert.ok(isOldSilverReceiptNo("OS2627-0001") && !isOldSilverReceiptNo("O2627-00001"));
  assert.ok(looksLikeOrderNo("O26") && looksLikeOrderNo("O2627-0") && !looksLikeOrderNo("OS2") && !looksLikeOrderNo("Y2627"));
});

test("the next step follows the status, and says why it is not allowed", () => {
  const all = () => true;
  const o = (status: Parameters<typeof workflowAction>[0]["status"], tagged = 0, sale_id: number | null = null) => ({ status, tagged, sale_id });
  assert.deepEqual([o("ordered"), o("in_progress"), o("in_progress", 1), o("ready", 2), o("delivered", 2, 9), o("cancelled")].map((x) => workflowAction(x, all).label),
    ["Start Processing", "Tag Product", "Continue Tagging", "Deliver Order", "View Sales Bill", "View Order"]);
  assert.match(workflowAction(o("ready", 2), (c) => c !== "sale:create").blocked, /sale:create/);
  assert.match(workflowAction(o("in_progress"), (c) => c === "order:update").blocked, /inventory:create/);
  // Working in another branch than the one that booked the order: it is delivered there, not changed.
  assert.match(workflowAction(o("ordered"), all, "Main").blocked, /done at Main/);
  assert.match(workflowAction(o("in_progress"), all, "Main").blocked, /done at Main/);
  assert.equal(workflowAction(o("ready", 2), all, "Main").blocked, "");
  assert.equal(workflowAction({ ...o("in_progress"), order_type: "repair" }, all, "Main").blocked, "");
  assert.match(workflowAction({ ...o("delivered", 2), bill_no: "S1" }, all).blocked, /S1 belongs to another branch/);
  assert.equal(bookedElsewhere({ branch_id: 1, branch_name: "Main" }, 2), "Main");
  assert.equal(bookedElsewhere({ branch_id: 1, branch_name: "" }, 1), "");
  assert.equal(bookedElsewhere({ branch_id: 1, branch_name: "" }, undefined), "");
});

test("money rows", () => {
  assert.equal(moneyRowProblems([row("Cash", "0")], "the advance").length, 1);
  assert.deepEqual(moneyRowProblems([row("Cash", "0.01")], "the advance"), []);
  assert.equal(moneyRowProblems([row("Cash", "5"), row("Cash", "5")], "the advance").length, 1);
  assert.deepEqual(moneyRowProblems([row("Cash", "5"), row("UPI", "5.50")], "The refund", 1050), []);
  assert.equal(moneyRowProblems([row("Cash", "5")], "The refund", 1050).length, 1);
});

test("an order tagging is sent with its Order ID, never as a purchase", () => {
  assert.deepEqual(toOrderTagBody({ receipt_no: "O2627-00001", purchase_item_id: 4, quantity: 2 }), { order_no: "O2627-00001", order_item_id: 4, quantity: 2 });
  assert.equal(dueText(-1), "1 day late");
  assert.equal(dueText(0), "Today");
});

test("delivery prices start at the Sale Value from tagging; typed prices and empty Sale Values are kept", () => {
  const lines = [{ product_id: 1, sale_price: "5200.00" }, { product_id: 2, sale_price: "0.00" }, { product_id: 3, sale_price: null },
    { product_id: 4, sale_price: "3100" }];
  assert.deepEqual(startingPrices(lines, { 4: "3000" }), { 1: "5200.00", 4: "3000" });
});

test("a repair bill: the Amount Charged plus 18 % GST (the owner's example)", () => {
  const r = repairTotals("1000", { cgst: "9", sgst: "9", igst: "0" });
  assert.ok(r.ok);
  if (!r.ok) return;
  assert.deepEqual([r.totals.taxable, r.totals.cgst, r.totals.sgst, r.totals.billTotal], [100000, 9000, 9000, 118000]);
  assert.deepEqual(splitAdvance(30000, r.totals.netPayable), { applied: 30000, excess: 0 });   // 880 left to pay
  const inter = repairTotals("333.33", { cgst: "0", sgst: "0", igst: "18" });
  assert.ok(inter.ok && inter.totals.igst === 6000 && inter.totals.billTotal === 39333);    // 60.00 rounded half up
  assert.equal(repairTotals("0", { cgst: "9", sgst: "9", igst: "0" }).ok, false);
});

test("a Repair in progress is billed, never tagged", () => {
  const all = () => true;
  const a = workflowAction({ status: "in_progress", tagged: 0, sale_id: null, order_type: "repair" }, all);
  assert.deepEqual([a.key, a.label, a.blocked], ["deliver", "Bill Repair", ""]);
  const none = workflowAction({ status: "in_progress", tagged: 0, sale_id: null, order_type: "repair" }, (c) => c !== "sale:create");
  assert.match(none.blocked, /sale:create/);
});
