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
  extra: SalesExtra | null; by_subcategory: SaleGroupRow[]; by_product_type: SaleGroupRow[]; by_section: SaleGroupRow[];
  by_party_type: SaleGroupRow[];
}
export interface SaleGroupRow { key: string; label: string; bills: number; items: number; net_wt: string; value: string }
export interface SalesExtra {
  pieces: number; credit_used: string; customer_outstanding: string; dealer_outstanding: string; pending_delivery: number;
  received: string; refunded: string; net_received: string;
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
  figures: PurchaseRows | null; by_month: { date: string; count: number; gross_value: string; net_payable: string }[];
  by_category: PurchaseItemGroup[]; by_subcategory: PurchaseItemGroup[]; by_product_type: DealerPurchaseRow[];
}
export interface PurchaseItemGroup { key: string; label: string; purchases: number; pcs: number; gross_wt: string; pure_wt: string; mc: string; sub_total: string }

export interface DealerLedgerRow {
  dealer_id: number; dealer: string; code: string; brought_forward_value: string; brought_forward_metal: string;
  debit_value: string; credit_value: string; debit_metal: string; credit_metal: string; closing_value: string;
  closing_metal: string; entries: number; current_value: string; current_metal: string;
}
/** The entries of one branch: a part of the one balance, never a balance of its own. */
export interface DealerBranchRow { branch: string; entries: number; debit_value: string; credit_value: string; debit_metal: string; credit_metal: string }
export interface DealerLedgerReport { period: Period; items: DealerLedgerRow[]; totals: DealerLedgerRow; by_branch: DealerBranchRow[] }

export interface ExpenseGroupRow { category_id: number; category: string; subcategory_id: number | null; subcategory: string; count: number; amount: string; pct: string }
export interface ExpenseReport {
  period: Period; count: number; amount: string; by_category: ExpenseGroupRow[];
  by_month: { month: string; count: number; amount: string }[]; by_mode: { mode: string; amount: string }[];
  by_paid_to: { mode: string; amount: string }[];
}

export interface IncompleteBill { sale_id: number; bill_no: string; bill_date: string; party_name: string; taxable: string; items: number }
export interface IncompleteItem { sale_id: number; bill_no: string; bill_date: string; tag_number: string; item_name: string; line_value: string; reason: string }
export interface ProfitLoss {
  period: Period; bills: number; net_sales: string; gst: string; known_bills: number; known_net_sales: string;
  known_cost: string; gst_in_cost: string; gst_not_recoverable: string; gst_interest: string; gst_interest_elsewhere: string; gst_costs: GstCostRow[]; gross_profit: string; gross_margin_pct: string | null; incomplete_bills: number;
  incomplete_net_sales: string; incomplete: IncompleteBill[]; incomplete_items: IncompleteItem[]; expenses: string;
  expenses_by_category: { category: string; amount: string }[]; gifts_given: string; gifts_unknown: string[]; transfer_loss: string; transfer_loss_unknown: string[]; net_profit: string; is_complete: boolean; warning: string;
  own_product_takebacks: number; own_product_takeback_value: string; notes: string[];
  gross_sales: string; discount: string; operating_margin_pct: string | null; by_month: PLMonth[]; by_category: PLCategory[];
  /** Savings Scheme (P7): each part apart; their total is taken from the net profit. */
  scheme_benefits: string; scheme_rate_difference: string; scheme_rounding: string; scheme_costs: string;
}
/** One amount of GST that can never be claimed, behind a line of the Profit & Loss. */
export interface GstCostRow {
  line: "in_cost" | "not_recoverable" | "gifts" | "expenses" | "interest" | "transfer_loss"; day: string; amount: string; about: string; supplier: string; doc_no: string;
  document_id: number | null; sale_id: number | null;
}
export interface PLMonth {
  month: string; net_sales: string; known_net_sales: string; known_cost: string; gst_in_cost: string; gst_not_recoverable: string; gst_interest: string;
  gross_profit: string; expenses: string;
  net_profit: string; gross_margin_pct: string | null; operating_margin_pct: string | null; incomplete_bills: number;
  scheme_costs: string; gifts_given: string; transfer_loss: string;
}
export interface PLCategory { category: string; items: number; value: string; cost: string; gross_profit: string; margin_pct: string | null }

