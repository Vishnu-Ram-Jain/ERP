/** Dashboard rules (Phase 3, item 12). */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addDays, linearTrend, markupNote, paymentModeLines, periodRange, rateChange, rateStripText, trendEstimate,
} from "../src/features/dashboard/dashboardRules.ts";

const TODAY = "2026-12-09"; // a Wednesday

test("periods end today; a week starts on Monday", () => {
  assert.deepEqual(periodRange("today", TODAY), { ok: true, from: TODAY, to: TODAY });
  assert.deepEqual(periodRange("yesterday", TODAY), { ok: true, from: "2026-12-08", to: "2026-12-08" });
  assert.deepEqual(periodRange("week", TODAY), { ok: true, from: "2026-12-07", to: TODAY });
  assert.deepEqual(periodRange("week", "2026-12-07"), { ok: true, from: "2026-12-07", to: "2026-12-07" });
  assert.deepEqual(periodRange("week", "2026-12-13"), { ok: true, from: "2026-12-07", to: "2026-12-13" }); // Sunday
  assert.deepEqual(periodRange("month", TODAY), { ok: true, from: "2026-12-01", to: TODAY });
  assert.deepEqual(periodRange("yesterday", "2026-03-01"), { ok: true, from: "2026-02-28", to: "2026-02-28" });
});

test("a custom period is validated", () => {
  assert.equal(periodRange("custom", TODAY, [null, TODAY]).ok, false);
  assert.match((periodRange("custom", TODAY, ["2026-12-05", "2026-12-01"]) as { message: string }).message, /on or before/);
  assert.match((periodRange("custom", TODAY, ["2026-12-01", "2026-12-10"]) as { message: string }).message, /after today/);
  assert.match((periodRange("custom", TODAY, [addDays(TODAY, -366), TODAY]) as { message: string }).message, /366/);
  assert.deepEqual(periodRange("custom", TODAY, [addDays(TODAY, -365), TODAY]), { ok: true, from: addDays(TODAY, -365), to: TODAY });
});

test("trend line and its Estimate", () => {
  const pts = [{ date: "2026-12-01", rate: 100 }, { date: "2026-12-03", rate: 104 }, { date: "2026-12-05", rate: 108 }];
  const line = linearTrend(pts)!;
  assert.equal(line.slope, 2);
  assert.equal(line.intercept, 100);
  const est = trendEstimate(pts, 2)!;
  assert.deepEqual(est, [{ date: "2026-12-05", rate: 108 }, { date: "2026-12-06", rate: 110 }, { date: "2026-12-07", rate: 112 }]);
  assert.equal(trendEstimate([pts[0]]), null);       // one day: nothing to draw
  assert.equal(linearTrend([]), null);
});

test("change from the previous recorded rate", () => {
  assert.deepEqual(rateChange(252.5, 250), { amount: 2.5, pct: 1 });
  assert.deepEqual(rateChange(245, 250), { amount: -5, pct: -2 });
  assert.equal(rateChange(250, null), null);
  assert.equal(rateChange(null, 250), null);
});

test("the rate strip never substitutes an earlier rate", () => {
  assert.equal(rateStripText({ group_name: "Silver", purity_label: "92.5", rate_per_gram: null }), "Silver 92.5: Rate Not Set");
  assert.equal(rateStripText({ group_name: "Silver", purity_label: "99.9", rate_per_gram: "1250" }), "Silver 99.9: ₹1,250.00/g");
});

test("the markup note says which pieces are in the figure and discloses those left out", () => {
  const all = markupNote({ pieces_with_sale_mc: 4, pieces_without_sale_mc: 1, pieces_percent_mc: 2 });
  assert.match(all, /over the 4 piece\(s\) in stock whose making charges can be calculated now \(MC Type \/gm or \/pcs; pieces bought at a Piece Rate have no making charges\)/);
  assert.match(all, /2 piece\(s\) with MC Type % are not included: their Sale MC amount can only be calculated at sale/);
  assert.match(all, /1 piece\(s\) have no Sale MC set and are not included/);
  assert.match(all, /Expected, not a profit figure\.$/);
  const clean = markupNote({ pieces_with_sale_mc: 3, pieces_without_sale_mc: 0, pieces_percent_mc: 0 });
  assert.doesNotMatch(clean, /not included/);
});

test("payments by mode: one line per mode, Sales beside Dealer Transactions (owner 2026-12-17)", () => {
  const row = (mode: string, received: string, paid: string) => ({ mode, received, paid, net: (Number(received) - Number(paid)).toFixed(2) });
  const lines = paymentModeLines({
    sales: [row("Cash", "500.00", "0.00"), row("UPI", "300.00", "100.00")],
    dealer_transactions: [row("Cash", "0.00", "200.00"), row("Bank Transfer", "250.00", "0.00")],
  });
  assert.deepEqual(lines.map((l) => l.mode), ["Cash", "UPI", "Bank Transfer"]);
  assert.deepEqual(lines[0], { mode: "Cash", sales: { received: "500.00", paid: "0.00", net: "500.00" }, dealer: { received: "0.00", paid: "200.00", net: "-200.00" } });
  assert.deepEqual(lines[1].dealer, { received: "0.00", paid: "0.00", net: "0.00" });   // a mode one side never used
  assert.deepEqual(lines[2].sales, { received: "0.00", paid: "0.00", net: "0.00" });
  // A section the user cannot see stays null.
  const salesOnly = paymentModeLines({ sales: [row("Cash", "1.00", "0.00")], dealer_transactions: null });
  assert.deepEqual(salesOnly, [{ mode: "Cash", sales: { received: "1.00", paid: "0.00", net: "1.00" }, dealer: null }]);
});
