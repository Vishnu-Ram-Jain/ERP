/** Dealer Transaction settlement rules (ERP-DEV-034). Run with: npm test */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_METAL_PURITY, EMPTY_SETTLE, formatMg, formatPaise, mg, needed, newMetalRow, oldestFirst, paise, pureOf, purchaseViewLink, allocationIds, rowKey, rowProblem, settleable, fillSetOff, setOff,
} from "../src/features/dealerTransactions/settlementRules.ts";

const opening = { key: "opening", ref: "Opening Balance", remaining_value: "1257.50", remaining_metal: "9.250" };

test("the owner's worked example: 1,000 cash + 5 g metal + 2 g paid in cash at 95/g", () => {
  const s = { value_by_money: "1000", value_by_metal: "", metal_by_metal: "5", metal_by_money: "2" };
  assert.equal(rowProblem("pay", opening, s), null);
  const n = needed([s], "95");
  assert.equal(formatPaise(n.money), "1190.00");
  assert.equal(formatMg(n.metal), "5.000");
  assert.equal(n.converts, true);
  assert.equal(formatMg(pureOf("5.005", "99.9")), "5.000");
});

test("amounts are exact decimals, rounded half up", () => {
  assert.equal(paise("1257.505"), 125751);
  assert.equal(paise("0.1"), 10);
  assert.equal(mg("2.0005"), 2001);
  assert.ok(Number.isNaN(paise("12a")));
  assert.equal(paise(""), 0);
  // 1.333 g x 95.50 = 127.3015 -> 127.30; 100.00 / 95.50 = 1.04712.. -> 1.047 g
  const n = needed([{ ...EMPTY_SETTLE, metal_by_money: "1.333", value_by_metal: "100" }], "95.50");
  assert.equal(formatPaise(n.money), "127.30");
  assert.equal(formatMg(n.metal), "1.047");
  // No usable rate: conversions are flagged but count nothing.
  assert.deepEqual(needed([{ ...EMPTY_SETTLE, metal_by_money: "1" }], ""), { money: 0, metal: 0, converts: true });
});

test("over-settlement, advances and the wrong side are refused", () => {
  assert.match(rowProblem("pay", opening, { ...EMPTY_SETTLE, value_by_money: "1257.51" }) ?? "", /Advances are not allowed/);
  assert.match(rowProblem("pay", opening, { ...EMPTY_SETTLE, metal_by_metal: "9", metal_by_money: "0.251" }) ?? "", /more than/);
  assert.equal(rowProblem("pay", opening, { ...EMPTY_SETTLE, value_by_money: "1257.50", metal_by_metal: "9.25" }), null);
  assert.match(rowProblem("receive", opening, { ...EMPTY_SETTLE, value_by_money: "1" }) ?? "", /settles only Dr/);
  const dr = { key: "opening", ref: "Opening Balance", remaining_value: "-500", remaining_metal: "0" };
  assert.equal(rowProblem("receive", dr, { ...EMPTY_SETTLE, value_by_money: "500" }), null);
  assert.match(rowProblem("receive", dr, { ...EMPTY_SETTLE, metal_by_metal: "1" }) ?? "", /no metal outstanding/);
  assert.equal(settleable("pay", "10"), true);
  assert.equal(settleable("pay", "-10"), false);
  assert.equal(settleable("receive", "-10"), true);
});

test("Oldest First fills rows in order, up to each row's outstanding", () => {
  const rows = [
    { key: "opening", ref: "Opening Balance", remaining_value: "100", remaining_metal: "-2" },
    { key: "p1", ref: "Y2627AMA0001", remaining_value: "50", remaining_metal: "9.25" },
    { key: "p2", ref: "Y2627AMA0002", remaining_value: "50", remaining_metal: "9.25" },
  ];
  const r = oldestFirst("pay", rows, "120", "10");
  assert.deepEqual(r.settles.opening, { ...EMPTY_SETTLE, value_by_money: "100.00" });   // its Dr metal is skipped
  assert.deepEqual(r.settles.p1, { ...EMPTY_SETTLE, value_by_money: "20.00", metal_by_metal: "9.250" });
  assert.deepEqual(r.settles.p2, { ...EMPTY_SETTLE, metal_by_metal: "0.750" });
  assert.deepEqual([r.leftValue, r.leftMetal], ["0.00", "0.000"]);
  const over = oldestFirst("pay", rows, "1000", "");
  assert.equal(over.leftValue, "800.00");
  const recv = oldestFirst("receive", rows, "5", "1.5");
  assert.deepEqual(Object.keys(recv.settles), ["opening"]);
  assert.deepEqual(recv.settles.opening, { ...EMPTY_SETTLE, metal_by_metal: "1.500" });
  assert.equal(recv.leftValue, "5.00");
});

test("a new metal row starts at purity 100, so pure weight equals gross until edited", () => {
  assert.equal(DEFAULT_METAL_PURITY, "100");
  const row = newMetalRow();
  assert.deepEqual(row, { gross_wt: "", purity_pct: "100" });
  assert.equal(formatMg(pureOf("12.345", row.purity_pct)), "12.345");
  // Purity stays editable: the existing formula applies to any value.
  assert.equal(formatMg(pureOf("10", "99.9")), "9.990");
  assert.notEqual(newMetalRow(), newMetalRow()); // a fresh object each time
});

