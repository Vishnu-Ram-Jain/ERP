/** Business analytics rules (ERP-DEV-098 Phases 1–4; docs/ANALYTICS_MODULE.md §3.4). */
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  CONFIDENCE_TEXT, TREND_BASIS, changeLabel, comparisonNote, aboutDays, forecastDetails, noSaleText, rangeText, reliabilityText, stockSignals, waitingText, grams, headline, monthLabel, monthNetProfit, periodLabel, profitCoverage,
  ratePerDay, sharedRecordNote,
  shortInr, trendRange, weekLabel, type Comparison, type Coverage,
  FORECAST_UNAVAILABLE_TEXT, NOT_RECONCILED, P3_UNAVAILABLE_TEXT, forecastProblem, retryForecast,
  INSIGHTS_NOTE, INSIGHTS_UNAVAILABLE_TEXT, NA8_BASIS_TEXT, hideInsight, insightCounts, insightText, insightTitle,
  insightWaitingText, insightsProblem, isHidden, pruneHidden,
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

test("Forecast: a waiting card says what it needs, what exists and from when", () => {
  assert.equal(waitingText({ state: "waiting", needs: "8 complete weeks", has: "2 complete week(s)", available_from: "2027-02-08" }),
    "Needs more sales history: 8 complete weeks of records (so far 2 complete week(s)). Expected from 08-02-2027.");
  assert.match(waitingText({ state: "waiting", needs: "8 complete weeks", has: "0 complete week(s)", available_from: null }),
    /Expected after the first bill\.$/);
  assert.equal(waitingText({ state: "not_available", needs: "the dealers' delivery times", has: "a later update", available_from: null }),
    "Coming in a later update. It will need the dealers' delivery times.");
});

const Q = { method: "baseline", selection: "baseline_only", horizon_steps: 1, step: "week", selection_origins: 0,
  evaluation_origins: 4, method_select_wape_pct: null, baseline_select_wape_pct: null, wape_pct: "38.46", inside: 1,
  tested: 1, confidence: "low" };
const TECH = /WAPE|Holt|holdout|origin|baseline|horizon|validation|interval|coverage|α|β|model/i;

test("Forecast: the main sentence is plain business language for each confidence state", () => {
  assert.equal(reliabilityText(Q), "Based on recent sales. There is not enough past information yet to establish whether "
    + "a more advanced estimate would be more reliable, so treat this as a rough guide.");
  const held = { ...Q, selection: "holdout", selection_origins: 12, evaluation_origins: 12 };
  assert.equal(reliabilityText({ ...held, confidence: "high" }), "Based on recent sales. Recent sales have followed a fairly "
    + "consistent pattern and past estimates like this were usually close, so this estimate is relatively reliable.");
  assert.equal(reliabilityText({ ...held, method: "holt", horizon_steps: 4, confidence: "medium" }),
    "Based on the recent trend in sales. Past estimates like this were mostly close, but the actual figure may differ somewhat.");
  assert.equal(reliabilityText({ ...held, confidence: "low" }),
    "Based on recent sales. Past estimates like this were sometimes well off, so treat this as a rough guide.");
  assert.equal(reliabilityText({ ...held, method: "weekday_average", confidence: "withheld", wape_pct: "52.07" }, "bills"),
    "Past estimates like this one were often far from what actually happened, so no figure is shown. It will appear once "
    + "bill numbers follow a steadier pattern.");
  assert.match(reliabilityText({ ...held, confidence: "withheld", wape_pct: null }), /no sales in the recent periods/);
  for (const c of ["high", "medium", "low", "withheld"]) {
    for (const sel of ["holdout", "baseline_only"]) {
      for (const m of ["baseline", "holt", "weekday_average"]) {
        assert.doesNotMatch(reliabilityText({ ...Q, confidence: c, selection: sel, method: m }), TECH);
      }
    }
  }
  assert.equal(CONFIDENCE_TEXT.withheld, "Withheld");
});

