/**
 * Report periods (owner 2026-12-18). The check is the dashboard's (periodRange "custom", which
 * mirrors backend dashboard.check_period): From on or before To, To not after today, at most
 * 366 days. Presets add last month and the financial year (April to March) so far.
 */
import { addDays, periodRange } from "../dashboard/dashboardRules.ts";

export interface Range { date_from: string; date_to: string }

const range = (from: string, to: string): Range => ({ date_from: from, date_to: to });

export const PRESETS = {
  today: (today: string): Range => range(today, today),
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