// ------------------------------------------------------------------ Phase 2 (owner 2026-12-19)
export interface DayBookRow {
  day: string; source: string; source_label: string; txn_type: string; doc_no: string; doc_id: number; party: string;
  mode: string; reference: string; money_in: string; money_out: string; user: string; status: string; key: string;
  /** Where the money moved (several branches together), and whether its document opens here. */
  branch: string; can_open: boolean;
}
export interface DayBook {
  period: Period; sources: { key: string; label: string }[]; hidden_sources: string[]; rows: DayBookRow[]; total: number;
  money_in: string; money_out: string; net: string; count: number; cash_only: boolean; notes: string[];
  by_mode: { mode: string; money_in: string; money_out: string; net: string; count: number }[];
  by_source: { source: string; label: string; money_in: string; money_out: string; count: number }[];
}
export interface AgeingBucket { bucket: string; count: number; value: string }
export interface CustomerOutstandingRow {
  customer_id: number; name: string; code: string; mobile: string; bills: number; receivable: string; credit: string;
  net_balance: string; oldest_bill_date: string | null; earliest_due_date: string | null; overdue: string;
  overdue_bills: number; days_overdue: number; last_payment_date: string | null; mismatch: boolean;
}
export interface CustomerOutstanding {
  /** The bills are of one branch; credit and balance are of the whole shop. */
  one_branch: boolean;
  as_of: string; customers: number; customers_owing: number; receivable: string; credit: string; bills: number;
  overdue: string; overdue_bills: number; ageing: AgeingBucket[]; mismatches: number; total: number; rows: CustomerOutstandingRow[];
}
export interface OutstandingBill {
  sale_id: number; bill_no: string; bill_date: string; due_date: string | null; customer_id: number | null; customer: string;
  mobile: string; net_payable: string; paid: string; order_advance: string; credit_used: string; due: string; bucket: string; days_overdue: number; age_days: number;
}
/** One open movement of a customer's credit: where it came from or where it was used (owner 2026-12-20). */
export interface CreditMovement {
  entry_id: number; date: string; customer_id: number; customer: string; mobile: string; sale_id: number | null; order_id?: number | null;
  bill_no: string; source: string; credit: string; used: string; branch: string;
}
export interface CreditMovements { total: number; credit: string; used: string; items: CreditMovement[] }
export interface DealerOutstandingItem {
  branch: string; can_open: boolean;
  target: string; ref: string; date: string | null; due_date: string | null; purchase_id: number | null; sale_id: number | null;
  purchase_return_id: number | null; original_value: string; original_metal: string; settled_value: string; settled_metal: string;
  returned_value: string; returned_metal: string; remaining_value: string; remaining_metal: string; bucket: string; days_overdue: number;
}
export interface DealerOutstandingRow {
  dealer_id: number; dealer: string; code: string; contact: string; opening_value: string; opening_metal: string;
  balance_value: string; balance_metal: string; opening_remaining_value: string; opening_remaining_metal: string;
  purchases_value: string; purchases_metal: string; sales_receivable: string; bill_credit_value: string; returns_value: string; returns_metal: string;
  last_transaction_date: string | null; oldest_document_date: string | null; overdue_value: string; overdue_metal: string;
  unexplained_value: string; unexplained_metal: string; items: DealerOutstandingItem[];
}
export interface DealerOutstandingReport {
  as_of: string; dealers: number; money_payable: string; money_receivable: string; metal_payable: string;
  metal_receivable: string; net_money: string; net_metal: string; rows: DealerOutstandingRow[];
}
export interface StockGroupRow { key: string; label: string; product_type: string; pieces: number; gross_wt: string; net_wt: string; pure_wt: string; known_value: string | null; unknown_cost_pieces: number }
export interface StockAgeRow { category: string; bucket: string; pieces: number; gross_wt: string; pure_wt: string; known_value: string | null; pct: string }
export interface StockPiece {
  id: number; tag_number: string; name: string; source: string; source_label: string; purchase_id: number | null; receipt_no: string;
  batch_id: number | null; batch_no: string; order_id?: number | null; dealer: string; inward_date: string | null; returned_to_stock: string | null;
  product_type: string; category: string; subcategory: string; section: string; purity: string; gross_wt: string; net_wt: string;
  pure_wt: string; purchase_mc: string | null; mc_type: string; sale_mc: string; sale_mc_type: string; purchase_value: string | null;
  cost_known: boolean; sale_value: string | null; status: string; age_days: number | null; age_bucket: string;
}
export interface StockReport {
  as_of: string; can_view_cost: boolean; total: number; rows: StockPiece[]; groups: Record<string, StockGroupRow[]>;
  ageing: StockAgeRow[]; ageing_by_category: StockAgeRow[];
  components: { key: string; label: string; count: number | null; gross_wt: string | null; pure_wt: string | null; note: string }[];
  summary: {
    pieces: number; gross_wt: string; less_wt: string; net_wt: string; pure_wt: string; known_value: string | null;
    known_value_pieces: number; unknown_cost_pieces: number; metal_value: string | null; valued_pieces: number;
    unrated_pieces: number; no_purity_pieces: number; rate_date: string; expected_markup: string | null;
  };
}
export interface SaleBillRow {
  id: number; bill_no: string; bill_date: string; party_type: string; customer_id: number | null; dealer_id: number | null;
  party_name: string; employee: string; billed_by: string; items: number; gross_wt: string; net_wt: string; pure_wt: string;
  subtotal: string; discount: string; taxable: string; gst: string; bill_total: string; exchange_applied: string;
  net_payable: string; paid: string; order_advance: string; repair_charge: string | null; credit_used: string; due: string; delivery_status: string; payment_status: string;
  status: string; purchase_value: string | null; gst_cost: string | null; markup: string | null;
}
export type SaleBillTotals = Omit<SaleBillRow, "id" | "bill_no" | "bill_date" | "party_type" | "customer_id" | "dealer_id" |
  "party_name" | "employee" | "billed_by" | "delivery_status" | "payment_status" | "status"> & { bills: number };