test("Forecast details: method, comparison, accuracy and range check, each count named for what it counts", () => {
  const d = forecastDetails(Q);
  assert.equal(d[0], "Method used: recent average (the average of the same weekday over the last 4 weeks).");
  assert.equal(d[1], "Methods compared: not yet. A fair comparison needs at least 4 earlier and 4 later complete past "
    + "7-day estimates; there are 4 complete past 7-day estimates so far, so the recent average is used and confidence is at most Low.");
  assert.equal(d[2], "Past accuracy, checked on all 4 complete past 7-day estimates: off by 38.46% overall (aggregate forecast "
    + "error across the complete forecast periods, weighted by actual sales volume: busier periods count more).");
  assert.equal(d[3], "Likely-range check: 1 of 1 individual 7-day total from those estimates fell inside the range that would "
    + "have been shown at the time. A figure is checked only once at least 3 earlier estimates exist to set its range, so "
    + "the earliest ones are not checked.");
  assert.match(d[4], /^Confidence: High when off by 15% or less/);
  const weeks = forecastDetails({ ...Q, method: "holt", selection: "holdout", horizon_steps: 4, selection_origins: 6,
    evaluation_origins: 6, method_select_wape_pct: "0.00", baseline_select_wape_pct: "4.10", wape_pct: "0.00", inside: 24,
    tested: 24, confidence: "high" });
  assert.equal(weeks[0], "Method used: recent trend (a smoothed trend of past weeks).");
  assert.equal(weeks[1], "Methods compared on the 6 earlier complete past 4-week estimates: the recent trend was off by 0.00% "
    + "and the recent average by 4.10%, so the recent trend was chosen.");
  assert.match(weeks[2], /^Past accuracy, checked on the 6 later complete past 4-week estimates that the comparison did not use: off by 0\.00% overall/);
  assert.match(weeks[3], /^Likely-range check: 24 of 24 individual weekly figures from those estimates/);
  const months = forecastDetails({ ...Q, selection: "holdout", horizon_steps: 3, step: "month", selection_origins: 9,
    evaluation_origins: 8, method_select_wape_pct: "25.25", baseline_select_wape_pct: "18.73", tested: 0, inside: 0 }, "bills");
  assert.match(months[1], /recent trend was off by 25\.25% and the recent average by 18\.73%, so the recent average was chosen\.$/);
  assert.match(months[2], /weighted by actual bill numbers/);
  assert.match(months[3], /^Likely-range check: not possible yet/);
});

test("Forecast: days without sales are stated, never called closed", () => {
  const days = [{ day: "2027-01-04", no_sale_weeks: 0, weeks_seen: 8 }, { day: "2027-01-05", no_sale_weeks: 6, weeks_seen: 8 },
    { day: "2027-01-10", no_sale_weeks: 8, weeks_seen: 8 }];
  assert.equal(noSaleText(days), "No sale was recorded on 6 of the last 8 Tuesdays, 8 of the last 8 Sundays. Those days are "
    + "counted as zero sales, so the estimate does not assume the shop was closed.");
  assert.equal(noSaleText([days[0]]), "");
  assert.equal(rangeText({ low: "6000.00", high: "6000.00" }, (v) => v), "");
  assert.equal(rangeText({ low: "3.30", high: "9.70" }, (v) => v), "likely between 3.30 and 9.70");
});

test("Stock signals: owner wording; 30-day target and three separate 90-day signals; nothing slow too early", () => {
  const base = { pace: "ok", sold: 28, days_of_cover: "19.43", may_run_out: false, no_recent_sale: false,
    slow_share_high: false, slow_to_clear: false, slow_share_pct: null as string | null, no_sale_since_go_live: false };
  const text = (r: typeof base) => stockSignals(r, 30, 90).map((x) => `${x.tone}: ${x.text}`);
  assert.deepEqual(text({ ...base, may_run_out: true }), ["low: Stock may run low in approximately 19 days (aim: at least 30 days)"]);
  assert.deepEqual(text({ ...base, no_recent_sale: true }), ["slow: No sale recorded for this category in the last 90 days"]);
  assert.deepEqual(text({ ...base, slow_share_high: true, slow_share_pct: "42.86" }),
    ["slow: 43% of available pieces have been in stock for 90 days or more"]);
  assert.deepEqual(text({ ...base, slow_share_high: true, slow_share_pct: "30.40" }),
    ["slow: 30.4% of available pieces have been in stock for 90 days or more"]);           // never shown as a bare "30%"
  assert.deepEqual(text({ ...base, slow_to_clear: true }),
    ["slow: Current stock may take more than six months to sell at the recent sales pace"]);
  assert.equal(text({ ...base, no_recent_sale: true, slow_share_high: true, slow_share_pct: "100.00", slow_to_clear: true }).length, 3);
  assert.deepEqual(text({ ...base, pace: "waiting", sold: 0, no_sale_since_go_live: true }), ["info: No sale recorded since Silvix go-live"]);
  assert.deepEqual(text({ ...base, pace: "too_few_sales", sold: 4 }), ["info: Too few recent sales to judge the pace (4 sold)"]);
  assert.deepEqual(text(base), []);
  assert.equal(aboutDays("420.00"), "420 days");
  assert.equal(aboutDays(null), "");
});

