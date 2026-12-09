import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { DailyRateRow } from "@/features/metal-rates/api";

/** GET /dashboard/summary (Phase 3, item 12). A section is null when the user may not read it. */
export interface PurchaseGroup {
  business_model: string;
  count: number;
  gross_value: string;
  net_payable: string;
  gross_wt: string;
  pure_wt: string;
  earlier_calculation: number;
}

export interface DashboardSummary {
  date_from: string;
  date_to: string;
  today: string;
  rates_today: DailyRateRow[] | null;
  purchases: {
    totals: PurchaseGroup;
    by_business_model: PurchaseGroup[];
    daily: { date: string; count: number; gross_value: string; net_payable: string }[];
  } | null;
  stock: {
    pieces: number;
    gross_wt: string;
    pure_wt: string;
    tagged_in_period: number;
    rate_date: string;
    metal_value: string | null;
    valued_pieces: number;
    unrated_pieces: number;
    no_purity_pieces: number;
  } | null;
  markup: { expected_markup: string; pieces_with_sale_mc: number; pieces_without_sale_mc: number; pieces_percent_mc: number } | null;
  rate_trend: {
    purity_label: string;
    points: { date: string; rate: string }[];
    latest_date: string | null;
    latest_rate: string | null;
    previous_date: string | null;
    previous_rate: string | null;
    today_set: boolean;
  } | null;
}

export function useDashboardSummary(range: { from: string; to: string } | null) {
  return useQuery({
    queryKey: ["dashboard-summary", range?.from, range?.to],
    queryFn: async () => (await api.get<DashboardSummary>("/dashboard/summary", {
      params: { date_from: range!.from, date_to: range!.to },
    })).data,
    enabled: range !== null,
  });
}