export interface SaleBillRows { total: number; totals: SaleBillTotals; items: SaleBillRow[] }
export interface PurchaseRow {
  id: number; receipt_no: string; date: string | null; dealer_id: number | null; dealer: string; invoice_no: string;
  business_model: string; product_type: string; pcs: number; gross_wt: string; pure_wt: string; rate_from: string | null;
  rate_to: string | null; mc: string; purchase_value: string | null; gst: string; net_payable: string; paid_at_purchase: string;
  outstanding_value: string | null; outstanding_metal: string | null; status: string; historical: boolean;
  settle_pure_wt: string; credit_date: string | null;
}
export interface PurchaseRows {
  total: number; count: number; pcs: number; gross_wt: string; pure_wt: string; purchase_value: string; mc: string; gst: string;
  net_payable: string; paid_at_purchase: string; cash_and_carry: string; credit: string; cash_and_carry_count: number;
  historical: number; items: PurchaseRow[];
}
export interface ReturnRow {
  id: number; return_no: string; date: string; dealer_id: number; dealer: string; purchases: string; products: string; pcs: number;
  gross_wt: string; pure_wt: string; purchase_value: string; method: string; metal_basis: string; metal_adjustment: string;
  value_adjustment: string; status: string;
}
export interface ReturnRows {
  total: number; count: number; pcs: number; gross_wt: string; pure_wt: string; purchase_value: string;
  metal_adjustment: string; value_adjustment: string; items: ReturnRow[];
}
export interface ExchangeRegisterRow {
  id: number; sale_id: number; bill_no: string; bill_date: string; customer: string; own_product: boolean; tag_number: string;
  category: string; gross_wt: string; less_wt: string; net_wt: string; purity_pct: string; pure_wt: string; value: string | null;
  status: string; reference: string; reference_kind: string;
}
export interface BatchRow {
  id: number; batch_no: string; kind: string; date: string; status: string; bills: string; items: number; gross_wt: string;
  net_wt: string; pure_wt: string; value: string | null; tagged_pieces: number; tagged_wt: string; pending_wt: string;
  allocated_cost: string | null; remaining_cost: string | null; melting_pct: string | null; recovered_pure_wt: string | null;
  loss_wt: string | null; processed_by: string;
}
export interface OldSilverRegister {
  period: Period; items: ExchangeRegisterRow[]; total: number; receipts: BatchRow[]; meltings: BatchRow[];
  summary: Record<string, string | number | null>;
}
export interface MetalMovementRow {
  id: number; date: string; source: string; movement: string; reference: string; gross_wt: string | null; purity_pct: string | null;
  pure_in: string; pure_out: string; running: string; user: string; remarks: string; is_reversal: boolean;
}
export interface MetalReport {
  period: Period; brought_forward: string; metal_in: string; metal_out: string; adjustments: string; transfers: string; closing: string;
  current: string; movements: number; items: MetalMovementRow[]; total: number;
}
export interface EmployeeSalesRow {
  branch: string;
  employee_id: number | null; employee: string; bills: number; items: number; gross_sales: string; discount: string;
  net_sales: string; bill_total: string; average_bill: string; gross_wt: string; pure_wt: string; removed_items: number;
  known_cost_bills: number | null; gross_profit: string | null;
}
export interface EmployeeSalesReport { period: Period; by_branch: EmployeeSalesRow[]; rows: EmployeeSalesRow[]; totals: EmployeeSalesRow; can_view_cost: boolean; incomplete_bills: number }

