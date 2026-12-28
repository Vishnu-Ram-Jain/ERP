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