test("Forecast reconciliation failure (409 not_reconciled): a business message, never the raw server text", () => {
  const p = forecastProblem({ status: 409, reason: NOT_RECONCILED, message: "server text" });
  assert.deepEqual(p, { type: "warning", message: "Forecasts are temporarily unavailable", description: FORECAST_UNAVAILABLE_TEXT, reconciled: false });
  assert.ok(!FORECAST_UNAVAILABLE_TEXT.includes("409") && !/conflict|error/i.test(FORECAST_UNAVAILABLE_TEXT));
  assert.match(FORECAST_UNAVAILABLE_TEXT, /other dashboard tabs are not affected/);
});

test("Other Forecast failures keep their existing message (another 409, a 403, a 500, no answer)", () => {
  for (const status of [409, 403, 500, undefined]) {
    assert.deepEqual(forecastProblem({ status, reason: status === 409 ? "other" : undefined, message: "As before" }),
      { type: "error", message: "As before", reconciled: true });
  }
});

test("Forecast retries once only without an answer or on a 5xx; never a 4xx such as the reconciliation 409", () => {
  assert.equal(retryForecast(0, 409), false);
  assert.equal(retryForecast(0, 403), false);
  assert.equal(retryForecast(0, 500), true);
  assert.equal(retryForecast(0, undefined), true);
  assert.equal(retryForecast(1, 500), false);   // one retry at most: no loop
  assert.equal(retryForecast(1, undefined), false);
});

test("P3 unavailable text says the chart is withheld, why, and that the other purchase figures stand", () => {
  assert.match(P3_UNAVAILABLE_TEXT, /^This chart is temporarily unavailable/);
  assert.match(P3_UNAVAILABLE_TEXT, /could not be reconciled with the Purchase and Sales reports/);
  assert.match(P3_UNAVAILABLE_TEXT, /other purchase figures are not affected/);
});

// ------------------------------------------------------------------ Phase 5: Suggestions (ANALYTICS_MODULE §9)
const line = (rule: string, figures: Record<string, string | number | boolean | null>, kind = "fact") => ({ rule, kind, figures });

test("category insights: a change with its figures, and no sales as a plain fact without a percentage", () => {
  assert.deepEqual(insightText(line("GW1", {
    value_earlier: "10000.00", value_latest: "15000.00", pieces_earlier: 100, pieces_latest: 100, change_pct: "50.00",
  })), ["₹15,000 (100 pieces) in the last 4 weeks, up 50.00% from ₹10,000 (100 pieces) in the 4 weeks before."]);
  assert.match(insightText(line("NA1", { value_earlier: "15000", value_latest: "10000", pieces_earlier: 100,
    pieces_latest: 90, change_pct: "-33.33" }))[0], /down 33\.33% from ₹15,000/);
  const none = insightText(line("NA1", { no_sales: true, value_earlier: "51900.10", pieces_earlier: 14 }));
  assert.deepEqual(none, ["No sales recorded for this category in the last four complete weeks.",
    "₹51,900 (14 pieces) in the 4 weeks before."]);
  assert.ok(!none.join(" ").includes("%"));
  assert.deepEqual(insightText(line("NA1", { available: 0 })), ["None of this category is available to sell now."]);
});

test("shop sales: the largest part keeps its sign; without customer bills only the customer and dealer changes", () => {
  const t = insightText(line("NA13", {
    net_earlier: "120000", net_latest: "100000", bills_earlier: 50, bills_latest: 40, change_pct: "-16.67",
    bills_part: "-21000.00", average_part: "-9000.00", dealer_part: "10000.00", customer_change: "-30000.00",
    largest: "bills", largest_value: "-21000.00",
  }));
  assert.equal(t[0], "Net sales ₹1.00 lakh on 40 bills in the last 4 weeks, down 16.67% from ₹1.20 lakh on 50 bills.");
  assert.equal(t[1], "Largest part: −₹21,000 from the number of customer bills (customer bills −₹21,000, average bill "
    + "−₹9,000, dealer bills +₹10,000).");
  assert.equal(insightText(line("GW2", { net_earlier: "1000", net_latest: "3000", bills_earlier: 20, bills_latest: 25,
    change_pct: "200.00", customer_change: "800.00", dealer_part: "1200.00", largest: null }))[1],
  "Customer bills +₹800, dealer bills +₹1,200.");
});

