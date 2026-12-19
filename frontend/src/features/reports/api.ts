import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { ModeRow, ProductRow, PurchaseGroup, SalesSummary } from "@/features/dashboard/api";

export interface Period { date_from: string; date_to: string }

export interface RevenueTotals {
  bills: number; subtotal: string; discount: string; taxable: string; cgst: string; sgst: string; igst: string;
  gst: string; bill_total: string; exchange_applied: string; net_payable: string;
}
export interface RevenueRow { period: string; bills: number; taxable: string; gst: string; bill_total: string; exchange_applied: string; net_payable: string }
export interface EmployeeRow { employee: string; bills: number; taxable: string; bill_total: string }
export interface SalesReport {
  period: Period; revenue: RevenueTotals; by_period: RevenueRow[]; by_category: ProductRow[]; by_employee: EmployeeRow[];
  collections: ModeRow[]; collections_total: ModeRow; summary: SalesSummary;
}

export interface DealerPurchaseRow {
  dealer_id: number | null; dealer: string; purchases: number; gross_wt: string; net_wt: string; pure_wt: string;
  gross_value: string; mc: string; tax: string; net_payable: string; earlier_calculation: number;
}
export interface DealerReturnRow {
  dealer_id: number; dealer: string; notes: number; pcs: number; gross_wt: string; pure_wt: string;
  purchase_value: string; value_returned: string; metal_returned: string;
}
export interface PurchaseReport {
  period: Period; totals: PurchaseGroup; by_business_model: PurchaseGroup[]; by_dealer: DealerPurchaseRow[];
  daily: { date: string; count: number; gross_value: string; net_payable: string }[];
  returns: { totals: DealerReturnRow; by_dealer: DealerReturnRow[] } | null;
}

export interface DealerLedgerRow {
  dealer_id: number; dealer: string; code: string; brought_forward_value: string; brought_forward_metal: string;
  debit_value: string; credit_value: string; debit_metal: string; credit_metal: string; closing_value: string;
  closing_metal: string; entries: number;
}
export interface DealerLedgerReport { period: Period; items: DealerLedgerRow[]; totals: DealerLedgerRow }

export interface ExpenseGroupRow { category_id: number; category: string; subcategory_id: number | null; subcategory: string; count: number; amount: string }
export interface ExpenseReport {
  period: Period; count: number; amount: string; by_category: ExpenseGroupRow[];
  by_month: { month: string; count: number; amount: string }[]; by_mode: { mode: string; amount: string }[];
}

export interface IncompleteBill { sale_id: number; bill_no: string; bill_date: string; party_name: string; taxable: string; items: number }
export interface IncompleteItem { sale_id: number; bill_no: string; bill_date: string; tag_number: string; item_name: string; line_value: string; reason: string }
export interface ProfitLoss {
  period: Period; bills: number; net_sales: string; gst: string; known_bills: number; known_net_sales: string;
  known_cost: string; gross_profit: string; gross_margin_pct: string | null; incomplete_bills: number;
  incomplete_net_sales: string; incomplete: IncompleteBill[]; incomplete_items: IncompleteItem[]; expenses: string;
  expenses_by_category: { category: string; amount: string }[]; net_profit: string; is_complete: boolean; warning: string;
  own_product_takebacks: number; own_product_takeback_value: string; notes: string[];
}

export type ReportName = "sales" | "purchases" | "dealer-ledger" | "expenses" | "profit-loss";

export function useReport<T>(name: ReportName, params: Record<string, string | number | undefined>, enabled = true) {
  const clean = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "" && v !== undefined));
  return useQuery({
    queryKey: ["report", name, clean],
    queryFn: async () => (await api.get<T>(`/reports/${name}`, { params: clean })).data,
    placeholderData: keepPreviousData,
    enabled: enabled && !!clean.date_from && !!clean.date_to,
    retry: false,
  });
}
