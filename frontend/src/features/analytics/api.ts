import { useQuery } from "@tanstack/react-query";
import axios from "axios";
import { api } from "@/core/api";
import type { ModeRow } from "@/features/dashboard/api";
import {
  retryForecast, type CompareBasis, type Comparison, type Coverage, type InsightCardData, type InsightWaitingData,
} from "./analyticsRules";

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
  bought_vs_sold_unreconciled: boolean;   // P3 withheld: it did not add up to the report totals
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

// Phase 4: Forecast & Suggestions (sale:read; the stock outlook also inventory:read). As of yesterday.
export type ConfidenceLabel = "high" | "medium" | "low" | "withheld";
export interface Waiting {
  key: string; title: string; state: "waiting" | "not_available"; needs: string; has: string; available_from: string | null;
}
export interface Range { value: string; low: string; high: string }
export interface Quality {
  method: "weekday_average" | "holt" | "baseline"; selection: "holdout" | "baseline_only";
  horizon_steps: number; step: "week" | "month"; selection_origins: number; evaluation_origins: number;
  selection_points: number; evaluation_points: number; method_select_wape_pct: string | null;
  baseline_select_wape_pct: string | null; wape_pct: string | null; baseline_wape_pct: string | null;
  inside: number; tested: number; coverage_pct: string | null; confidence: ConfidenceLabel;
}
export interface CoverRow {
  category: string; in_stock: number; reserved: number; available: number; sold: number; per_week: string;
  needed_for_target: string; days_of_cover: string | null; pace: "ok" | "too_few_sales" | "no_sales" | "waiting";
  last_sale: string | null; slow_pieces: number; slow_share_pct: string | null; go_live_pieces: number;
  no_sale_since_go_live: boolean; may_run_out: boolean; no_recent_sale: boolean; slow_share_high: boolean;
  slow_to_clear: boolean; may_stay_unsold: boolean;
}
export interface StockOutlook {
  state: "ready" | "early" | "waiting"; weeks_used: number; cover_target_days: number; slow_moving_days: number;
  observed_days: number; slow_ready: boolean; slow_ready_from: string | null; rows: CoverRow[];
}
export interface Forecast {
  today: string; as_of: string; generated_at: string; records_start: string | null;
  complete_weeks: number; complete_months: number; bills_in_weeks: number;
  weekly: { week_start: string; week_end: string; sales: string; bills: number }[];
  next_days: {
    date_from: string; date_to: string; sales: Range; bills: Range;
    days: { day: string; sales: string; bills: string; no_sale_weeks: number; weeks_seen: number }[];
    sales_quality: Quality; bills_quality: Quality;
  } | null;
  next_weeks: { weeks: { week_start: string; week_end: string; sales: Range }[]; total: string; quality: Quality } | null;
  next_months: { months: { month: string; sales: Range }[]; quality: Quality } | null;
  seasons: { month: number; factor: string; seen: number }[] | null;
  categories: {
    category: string; pieces_12w: number; expected_pieces: number | null; value_allocation: string | null;
    confidence: ConfidenceLabel;
  }[] | null;
  stock: StockOutlook | null;
  waiting: Waiting[];
}

export function useForecast(enabled = true) {
  return useQuery({
    queryKey: ["analytics-forecast"],
    queryFn: async () => (await api.get<Forecast>("/analytics/forecast")).data,
    enabled,
    retry: (failures, err) => retryForecast(failures, axios.isAxiosError(err) ? err.response?.status : undefined),
  });
}

/** The forecast as the server holds it (up to 5 minutes old), e.g. just after the insights recalculated it. */
export async function fetchForecast(): Promise<Forecast> {
  return (await api.get<Forecast>("/analytics/forecast")).data;
}

/** Refresh: recalculate now (the server otherwise serves figures up to 5 minutes old). */
export async function fetchForecastNow(): Promise<Forecast> {
  return (await api.get<Forecast>("/analytics/forecast", { params: { refresh: true } })).data;
}

// Phase 5: Suggestions (sale:read; each card only with its own permission: the server filters every response).
export interface Insights {
  today: string; generated_at: string; records_start: string | null;
  windows: { earlier_from: string; earlier_to: string; latest_from: string; latest_to: string };
  months: string[]; going_well: InsightCardData[]; needs_attention: InsightCardData[]; waiting: InsightWaitingData[];
  withheld: boolean;
}

export function useInsights(enabled = true) {
  return useQuery({
    queryKey: ["analytics-insights"],
    queryFn: async () => (await api.get<Insights>("/analytics/insights")).data,
    enabled,
    retry: (failures, err) => retryForecast(failures, axios.isAxiosError(err) ? err.response?.status : undefined),
  });
}

/** Refresh: recalculate now (also the stock outlook and Customer Outstanding it reads). */
export async function fetchInsightsNow(): Promise<Insights> {
  return (await api.get<Insights>("/analytics/insights", { params: { refresh: true } })).data;
}
