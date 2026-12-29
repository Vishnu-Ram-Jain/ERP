/**
 * Business analytics (ERP-DEV-098; docs/ANALYTICS_MODULE.md): periods, wording and formatting of
 * the Business Trends tab. Pure and unit-tested. No money arithmetic: every figure, change and
 * direction comes from the backend; this module only words and formats them.
 */
import { addDays, periodRange, type PeriodRange } from "../dashboard/dashboardRules.ts";

export type TrendPeriod = "week" | "last_week" | "month" | "last_month" | "fy" | "custom";

export const TREND_PERIOD_OPTIONS: { value: TrendPeriod; label: string }[] = [
  { value: "week", label: "This Week" },
  { value: "last_week", label: "Last Week" },
  { value: "month", label: "This Month" },
  { value: "last_month", label: "Last Month" },
  { value: "fy", label: "This FY" },
  { value: "custom", label: "Custom" },
];

export type CompareBasis = "week" | "month" | "fy" | "custom";

/** How the backend chooses the previous period for each button (ANALYTICS_MODULE §3.4 rule 1). */
export const TREND_BASIS: Record<TrendPeriod, CompareBasis> = {
  week: "week", last_week: "week", month: "month", last_month: "month", fy: "fy", custom: "custom",
};

const monthEnd = (y: number, m: number) => new Date(Date.UTC(y, m, 0)).getUTCDate(); // m: 1–12
const pad = (n: number) => String(n).padStart(2, "0");

/** The dates of a Trends period. Weeks start on Monday; the financial year on 1 April. */
export function trendRange(period: TrendPeriod, today: string,
  custom?: readonly [string | null, string | null] | null): PeriodRange {
  const y = Number(today.slice(0, 4)), m = Number(today.slice(5, 7));
  switch (period) {
    case "week": return periodRange("week", today);
    case "month": return periodRange("month", today);
    case "custom": return periodRange("custom", today, custom);
    case "last_week": {
      const monday = (periodRange("week", today) as { from: string }).from;
      return { ok: true, from: addDays(monday, -7), to: addDays(monday, -1) };
    }
    case "last_month": {
      const [py, pm] = m === 1 ? [y - 1, 12] : [y, m - 1];
      return { ok: true, from: `${py}-${pad(pm)}-01`, to: `${py}-${pad(pm)}-${pad(monthEnd(py, pm))}` };
    }
    case "fy": return { ok: true, from: `${m >= 4 ? y : y - 1}-04-01`, to: today };
  }
}

export const dmy = (iso: string) => `${iso.slice(8, 10)}-${iso.slice(5, 7)}-${iso.slice(0, 4)}`;

