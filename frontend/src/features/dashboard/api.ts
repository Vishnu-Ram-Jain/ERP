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

export interface ProductRow { category: string; pieces: number; net_wt: string; value: string }

/** Sales of the period (ERP-DEV-057). Bill figures: active bills with a Bill Date in the period
 * (outstanding / pending delivery = what those bills still have NOW). Money: by event date. */
export interface SalesSummary {
  bills: number;
  items: number;
  bill_total: string;
  exchange_applied: string;
  net_payable: string;
  credit_used: string;
  outstanding: string;
  pending_delivery: number;
  received: string;
  refunded: string;
  net_received: string;
  dealer_txn_received: string;   // part of received: Dealer Transaction money on dealer sale bills
  order_advances: string;        // part of received: Product Order advances (money held, not sales)
  by_product: ProductRow[];
}

/** Old silver taken in on active bills dated in the period (ERP-DEV-058). */
export interface ExchangeSummary {
  bills: number;
  entries: number;
  gross_wt: string;
  less_wt: string;
  net_wt: string;
  pure_wt: string;
  value: string;
  applied: string;
  excess_credited: string;
  excess_paid_out: string;
  own_product_entries: number;
  own_product_value: string;
  by_product: ProductRow[];
  /** ERP-DEV-087: awaiting / pending / processed. */
  process?: ProcessRow[];
}

export interface ProcessRow { status: "awaiting" | "pending" | "processed"; entries: number; gross_wt: string; pure_wt: string }

/** ERP-DEV-087: Shop Metal Stock (pure grams) and its movements in the period. */
export interface ShopMetalSummary {
  balance: string;
  melting_in: string;
  dealer_received: string;
  dealer_paid: string;
  adjustments: string;
  transfers: string;
}

/** Money of one payment mode in the period (owner 2026-12-17, item 3). */
export interface ModeRow { mode: string; received: string; paid: string; net: string }

export interface PaymentsByMode {
  sales: ModeRow[] | null;                       // received = payments, paid = refunds
  sales_total: ModeRow | null;
  dealer_transactions: ModeRow[] | null;         // received = Receive, paid = Pay
  dealer_transactions_total: ModeRow | null;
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
  sales: SalesSummary | null;
  exchange: ExchangeSummary | null;
  payments_by_mode?: PaymentsByMode | null;
  shop_metal?: ShopMetalSummary | null;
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
