import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { ModeRow } from "@/features/dashboard/api";
import type { CompareBasis, Comparison, Coverage } from "./analyticsRules";

/** GET /analytics/trends (ERP-DEV-098; docs/ANALYTICS_MODULE.md §3). Money is a string, 2 dp.
 * previous / change_pct / direction are null unless comparison.state is "ok". */
export interface MoneyFigure { value: string | null; previous: string | null; change_pct: string | null; direction: string | null }
export interface CountFigure { value: number; previous: number | null; change_pct: string | null; direction: string | null }
export interface DayPoint { date: string; net_sales: string | null; bills: number | null }
export interface CategoryRow {
  category: string; pieces: number; net_wt: string; value: string;
  previous_value: string | null; previous_pieces: number | null; change_pct: string | null; direction: string | null; comparable: boolean;
}
export interface SalesTrends {
  net_sales: MoneyFigure; bills: CountFigure; average_bill: MoneyFigure; customer_bills: number; items: CountFigure;
  weight_sold: string; gross_sales: string; discount: MoneyFigure; discount_share_pct: string | null;
  previous_discount_share_pct: string | null; bill_total: string; exchange_applied: string; exchange_share_pct: string | null;
  money_collected: MoneyFigure; received: string; refunded: string; collections: ModeRow[];
  daily: DayPoint[]; previous_daily: DayPoint[] | null; categories: CategoryRow[]; category_adjustment: string;
  to_collect: { as_of: string; receivable: string; customers_owing: number; overdue: string; overdue_bills: number };
}
export interface Trends {
  date_from: string; date_to: string; today: string; generated_at: string;
  coverage: Coverage; comparison: Comparison; sales: SalesTrends | null;
}

export function useTrends(range: { from: string; to: string } | null, basis: CompareBasis) {
  return useQuery({
    queryKey: ["analytics-trends", range?.from, range?.to, basis],
    queryFn: async () => (await api.get<Trends>("/analytics/trends", {
      params: { date_from: range!.from, date_to: range!.to, basis },
    })).data,
    enabled: range !== null,
  });
}

/** Refresh: recalculate now (the server otherwise serves figures up to 5 minutes old). */
export async function fetchTrendsNow(range: { from: string; to: string }, basis: CompareBasis): Promise<Trends> {
  return (await api.get<Trends>("/analytics/trends", {
    params: { date_from: range.from, date_to: range.to, basis, refresh: true },
  })).data;
}
