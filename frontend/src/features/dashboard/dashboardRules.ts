/**
 * Dashboard rules (Phase 3, item 12; pure, unit-tested). Dates are "YYYY-MM-DD" strings of
 * the shop's business date, handled in UTC so the machine's time zone never shifts a day.
 */

export type Period = "today" | "yesterday" | "week" | "month" | "custom";

export const PERIOD_OPTIONS: { value: Period; label: string }[] = [
  { value: "today", label: "Today" },
  { value: "yesterday", label: "Yesterday" },
  { value: "week", label: "This Week" },
  { value: "month", label: "This Month" },
  { value: "custom", label: "Custom" },
];

/** The server refuses longer periods. */
export const MAX_PERIOD_DAYS = 366;

const parse = (iso: string) => new Date(`${iso}T00:00:00Z`);
const fmt = (d: Date) => d.toISOString().slice(0, 10);

export function addDays(iso: string, n: number): string {
  const d = parse(iso);
  d.setUTCDate(d.getUTCDate() + n);
  return fmt(d);
}

/** Whole days from ``a`` to ``b`` (b − a). */
export function daysBetween(a: string, b: string): number {
  return Math.round((parse(b).getTime() - parse(a).getTime()) / 86_400_000);
}

export type PeriodRange = { ok: true; from: string; to: string } | { ok: false; message: string };

/** The dates of a period. A week starts on Monday; This Week and This Month end today. */
export function periodRange(period: Period, today: string, custom?: readonly [string | null, string | null] | null): PeriodRange {
  switch (period) {
    case "today": return { ok: true, from: today, to: today };
    case "yesterday": { const y = addDays(today, -1); return { ok: true, from: y, to: y }; }
    case "week": return { ok: true, from: addDays(today, -((parse(today).getUTCDay() + 6) % 7)), to: today };
    case "month": return { ok: true, from: `${today.slice(0, 8)}01`, to: today };
    case "custom": {
      const [from, to] = custom ?? [null, null];
      if (!from || !to) return { ok: false, message: "Choose the From and To dates." };
      if (from > to) return { ok: false, message: "From date must be on or before To date." };
      if (to > today) return { ok: false, message: "To date cannot be after today." };
      if (daysBetween(from, to) + 1 > MAX_PERIOD_DAYS) {
        return { ok: false, message: `Choose a period of at most ${MAX_PERIOD_DAYS} days.` };
      }
      return { ok: true, from, to };
    }
  }
}

export interface RatePoint { date: string; rate: number }

/**
 * Least-squares straight line through the recorded rates (x = days since the first point).
 * null with fewer than two distinct days: there is nothing to draw a trend from.
 */
export function linearTrend(points: readonly RatePoint[]): { slope: number; intercept: number } | null {
  if (points.length < 2) return null;
  const xs = points.map((p) => daysBetween(points[0].date, p.date));
  const n = xs.length;
  const mx = xs.reduce((s, x) => s + x, 0) / n;
  const my = points.reduce((s, p) => s + p.rate, 0) / n;
  const sxx = xs.reduce((s, x) => s + (x - mx) ** 2, 0);
  if (sxx === 0) return null;
  const sxy = xs.reduce((s, x, i) => s + (x - mx) * (points[i].rate - my), 0);
  const slope = sxy / sxx;
  return { slope, intercept: my - slope * mx };
}

/**
 * The trend line continued ``days`` days past the last recorded rate: an ESTIMATE from the
 * past 30 days only (the screen labels it so), never a forecast of the market.
 */
export function trendEstimate(points: readonly RatePoint[], days = 7): RatePoint[] | null {
  const line = linearTrend(points);
  if (!line) return null;
  const last = points[points.length - 1].date;
  const base = daysBetween(points[0].date, last);
  return Array.from({ length: days + 1 }, (_, i) => ({
    date: addDays(last, i),
    rate: Math.round((line.intercept + line.slope * (base + i)) * 100) / 100,
  }));
}

/** Change from the previous recorded rate to the latest (amount and %), or null. */
export function rateChange(latest: number | null, previous: number | null): { amount: number; pct: number } | null {
  if (latest === null || previous === null || !(previous > 0)) return null;
  const amount = Math.round((latest - previous) * 100) / 100;
  return { amount, pct: Math.round((amount / previous) * 10_000) / 100 };
}

/** One entry of the scrolling rate strip. A purity without today's rate says so; no
 *  earlier day's rate is ever shown in its place. */
export function rateStripText(row: { group_name: string; purity_label: string; rate_per_gram: string | null }): string {
  const name = `${row.group_name} ${row.purity_label}`;
  if (row.rate_per_gram === null) return `${name}: Rate Not Set`;
  return `${name}: ₹${Number(row.rate_per_gram).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}/g`;
}

/** The Expected MC Markup note (owner 2026-12-09): which pieces are in the figure and which
 *  are left out, so the limitation is never hidden. Mirrors dashboard/service.py `_stock`. */
export function markupNote(m: { pieces_with_sale_mc: number; pieces_without_sale_mc: number; pieces_percent_mc: number }): string {
  const parts = [`Sale MC minus Purchase MC over the ${m.pieces_with_sale_mc} piece(s) in stock whose making charges can be calculated now (MC Type /gm or /pcs; pieces bought at a Piece Rate have no making charges).`];
  if (m.pieces_percent_mc > 0) {
    parts.push(`${m.pieces_percent_mc} piece(s) with MC Type % are not included: their Sale MC amount can only be calculated at sale.`);
  }
  if (m.pieces_without_sale_mc > 0) parts.push(`${m.pieces_without_sale_mc} piece(s) have no Sale MC set and are not included.`);
  parts.push("Expected, not a profit figure.");
  return parts.join(" ");
}

/** One table row per payment mode: Sales money (received, refunded) beside Dealer Transaction
 *  money (received, paid), in the server's mode order (Sales modes first); a section the user
 *  cannot see is null. Amounts stay strings as the server rounded them. */
export interface PaymentModeLine {
  mode: string;
  sales: { received: string; paid: string; net: string } | null;
  dealer: { received: string; paid: string; net: string } | null;
}

type ModeMoney = { mode: string; received: string; paid: string; net: string };

export function paymentModeLines(p: { sales: ModeMoney[] | null; dealer_transactions: ModeMoney[] | null }): PaymentModeLine[] {
  const modes: string[] = [];
  for (const r of [...(p.sales ?? []), ...(p.dealer_transactions ?? [])]) if (!modes.includes(r.mode)) modes.push(r.mode);
  const zero = { received: "0.00", paid: "0.00", net: "0.00" };
  const pick = (rows: ModeMoney[] | null, mode: string) => {
    if (!rows) return null;
    const r = rows.find((x) => x.mode === mode);
    return r ? { received: r.received, paid: r.paid, net: r.net } : zero;
  };
  return modes.map((mode) => ({ mode, sales: pick(p.sales, mode), dealer: pick(p.dealer_transactions, mode) }));
}