test("discount, margin, NA8 and the current-position lines", () => {
  assert.equal(insightText(line("NA6", { share_earlier: "5.00", share_latest: "6.50", points: "1.50" }))[0],
    "Discounts were 6.50% of the bills' value before discount in the last 4 weeks, up 1.50 points from 5.00%.");
  assert.match(insightText(line("NA7", { margin_earlier: "34.00", margin_latest: "30.00", points: "-4.00",
    coverage_earlier: "95.00", coverage_latest: "99.01" }))[0], /^Gross margin 30\.00% in the last 4 weeks, down 4\.00 points/);
  assert.equal(insightText(line("NA8", { month: "2026-11", bought: "1500.500", returned: "100.000", net_bought: "1400.500",
    sold: "1200.000", over_pct: "16.71", bills: 25, pieces: 22 }))[0],
  "Nov 2026: bought 1,500.500 g, returned 100.000 g, net 1,400.500 g; sold 1,200.000 g (22 pieces on 25 bills). "
    + "Net bought is 16.71% more than sold.");
  assert.match(NA8_BASIS_TEXT, /transaction date.*return date.*current weight/);
  assert.match(insightText(line("NA2a", { available: 296, days_of_cover: "25.06", per_week: "82.67",
    cover_target_days: 30 }, "estimate"))[0], /would last about 25 days/);
  assert.equal(insightText(line("NA4", { last_sale: null, available: 87, slow_moving_days: 90 }))[0],
    "No sale recorded in the last 90 days; 87 pieces available.");
  assert.equal(insightText(line("NA9", { value: "1200", bills: 12, over_90_bills: 0, over_90_value: "0", as_of: "2026-12-29" }))[0],
    "₹1,200 on 12 bills is more than 30 days overdue, as of 29-12-2026.");
  assert.equal(insightText(line("NA11", { customers: 1, inactive_days: 120 }))[0],
    "1 regular customer: no active bill or other recorded activity in the last 120 days.");
  assert.deepEqual(insightText(line("UNKNOWN", {})), []);
});

test("titles, waiting entries, the panel texts", () => {
  assert.equal(insightTitle({ key: "needs_attention:category:Rings", subject: "Rings" }), "Rings");
  assert.equal(insightTitle({ key: "going_well:shop:shop", subject: "shop" }), "Shop sales");
  assert.equal(insightWaitingText({ key: "bought", rules: ["NA8"], needs: "2 complete months", available_from: "2027-03-01" }),
    "Bought more than sold: needs 2 complete months; from 01-03-2027.");
  assert.match(insightWaitingText({ key: "margin", rules: [], needs: "8 complete weeks", available_from: null }), /after the first bill/);
  assert.match(INSIGHTS_NOTE, /^A missing card does not mean nothing changed/);
  assert.deepEqual(insightsProblem(409), { type: "warning", message: INSIGHTS_UNAVAILABLE_TEXT });
  assert.equal(insightsProblem(500).type, "error");
});

test("Hide for 4 weeks, and the Trends counts exclude hidden cards", () => {
  const h = hideInsight({}, "needs_attention:dues:dues", "2026-12-29");
  assert.deepEqual(h, { "needs_attention:dues:dues": "2027-01-26" });
  assert.ok(isHidden(h, "needs_attention:dues:dues", "2027-01-25"));
  assert.ok(!isHidden(h, "needs_attention:dues:dues", "2027-01-26"));
  assert.deepEqual(pruneHidden(h, "2027-01-26"), {});
  const ins = { today: "2026-12-29", going_well: [{ key: "a" }], needs_attention: [{ key: "needs_attention:dues:dues" }, { key: "b" }] };
  assert.deepEqual(insightCounts(ins, h), { goingWell: 1, needsAttention: 1 });
  assert.deepEqual(insightCounts(ins, {}), { goingWell: 1, needsAttention: 2 });
});
