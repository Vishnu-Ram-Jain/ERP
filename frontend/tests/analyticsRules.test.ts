/** Business analytics rules (ERP-DEV-098 Phases 1–3; docs/ANALYTICS_MODULE.md §3.4). */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  TREND_BASIS, changeLabel, comparisonNote, grams, headline, monthLabel, monthNetProfit, periodLabel, profitCoverage,
  ratePerDay, sharedRecordNote,
  shortInr, trendRange, weekLabel, type Comparison, type Coverage,
} from "../src/features/analytics/analyticsRules.ts";

const TODAY = "2027-06-27"; // a Sunday

test("Trends periods: weeks from Monday, months, the financial year from 1 April", () => {
  assert.deepEqual(trendRange("week", TODAY), { ok: true, from: "2027-06-21", to: TODAY });
  assert.deepEqual(trendRange("last_week", TODAY), { ok: true, from: "2027-06-14", to: "2027-06-20" });
  assert.deepEqual(trendRange("month", TODAY), { ok: true, from: "2027-06-01", to: TODAY });
  assert.deepEqual(trendRange("last_month", TODAY), { ok: true, from: "2027-05-01", to: "2027-05-31" });
  assert.deepEqual(trendRange("last_month", "2027-03-10"), { ok: true, from: "2027-02-01", to: "2027-02-28" });
  assert.deepEqual(trendRange("last_month", "2027-01-05"), { ok: true, from: "2026-12-01", to: "2026-12-31" });
  assert.deepEqual(trendRange("fy", TODAY), { ok: true, from: "2027-04-01", to: TODAY });
  assert.deepEqual(trendRange("fy", "2027-03-31"), { ok: true, from: "2026-04-01", to: "2027-03-31" });
  assert.equal(trendRange("custom", TODAY, [null, null]).ok, false);
});

test("each button asks for its calendar-aligned comparison (owner 2026-12-27)", () => {
  assert.deepEqual(TREND_BASIS, { week: "week", last_week: "week", month: "month", last_month: "month", fy: "fy", custom: "custom" });
});

test("a change is worded from the backend's direction; within ±5 % is about the same", () => {
  const inr = (v: string | number) => `₹${v}`;
  assert.deepEqual(changeLabel({ value: "642300", previous: "573500", change_pct: "12.00", direction: "up" }, inr),
    { text: "▲ 12% (₹573500)", tone: "up" });
  assert.deepEqual(changeLabel({ value: 36, previous: 40, change_pct: "-9.50", direction: "down" }, String),
    { text: "▼ 9.5% (40)", tone: "down" });
  assert.deepEqual(changeLabel({ value: "100", previous: "103", change_pct: "-2.91", direction: "same" }, inr),
    { text: "about the same (₹103)", tone: "same" });
  assert.equal(changeLabel({ value: "100", previous: null, change_pct: null, direction: null }, inr), null);
});

const cov = (start: string | null, days = 13, early = true): Coverage => ({ records_start: start, days, complete_weeks: 1, early });
const cmp = (state: Comparison["state"], early = true): Comparison => ({ state, date_from: "2027-05-01", date_to: "2027-05-27", early });

test("no comparison before the records start; early observations are labelled", () => {
  assert.equal(comparisonNote(cmp("no_history"), cov("2026-12-15")), "No comparison yet: Silvix records start on 15-12-2026.");
  assert.equal(comparisonNote(cmp("no_history"), cov(null, 0)), "No bills yet.");
  assert.equal(comparisonNote(cmp("too_few"), cov("2026-12-15")), "Too few sales to compare.");
  assert.equal(comparisonNote(cmp("ok"), cov("2026-12-15")), "Early observation · based on 13 days since 15-12-2026.");
  assert.equal(comparisonNote(cmp("ok", false), cov("2026-12-15", 200, false)), null);
});