test("a dealer sale bill (Stage 5) is a money Debit: only a Receive settles it, never its metal", () => {
  const rows = [
    { key: "opening", ref: "Opening Balance", remaining_value: "-50.00", remaining_metal: "0" },
    { key: "s7", ref: "S2627-00007", remaining_value: "-1000.00", remaining_metal: "0" },
  ];
  assert.equal(settleable("receive", rows[1].remaining_value), true);
  assert.equal(settleable("pay", rows[1].remaining_value), false);
  assert.equal(settleable("receive", rows[1].remaining_metal), false);
  const r = oldestFirst("receive", rows, "300", "2");
  assert.deepEqual(r.settles.opening, { ...EMPTY_SETTLE, value_by_money: "50.00" });
  assert.deepEqual(r.settles.s7, { ...EMPTY_SETTLE, value_by_money: "250.00" });
  assert.equal(r.leftMetal, "2.000"); // a bill owes no metal
  assert.match(rowProblem("receive", rows[1], { ...EMPTY_SETTLE, value_by_money: "1000.01" }) ?? "", /more than/);
});

test("ERP-DEV-076: each row converts at its own Silver Rate (mirror of backend test_each_row_converts_at_its_own_silver_rate)", () => {
  const row = (m: string, rate = "") => ({ ...EMPTY_SETTLE, metal_by_money: m, rate });
  // 2 g x 100 + 1.5 g x 120 = 380.00; a row without its own rate uses the header (95).
  assert.equal(needed([row("2", "100"), row("1.5", "120")], "95").money, 38000);
  assert.equal(needed([row("2", "100"), row("1")], "95").money, 29500);
  assert.equal(needed([row("1")], "").money, 0);
});

test("an Outstanding Purchase ID opens the purchase read-only (owner 2026-12-17)", () => {
  assert.equal(purchaseViewLink(42), "/dealers-purchase/42/edit?view=1");
});

test("bill credit rows (owner 2026-12-19): their own key and the bill's id in the allocation", () => {
  const due = { target: "sale", purchase_id: null, sale_id: 8, purchase_return_id: null };
  const cr = { target: "sale_credit", purchase_id: null, sale_id: 8, purchase_return_id: null };
  assert.equal(rowKey(due), "s8");
  assert.equal(rowKey(cr), "c8");                 // a bill's amount due and its credit never collide
  assert.deepEqual(allocationIds(cr), { target: "sale_credit", purchase_id: null, sale_id: 8, purchase_return_id: null });
  assert.deepEqual(allocationIds({ target: "purchase", purchase_id: 3, sale_id: 9, purchase_return_id: 4 }),
    { target: "purchase", purchase_id: 3, sale_id: null, purchase_return_id: null });
  // A credit (+) is settled only by a Pay.
  assert.equal(settleable("pay", "203.16"), true);
  assert.equal(settleable("receive", "203.16"), false);
});

test("the open GST of a silver entry is its own row (GST Phase 1B)", () => {
  const row = { target: "metal_gst", purchase_id: null, sale_id: null, purchase_return_id: null, gst_txn_id: 5 };
  assert.equal(rowKey(row), "g5");
  assert.deepEqual(allocationIds(row), { target: "metal_gst", purchase_id: null, sale_id: null, purchase_return_id: null, gst_txn_id: 5 });
});

test("Adjust sets equal amounts off, both ways, without converting (mirror of backend test_dealer_set_off)", () => {
  const rows = [
    { key: "p1", ref: "Y1", remaining_value: "300.00", remaining_metal: "0.000" }, { key: "p2", ref: "Y2", remaining_value: "400.00", remaining_metal: "5.000" },
    { key: "r1", ref: "PR1", remaining_value: "-500.00", remaining_metal: "-2.000" }];
  const s = fillSetOff(rows);
  assert.deepEqual(Object.fromEntries(Object.entries(s).map(([k, v]) => [k, [v.value_by_money, v.metal_by_metal]])), { p1: ["300.00", ""], p2: ["200.00", "2.000"], r1: ["500.00", "2.000"] });
  assert.deepEqual(setOff(rows, s), { value: { credit: 50000, debit: 50000 }, metal: { credit: 2000, debit: 2000 }, equal: true });
  assert.equal(setOff(rows, { ...s, p1: { ...EMPTY_SETTLE, value_by_money: "299.99" } }).equal, false);
  assert.ok(settleable("adjust", "5") && settleable("adjust", "-5") && !settleable("adjust", "0.00"));
  assert.equal(rowProblem("adjust", rows[2], s.r1), null);
  assert.match(rowProblem("adjust", rows[2], { ...EMPTY_SETTLE, value_by_money: "500.01" }) ?? "", /more than/);
  assert.match(rowProblem("adjust", rows[1], { ...EMPTY_SETTLE, value_by_metal: "10" }) ?? "", /does not convert/);
});

test("a row owing value one way and metal the other is set off in two entries", () => {
  const mixed = { key: "p1", ref: "Y1", remaining_value: "100.00", remaining_metal: "-3.000" };
  assert.match(rowProblem("adjust", mixed, { ...EMPTY_SETTLE, value_by_money: "10", metal_by_metal: "1" }) ?? "", /two transactions/);
  const s = fillSetOff([mixed, { key: "r1", ref: "PR1", remaining_value: "-100.00", remaining_metal: "3.000" }]);
  assert.deepEqual([s.p1.value_by_money, s.p1.metal_by_metal, s.r1.value_by_money, s.r1.metal_by_metal], ["100.00", "", "100.00", ""]);
});