/** ₹ with Indian digit grouping, 2 dp (tables and cards). */
export function inr(v: string | number): string {
  return `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

/** Short money for sentences and bar labels: ₹6.42 lakh from one lakh, otherwise ₹48,200. */
export function shortInr(v: string | number): string {
  const x = Number(v);
  if (Math.abs(x) >= 100_000) return `${x < 0 ? "−" : ""}₹${(Math.abs(x) / 100_000).toFixed(2)} lakh`;
  return `${x < 0 ? "−" : ""}₹${Math.abs(x).toLocaleString("en-IN", { maximumFractionDigits: 0 })}`;
}

export interface Figure { value: string | number | null; previous?: string | number | null; change_pct?: string | null; direction?: string | null }
export interface Coverage { records_start: string | null; days: number; complete_weeks: number; early: boolean }
export interface Comparison { state: "ok" | "no_history" | "too_few"; basis?: CompareBasis; date_from: string; date_to: string; early: boolean }

export type Tone = "up" | "down" | "same";

/** "▲ 12% (₹5,73,500)", "▼ 9% (36)" or "about the same (₹2,897)"; null without a comparison. */
export function changeLabel(f: Figure, show: (v: string | number) => string): { text: string; tone: Tone } | null {
  if (!f.direction || f.change_pct == null || f.previous == null) return null;
  const prev = show(f.previous);
  if (f.direction === "same") return { text: `about the same (${prev})`, tone: "same" };
  const pct = Math.abs(Number(f.change_pct));
  const shown = pct >= 10 ? pct.toFixed(0) : pct.toFixed(1);
  return { text: `${f.direction === "up" ? "▲" : "▼"} ${shown}% (${prev})`, tone: f.direction as Tone };
}

/** Why a figure has no comparison, or the early-observation label of one that has (§3.4). */
export function comparisonNote(c: Comparison, cov: Coverage): string | null {
  if (c.state === "no_history") {
    return cov.records_start ? `No comparison yet: Silvix records start on ${dmy(cov.records_start)}.` : "No bills yet.";
  }
  if (c.state === "too_few") return "Too few sales to compare.";
  if (c.early && cov.records_start) return `Early observation · based on ${cov.days} days since ${dmy(cov.records_start)}.`;
  return null;
}

/** "1–27 May 2027" / "25-12-2026 to 27-12-2026": the period a figure is compared with. */
export function periodLabel(from: string, to: string): string {
  if (from === to) return dmy(from);
  if (from.slice(0, 7) === to.slice(0, 7)) {
    const month = new Date(`${from}T00:00:00Z`).toLocaleString("en-GB", { month: "short", timeZone: "UTC" });
    return `${Number(from.slice(8))}–${Number(to.slice(8))} ${month} ${from.slice(0, 4)}`;
  }
  return `${dmy(from)} to ${dmy(to)}`;
}

export interface HeadlineInput {
  comparison: Comparison;
  coverage: Coverage;
  sales: { net_sales: Figure; bills: Figure; average_bill: Figure } | null;
}

/** The one-sentence summary above the cards, built only from the figures shown below it. */
export function headline(t: HeadlineInput): string | null {
  const s = t.sales;
  if (!s) return null;
  const bills = Number(s.bills.value);
  if (bills === 0) {
    return t.coverage.records_start ? "No bills in this period." : "No bills yet. Figures appear after the first bill.";
  }
  const sales = `${shortInr(s.net_sales.value ?? 0)} of net sales from ${bills} bill${bills === 1 ? "" : "s"}`;
  if (t.comparison.state === "ok" && s.net_sales.direction) {
    const pct = Math.abs(Number(s.net_sales.change_pct));
    const move = s.net_sales.direction === "same" ? "about the same as the previous period"
      : `${s.net_sales.direction === "up" ? "up" : "down"} ${pct.toFixed(0)}% on the previous period`;
    const early = t.comparison.early ? " This is an early observation: the history is still short." : "";
    return `Sales are ${move}: ${sales}.${early}`;
  }
  if (t.comparison.state === "too_few") return `${sales}. Too few sales to compare with the previous period.`;
  return `${sales}. There is not enough history yet to say whether sales are rising or falling.`;
}

// ------------------------------------------------------------------ Phase 2 (labels and formatting only)
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Grams, 3 dp, Indian digit grouping. */
export function grams(v: string | number): string {
  return `${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} g`;
}

/** "2026-12" → "Dec 2026". */
export const monthLabel = (ym: string) => `${MONTHS[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}`;

/** A week span: "21–27 Dec", or "28 Dec – 3 Jan" across months, "27 Dec" for one day. */
export function weekLabel(from: string, to: string): string {
  const day = (iso: string) => String(Number(iso.slice(8, 10)));
  const mon = (iso: string) => MONTHS[Number(iso.slice(5, 7)) - 1];
  if (from === to) return `${day(from)} ${mon(from)}`;
  if (from.slice(0, 7) === to.slice(0, 7)) return `${day(from)}–${day(to)} ${mon(to)}`;
  return `${day(from)} ${mon(from)} – ${day(to)} ${mon(to)}`;
}

/** Every day of the period: the rate set that day, or null (a gap is shown, never filled). */
export function ratePerDay(points: { date: string; rate: string }[], from: string, to: string): (number | null)[] {
  const got = new Map(points.map((p) => [p.date, Number(p.rate)]));
  const out: (number | null)[] = [];
  for (let d = new Date(`${from}T00:00:00Z`); d.toISOString().slice(0, 10) <= to; d.setUTCDate(d.getUTCDate() + 1)) {
    out.push(got.get(d.toISOString().slice(0, 10)) ?? null);
  }
  return out;
}

/** The walk-in check (owner 2026-12-27): a record is flagged, never left out. */
export function sharedRecordNote(r: { name: string; code: string; bills: number; share_pct: string } | null): string | null {
  if (!r) return null;
  return `${r.name} (${r.code}) has ${r.bills} bills, ${r.share_pct}% of the period's customer bills. `
    + "If this is a shared walk-in record, several buyers are counted as one, so the number of buying customers is low.";
}

// ------------------------------------------------------------------ Phase 3 (profit display rule, §3.3)
/** The coverage line under gross profit: always named, and the bills left out are counted, not costed at 0. */
export function profitCoverage(g: { coverage_pct: string | null; incomplete_bills: number; incomplete_net_sales: string }): string {
  const base = `On bills with known cost: ${g.coverage_pct ?? "0"}% of net sales.`;
  if (g.incomplete_bills === 0) return base;
  return `${base} ${g.incomplete_bills} bill(s) (${inr(g.incomplete_net_sales)} of net sales) have no known cost; `
    + "they are left out, not counted as cost 0.";
}

/** A month's net profit only when every bill of that month has a known cost; otherwise null. */
export function monthNetProfit(m: { incomplete_bills: number; net_profit: string }): string | null {
  return m.incomplete_bills === 0 ? m.net_profit : null;
}

// ------------------------------------------------------------------ Phase 4 (Forecast & Suggestions, §5)
export const CONFIDENCE_TEXT: Record<string, string> = {
  high: "High confidence", medium: "Medium confidence", low: "Low confidence", withheld: "Withheld",
};

type ForecastQuality = {
  method: string; selection: string; horizon_steps: number; step: string; selection_origins: number;
  evaluation_origins: number; method_select_wape_pct: string | null; baseline_select_wape_pct: string | null;
  wape_pct: string | null; inside: number; tested: number; confidence: string;
};
type Measure = "sales" | "bills";

/** The owner-facing sentence under an estimate: what it is based on and how far to rely on it. It says
 *  in words what the confidence label means (§5.2 item 5); the figures behind it are in forecastDetails. */
export function reliabilityText(q: ForecastQuality, what: Measure = "sales"): string {
  const word = what === "bills" ? "bill numbers" : "sales";
  const basis = q.method === "holt" ? `Based on the recent trend in ${word}.`
    : q.method === "weekday_average" ? `Based on each weekday's recent ${word}.` : `Based on recent ${word}.`;
  if (q.confidence === "withheld") {
    return q.wape_pct === null
      ? `There were no ${what === "bills" ? "bills" : "sales"} in the recent periods used to check this estimate, so no figure is shown yet.`
      : `Past estimates like this one were often far from what actually happened, so no figure is shown. It will appear once ${word} follow a steadier pattern.`;
  }
  if (q.confidence === "high") {
    return `${basis} Recent ${word} have followed a fairly consistent pattern and past estimates like this were usually close, so this estimate is relatively reliable.`;
  }
  if (q.confidence === "medium") return `${basis} Past estimates like this were mostly close, but the actual figure may differ somewhat.`;
  return q.selection === "baseline_only"
    ? `${basis} There is not enough past information yet to establish whether a more advanced estimate would be more reliable, so treat this as a rough guide.`
    : `${basis} Past estimates like this were sometimes well off, so treat this as a rough guide.`;
}

function methodName(q: ForecastQuality): string {
  if (q.method === "holt") return `recent trend (a smoothed trend of past ${q.step}s)`;
  if (q.method === "weekday_average") return "weekday pattern (each weekday's average over the last 8 weeks)";
  if (q.horizon_steps === 1) return "recent average (the average of the same weekday over the last 4 weeks)";
  return q.step === "month" ? "recent average (the average of the last 3 months)" : "recent average (the average of the last 4 weeks)";
}

/** "How was this estimate calculated?": the method, the comparison, the past accuracy, the range check
 *  and the label rule, with each count named for what it counts (§5.2). Pooled error: busier periods
 *  count more. A complete past forecast = one whose every period has happened. */
export function forecastDetails(q: ForecastQuality, what: Measure = "sales"): string[] {
  const span = q.horizon_steps === 1 ? "7-day" : `${q.horizon_steps}-${q.step}`;
  const figures = q.horizon_steps === 1 ? "7-day totals" : `${q.step}ly figures`;
  const other = q.horizon_steps === 1 ? "weekday pattern" : "recent trend";
  const total = what === "bills" ? "bills" : "sales";
  const n = (k: number, one: string, many = `${one}s`) => `${k} ${k === 1 ? one : many}`;
  const lines = [`Method used: ${methodName(q)}.`];
  if (q.selection === "baseline_only") {
    lines.push(`Methods compared: not yet. A fair comparison needs at least 4 earlier and 4 later complete past ${span} `
      + `estimates; there ${q.evaluation_origins === 1 ? "is" : "are"} ${n(q.evaluation_origins, `complete past ${span} estimate`)} so far, `
      + "so the recent average is used and confidence is at most Low.");
  } else {
    lines.push(`Methods compared on the ${n(q.selection_origins, `earlier complete past ${span} estimate`)}: the ${other} was off by `
      + `${q.method_select_wape_pct}% and the recent average by ${q.baseline_select_wape_pct}%, so the `
      + `${q.method === "baseline" ? "recent average" : other} was chosen.`);
  }
  const checked = q.selection === "baseline_only"
    ? `Past accuracy, checked on all ${n(q.evaluation_origins, `complete past ${span} estimate`)}`
    : `Past accuracy, checked on the ${n(q.evaluation_origins, `later complete past ${span} estimate`)} that the comparison did not use`;
  lines.push(q.wape_pct === null ? `${checked}: there were no ${total} in those periods, so accuracy could not be measured.`
    : `${checked}: off by ${q.wape_pct}% overall (aggregate forecast error across the complete forecast periods, `
      + `weighted by actual ${total === "bills" ? "bill numbers" : "sales volume"}: busier periods count more).`);
  lines.push(q.tested
    ? `Likely-range check: ${q.inside} of ${n(q.tested, `individual ${figures.replace(/s$/, "")}`, `individual ${figures}`)} from those estimates `
      + "fell inside the range that would have been shown at the time. A figure is checked only once at least 3 earlier "
      + "estimates exist to set its range, so the earliest ones are not checked."
    : "Likely-range check: not possible yet; a figure can be checked only once at least 3 earlier estimates exist to set its range.");
  lines.push("Confidence: High when off by 15% or less, with at least 7 in 10 of at least 10 checked figures inside the "
    + "range and 26 or more weeks of records; Medium when off by 30% or less with at least half of at least 4 checked "
    + "figures inside; Low when off by 50% or less; Withheld above 50%.");
  return lines;
}

/** A weekday with no sales recorded in some of the last weeks, stated as it is (there is no shop calendar). */
const WEEKDAY_NAMES = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"];
export function noSaleText(days: { day: string; no_sale_weeks: number; weeks_seen: number }[]): string {
  const quiet = days.filter((x) => x.no_sale_weeks > 0)
    .map((x) => `${x.no_sale_weeks} of the last ${x.weeks_seen} ${WEEKDAY_NAMES[new Date(`${x.day}T00:00:00Z`).getUTCDay()]}`);
  return quiet.length ? `No sale was recorded on ${quiet.join(", ")}. Those days are counted as zero sales, `
    + "so the estimate does not assume the shop was closed." : "";
}

/** A waiting card's text: what it needs, what the shop has, and from when (§4). */
export function waitingText(w: { state: string; needs: string; has: string; available_from: string | null }): string {
  if (w.state === "not_available") return `Coming in ${w.has}. It will need ${w.needs}.`;
  const when = w.available_from ? ` Expected from ${dmy(w.available_from)}.` : " Expected after the first bill.";
  return `Needs more sales history: ${w.needs} of records (so far ${w.has}).${when}`;
}

export function rangeText(r: { low: string; high: string }, show: (v: string) => string): string {
  return r.low === r.high ? "" : `likely between ${show(r.low)} and ${show(r.high)}`;
}

/** Whole days for the owner ("about 19 days"); the server's figure stays exact in the details. */
export function aboutDays(v: string | null): string {
  return v === null ? "" : `${Math.round(Number(v))} days`;
}

/** The stock signals of a category in the owner's words, each its own message (owner 2026-12-28: 30-day
 *  stock target; three separate slow-moving signals from 90 days of records). Tone: "low" (may run low),
 *  "slow" (slow-moving), "info". Nothing is called slow before 90 days of records. */
export function stockSignals(r: {
  pace: string; sold: number; days_of_cover: string | null; may_run_out: boolean; no_recent_sale: boolean;
  slow_share_high: boolean; slow_to_clear: boolean; slow_share_pct: string | null; no_sale_since_go_live: boolean;
}, targetDays: number, slowDays: number): { text: string; tone: "low" | "slow" | "info" }[] {
  const out: { text: string; tone: "low" | "slow" | "info" }[] = [];
  if (r.may_run_out) out.push({ tone: "low", text: `Stock may run low in approximately ${aboutDays(r.days_of_cover)} (aim: at least ${targetDays} days)` });
  if (r.no_recent_sale) out.push({ tone: "slow", text: `No sale recorded for this category in the last ${slowDays} days` });
  if (r.slow_share_high) {
    const pct = Number(r.slow_share_pct);
    out.push({ tone: "slow", text: `${Math.round(pct) === 30 ? pct.toFixed(1) : Math.round(pct)}% of available pieces have been in stock for ${slowDays} days or more` });
  }
  if (r.slow_to_clear) out.push({ tone: "slow", text: "Current stock may take more than six months to sell at the recent sales pace" });
  if (r.no_sale_since_go_live) out.push({ tone: "info", text: "No sale recorded since Silvix go-live" });
  if (r.pace === "too_few_sales") out.push({ tone: "info", text: `Too few recent sales to judge the pace (${r.sold} sold)` });
  return out;
}

/** A dashboard figure withheld because it did not add up to its report's total (docs/ANALYTICS_MODULE.md §6.3). */
export const NOT_RECONCILED = "not_reconciled";
export const P3_UNAVAILABLE_TEXT =
  "This chart is temporarily unavailable: its monthly figures could not be reconciled with the Purchase and Sales "
  + "reports, so they are not shown. The other purchase figures are not affected. Please report this.";
export const FORECAST_UNAVAILABLE_TEXT =
  "The daily sales used for the estimates could not be reconciled with the Sales report, so no estimate is shown. "
  + "The other dashboard tabs are not affected. Please report this.";

/** What the Forecast tab shows for a failed request: a business message for a reconciliation failure,
 *  otherwise the server's message, as before. */
export function forecastProblem(e: { status?: number; reason?: string; message: string }): {
  type: "warning" | "error"; message: string; description?: string; reconciled: boolean;
} {
  if (e.status === 409 && e.reason === NOT_RECONCILED)
    return { type: "warning", message: "Forecasts are temporarily unavailable", description: FORECAST_UNAVAILABLE_TEXT, reconciled: false };
  return { type: "error", message: e.message, reconciled: true };
}

/** Forecast retries: once, and only when there was no answer or a server failure (5xx). A refusal (4xx),
 *  such as a reconciliation failure, is final until the owner presses Refresh. */
export function retryForecast(failures: number, status?: number): boolean {
  return failures < 1 && (status === undefined || status >= 500);
}