test("the headline says only what the figures below it support", () => {
  const sales = (direction: string | null, pct: string | null, bills = 12) => ({
    net_sales: { value: "642300.00", previous: direction ? "573500.00" : null, change_pct: pct, direction },
    bills: { value: bills }, average_bill: { value: "4200.00" },
  });
  assert.equal(headline({ comparison: cmp("no_history"), coverage: cov("2026-12-15"), sales: sales(null, null) }),
    "₹6.42 lakh of net sales from 12 bills. There is not enough history yet to say whether sales are rising or falling.");
  assert.equal(headline({ comparison: cmp("ok", false), coverage: cov("2026-12-15", 200, false), sales: sales("up", "12.00") }),
    "Sales are up 12% on the previous period: ₹6.42 lakh of net sales from 12 bills.");
  assert.match(headline({ comparison: cmp("ok"), coverage: cov("2026-12-15"), sales: sales("same", "1.00") })!,
    /^Sales are about the same as the previous period: .* This is an early observation/);
  assert.equal(headline({ comparison: cmp("too_few"), coverage: cov("2026-12-15"), sales: sales(null, null, 1) }),
    "₹6.42 lakh of net sales from 1 bill. Too few sales to compare with the previous period.");
  assert.equal(headline({ comparison: cmp("no_history"), coverage: cov("2026-12-15"), sales: sales(null, null, 0) }), "No bills in this period.");
  assert.equal(headline({ comparison: cmp("no_history"), coverage: cov("2026-12-15"), sales: null }), null);
});

test("short money and period labels", () => {
  assert.equal(shortInr("642300.00"), "₹6.42 lakh");
  assert.equal(shortInr("48200.40"), "₹48,200");
  assert.equal(shortInr("-1250"), "−₹1,250");
  assert.equal(periodLabel("2027-05-01", "2027-05-27"), "1–27 May 2027");
  assert.equal(periodLabel("2027-06-27", "2027-06-27"), "27-06-2027");
  assert.equal(periodLabel("2026-12-28", "2027-01-03"), "28-12-2026 to 03-01-2027");
});

test("Phase 2 labels: grams, months, week spans", () => {
  assert.equal(grams("1234.5"), "1,234.500 g");
  assert.equal(monthLabel("2026-12"), "Dec 2026");
  assert.equal(weekLabel("2026-12-21", "2026-12-27"), "21–27 Dec");
  assert.equal(weekLabel("2026-12-28", "2027-01-03"), "28 Dec – 3 Jan");
  assert.equal(weekLabel("2026-12-27", "2026-12-27"), "27 Dec");
});

test("Silver rate: every day of the period, a day without a rate stays a gap", () => {
  const pts = [{ date: "2026-12-25", rate: "250.00" }, { date: "2026-12-27", rate: "252.50" }];
  assert.deepEqual(ratePerDay(pts, "2026-12-24", "2026-12-27"), [null, 250, null, 252.5]);
  assert.deepEqual(ratePerDay([], "2026-12-27", "2026-12-27"), [null]);
});

test("Walk-in check: a busy record is named, never left out", () => {
  assert.equal(sharedRecordNote(null), null);
  const note = sharedRecordNote({ name: "Counter", code: "C1", bills: 30, share_pct: "30.00" }) ?? "";
  assert.match(note, /^Counter \(C1\) has 30 bills, 30\.00% of the period's customer bills\./);
  assert.match(note, /counted as one/);
});

test("Profit display rule: known-cost label, bills left out are counted, not costed at 0", () => {
  assert.equal(profitCoverage({ coverage_pct: "100.00", incomplete_bills: 0, incomplete_net_sales: "0.00" }),
    "On bills with known cost: 100.00% of net sales.");
  const part = profitCoverage({ coverage_pct: "79.99", incomplete_bills: 3, incomplete_net_sales: "2001.00" });
  assert.match(part, /^On bills with known cost: 79\.99% of net sales\. 3 bill\(s\) \(₹2,001\.00 of net sales\) have no known cost/);
  assert.match(part, /not counted as cost 0/);
});

test("A month's net profit only when all its bills have a known cost", () => {
  assert.equal(monthNetProfit({ incomplete_bills: 0, net_profit: "2500.00" }), "2500.00");
  assert.equal(monthNetProfit({ incomplete_bills: 1, net_profit: "2500.00" }), null);
});