/** Money one branch took or paid for another. */
export interface AcrossRow {
  key: string; day: string; source: string; txn_type: string; doc_no: string; doc_id: number; can_open: boolean; party: string; mode: string;
  amount: string; grams: string; way: "collected" | "paid"; at: string; of: string;
}
export interface AcrossPair { at: string; of: string; collected: string; paid: string; net: string; grams_collected: string; grams_paid: string }
export interface AcrossReport {
  period: Period; rows: AcrossRow[]; total: number; amount: string; grams: string; pairs: AcrossPair[]; hidden_sources: string[];
}

export type ReportName = "across-branches" | "sales" | "purchases" | "dealer-ledger" | "expenses" | "profit-loss" | "day-book" |
  "customer-outstanding" | "customer-outstanding/bills" | "customer-outstanding/credits" | "dealer-outstanding" | "stock" | "old-silver" | "shop-metal" |
  "employee-sales" | "sales/bills" | "purchases/rows" | "purchases/returns" | "dealer-ledger/statement" |
  "scheme/collections" | "scheme/chits" | "scheme/closures" | "scheme/disbursements" | "scheme/unused" | "scheme/gifts" |
  "scheme/employees" | "scheme/liability";

/** Reports of the current position: no period. */
const CURRENT: ReportName[] = ["customer-outstanding", "customer-outstanding/bills", "customer-outstanding/credits", "dealer-outstanding", "stock",
  "scheme/chits", "scheme/unused", "scheme/liability"];

export type ReportParams = Record<string, string | number | boolean | undefined | null>;

const cleanParams = (params: ReportParams) =>
  Object.fromEntries(Object.entries(params).filter(([, v]) => v !== "" && v !== undefined && v !== null && v !== false));

export async function fetchReport<T>(name: ReportName, params: ReportParams): Promise<T> {
  return (await api.get<T>(`/reports/${name}`, { params: cleanParams(params) })).data;
}

export function useReport<T>(name: ReportName, params: ReportParams, enabled = true) {
  const clean = cleanParams(params);
  return useQuery({
    queryKey: ["report", name, clean],
    queryFn: () => fetchReport<T>(name, clean),
    placeholderData: keepPreviousData,
    enabled: enabled && (CURRENT.includes(name) || (!!clean.date_from && !!clean.date_to)),
    retry: false,
  });
}
