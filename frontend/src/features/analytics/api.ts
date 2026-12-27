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
// Phase 2: each section is null without its permission (docs/ANALYTICS_MODULE.md §3.2).
export interface PurchaseTrends {
  purchases: number; gross_value: string; gross_wt: string; pure_wt: string; earlier_calculation: number;
  by_dealer: { dealer_id: number | null; dealer: string; purchases: number; gross_wt: string; gross_value: string; share_pct: string | null }[] | null;
  bought_vs_sold: { month: string; bought_wt: string; sold_wt: string }[] | null;
}
export interface DealersOwed {
  as_of: string; dealers: number; money_payable: string; money_receivable: string; metal_payable: string; metal_receivable: string;
}
export interface StockAge { bucket: string; pieces: number; gross_wt: string; pure_wt: string; known_value: string | null; pct: string }
export interface RateEffect {
  state: "ok" | "waiting"; rate_date: string; then_date: string; available_from: string | null;
  rows: { purity_id: number; purity: string; pieces: number; net_wt: string; rate_then: string; rate_now: string; effect: string }[];
  total: string | null; left_out_pieces: number;
}
export interface StockTrends {
  as_of: string; pieces: number; gross_wt: string; net_wt: string;
  cost: { known_value: string; known_pieces: number; unknown_cost_pieces: number; coverage_pct: string | null } | null;
  ageing: StockAge[]; tagged_by_records_start: number;
  sell_through: { window_from: string; window_to: string; days: number; sold: number; in_stock: number; pct: string | null; early: boolean } | null;
  rate_effect: RateEffect | null;
  pieces_by_week: { date_from: string; date_to: string; tagged: number; sold: number }[];
}
export interface CustomerTrends {
  buying: number; first_in_silvix: number; returning: number; first_early: boolean;
  customer_bills: number; customer_net_sales: string;
  top: { customer_id: number; name: string; code: string; bills: number; net_sales: string }[];
  top_share_pct: string | null;
  shared_record: { customer_id: number; name: string; code: string; bills: number; share_pct: string } | null;
}
export interface RateHistory { purity: string; points: { date: string; rate: string }[]; days: number; days_without_rate: number }
// Phase 3: Reports → Profit & Loss's own figures (report:profit_loss), under the profit display rule.
export interface ProfitMonth {
  month: string; net_sales: string; known_net_sales: string; known_cost: string; gross_profit: string; expenses: string;
  net_profit: string; gross_margin_pct: string | null; operating_margin_pct: string | null; incomplete_bills: number;
  scheme_costs: string; partial: boolean;
}
export interface ProfitTrends {
  bills: number; net_sales: string; known_bills: number; known_net_sales: string; known_cost: string;
  coverage_pct: string | null; gross_profit: MoneyFigure; gross_margin_pct: string | null; margin_hidden: boolean;
  incomplete_bills: number; incomplete_net_sales: string; is_complete: boolean; expenses: string; scheme_costs: string;
  net_profit: string | null;
  by_category: { category: string; items: number; value: string; cost: string; gross_profit: string; margin_pct: string | null }[];
  by_month: ProfitMonth[]; months_early: boolean;
  expenses_by_category: { category: string; amount: string }[] | null;
}
export interface Trends {
  date_from: string; date_to: string; today: string; generated_at: string;
  coverage: Coverage; comparison: Comparison; sales: SalesTrends | null;
  purchases: PurchaseTrends | null; dealers_owed: DealersOwed | null; stock: StockTrends | null;
  customers: CustomerTrends | null; silver_rate: RateHistory | null; profit: ProfitTrends | null;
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
