/**
 * Report periods (owner 2026-12-18). The check is the dashboard's (periodRange "custom", which
 * mirrors backend dashboard.check_period): From on or before To, To not after today, at most
 * 366 days. Presets (owner 2026-12-19): Today, Yesterday, This Week (Monday to today, the
 * dashboard's week), This Month, Last Month, This FY (April to March) so far; anything else is Custom.
 */
import { addDays, periodRange } from "../dashboard/dashboardRules.ts";

export interface Range { date_from: string; date_to: string }

const range = (from: string, to: string): Range => ({ date_from: from, date_to: to });

export const PRESETS = {
  today: (today: string): Range => range(today, today),
  yesterday: (today: string): Range => range(addDays(today, -1), addDays(today, -1)),
  thisWeek: (today: string): Range => {
    const r = periodRange("week", today, [null, null]);
    return r.ok ? range(r.from, r.to) : range(today, today);
  },
  thisMonth: (today: string): Range => range(`${today.slice(0, 8)}01`, today),
  lastMonth: (today: string): Range => {
    const end = addDays(`${today.slice(0, 8)}01`, -1);
    return range(`${end.slice(0, 8)}01`, end);
  },
  thisFy: (today: string): Range => {
    const y = Number(today.slice(0, 4));
    return range(`${Number(today.slice(5, 7)) >= 4 ? y : y - 1}-04-01`, today);
  },
};

export function periodError(r: Range, today: string): string | null {
  const res = periodRange("custom", today, [r.date_from || null, r.date_to || null]);
  return res.ok ? null : res.message;
}

export type PresetKey = keyof typeof PRESETS;

export const PRESET_LABELS: Record<PresetKey, string> = {
  today: "Today", yesterday: "Yesterday", thisWeek: "This week", thisMonth: "This month", lastMonth: "Last month",
  thisFy: "This FY",
};

/** The preset a range is, or "custom". */
export function presetOf(r: Range, today: string): PresetKey | "custom" {
  return (Object.keys(PRESETS) as PresetKey[]).find((k) => {
    const p = PRESETS[k](today);
    return p.date_from === r.date_from && p.date_to === r.date_to;
  }) ?? "custom";
}

/** Bar length for the CSS charts: |value| as a share of the largest |value|, 0..100, never NaN. */
export function barPct(value: string | number, max: number): number {
  const v = Math.abs(Number(value));
  if (!Number.isFinite(v) || !(max > 0)) return 0;
  return Math.min(100, Math.round((v / max) * 1000) / 10);
}

/** The largest |value| of a series (0 for none). */
export function seriesMax(values: (string | number)[]): number {
  return values.reduce<number>((m, v) => Math.max(m, Math.abs(Number(v)) || 0), 0);
}

/** With several branches the title of a report says whose figures it has: on screen, in print, in the PDF and in Excel. */
export function reportTitle(title: string, scope: string | undefined): string {
  return scope ? `${title} · ${scope}` : title;
}

/** The first line of an Excel file says the same; with one branch the file is as before. */
export function excelHeading(title: string, subtitle: string, scope: string | undefined, heading?: string[]): string[] | undefined {
  return scope ? [[reportTitle(title, scope), subtitle].filter(Boolean).join(", "), ...(heading ?? [])] : heading;
}
