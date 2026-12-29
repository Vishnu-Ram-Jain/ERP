import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import type { ListQuery } from "@/core/listState";
import { FRESH_PRINT } from "@/core/queryClient";
import type { PrintColumn } from "@/core/printColumns";
import type { ArtworkKind, Invoice, PrintSettings, PrintSettingsOut, PrintableInvoice, SchemeOnBill } from "./invoiceTypes";

/** Sales (Stage 3). Shapes mirror backend/app/modules/sales/schemas.py. Money and weights are decimal strings. */

export interface SellablePiece {
  product_id: number;
  tag_number: string;
  item_name: string;
  category_name: string;
  subcategory_name: string;
  hsn_code: string;
  transaction_type: string | null;
  purity: string | null;
  purity_label: string;
  pcs: number;
  gross_wt: string;
  net_wt: string;
  wastage: string;
  wastage_type: string;
  sale_mc: string;
  mc_type: string;
  sale_price: string | null;
  pricing: "fixed" | "calculated";
  purchase_value: string | null;
  gst_cost: string | null;
  cost_visible: boolean;
  /** ERP-DEV-068: the purchase wastage (a % one adds purity points at sale). */
  purchase_wastage?: string;
  purchase_wastage_type?: string;
}

export interface SaleLine {
  id: number;
  line_no: number;
  product_id: number;
  is_active: boolean;
  tag_number: string;
  item_name: string;
  transaction_type: string | null;
  category_name: string;
  subcategory_name: string;
  hsn_code: string;
  purity: string | null;
  pcs: number;
  gross_wt: string;
  net_wt: string;
  wastage: string;
  wastage_type: string;
  wastage_wt: string;
  sale_mc: string;
  mc_type: string;
  pricing: string;
  sale_price: string | null;
  line_rate: string | null;
  /** ERP-DEV-068/070: the Silver Rate and purity points the line was priced at (null: fixed / older). */
  silver_rate?: string | null;
  pricing_purity?: string | null;
  metal_value: string;
  mc_value: string;
  sale_value: string;
  /** pct / amount: a line discount; bill: the line's share of the bill discount (ERP-DEV-074). */
  discount_type: string | null;
  discount_input: string | null;
  discount_amount: string;
  line_value: string;
  purchase_value: string | null;
  gst_cost: string | null;
  markup: string | null;
  markup_pct: string | null;
  /** Product Order bills: the final price of the piece, including GST. */
  order_price?: string | null;
  delivered: boolean;
  delivered_at: string | null;
}

export interface ExchangeLine {
  id: number;
  line_no: number;
  category_id: number | null;
  category_name: string;
  subcategory_id: number | null;
  subcategory_name: string;
  gross_wt: string;
  less_wt: string;
  net_wt: string;
  purity_pct: string;
  rate_per_g: string;
  pure_wt: string;
  value: string;
  status: string;
  /** ERP-DEV-075: the shop's own piece, back in stock ("restocked"). */
  own_product?: boolean;
  product_id?: number | null;
  tag_number?: string;
  source_sale_item_id?: number | null;
  source_value?: string | null;
}

/** ERP-DEV-075: GET /sales/own-product?tag= */
export interface OwnProduct {
  product_id: number; tag_number: string; item_name: string; category_id: number | null; category_name: string;
  subcategory_id: number | null; subcategory_name: string; gross_wt: string; net_wt: string;
  source_value: string; rate_per_g: string; source_bill_no: string; source_bill_date: string; source_sale_item_id: number;
}

export interface SalePayment {
  id: number;
  event_no: number;
  event_kind: string;
  date: string;
  /** payment / refund; payout = exchange excess paid to the customer in cash; paid_back = that
   * cash returned at cancellation (owner 2026-12-12). */
  kind: "payment" | "refund" | "payout" | "paid_back";
  mode: string;
  amount: string;
  reference: string;
  /** Where the money was taken or given; empty while the shop has one branch. */
  branch_name: string;
}

export interface SaleEvent {
  event_no: number;
  kind: string;
  date: string;
  reason: string;
  details: Record<string, unknown> | null;
  actor_name: string;
  created_at: string;
}

export interface SaleDetail {
  id: number;
  branch_id: number;
  /** The bill's branch; empty while the shop has one. */
  branch_name: string;
  bill_no: string;
  bill_date: string;
  party_type: "customer" | "dealer";
  customer_id: number | null;
  dealer_id: number | null;
  party_code: string;
  party_name: string;
  party_mobile: string;
  party_address: string;
  party_state: string;
  b2b: boolean;
  buyer_gstin: string;
  supply: "intra" | "inter";
  /** GST Phase 1B: how the goods left, and why the tax type differs from the place of supply. */
  delivery_mode?: string; delivery_address?: string; delivery_state_code?: string | null; supply_reason?: string;
  silver_rate: string | null;
  employee_id?: number | null;
  employee_name?: string;
  taxes: { id: number; type: string; label: string; rate: string }[] | null;
  cgst_rate: string;
  sgst_rate: string;
  igst_rate: string;
  subtotal: string;
  discount_mode: string;
  discount_pct: string | null;
  final_amount: string | null;
  line_discount: string;
  bill_discount: string;
  taxable_value: string;
  cgst: string;
  sgst: string;
  igst: string;
  bill_total: string;
  exchange_value: string;
  net_payable: string;
  exchange_excess: string;
  /** "credit" (to the customer's account) or "cash" (paid out); "" when there is no excess. */
  excess_settlement: string;
  excess_payout_mode: string;
  amount_paid: string;
  credit_used: string;
  amount_due: string;
  /** Stage 5: what Dealer Transactions (Receive) settle on a dealer bill. */
  dealer_settled: string;
  due_date: string | null;
  payment_status: string;
  delivery_status: string;
  status: "active" | "cancelled";
  remark: string;
  cancel_reason: string;
  cancelled_at: string | null;
  cancelled_by_name: string;
  cancel_settlement: string;
  created_by_name: string;
  created_at: string;
  purchase_value: string | null;
  gst_cost: string | null;
  markup: string | null;
  cost_visible: boolean;
  items: SaleLine[];
  exchange: ExchangeLine[];
  payments: SalePayment[];
  events: SaleEvent[];
  dealer_settlements: DealerSettlement[];
  /** The Product Order this bill delivers, and its advance applied here (received earlier). */
  order_id?: number | null;
  order_no?: string;
  order_advance?: string;
  /** Savings Scheme (Batch C): paid from a disbursement (mode "Chit", never money). */
  scheme_paid?: string;
  scheme?: SchemeOnBill | null;
  scheme_ref?: string;
  /** A Repair order's bill: the Amount Charged (taxable), and what was repaired. It has no lines. */
  repair_charge?: string | null;
  repair_summary?: string;
}

/** An active Dealer Transaction allocation settling a dealer bill (Stage 5). */
export interface DealerSettlement {
  transaction_id: number;
  txn_no: string;
  txn_date: string;
  version: number;
  value_by_money: string;
  value_by_metal: string;
  value_by_gst: string;      // the GST of that silver (GST Phase 1B)
  conversion_rate: string | null;
}

export interface SaleRow {
  id: number;
  bill_no: string;
  bill_date: string;
  party_type: "customer" | "dealer";
  customer_id: number | null;
  dealer_id: number | null;
  party_name: string;
  party_mobile: string;
  b2b: boolean;
  supply: string;
  items: number;
  employee_name?: string;
  bill_total: string;
  exchange_value: string;
  net_payable: string;
  amount_paid: string;
  credit_used: string;
  amount_due: string;
  due_date: string | null;
  payment_status: string;
  delivery_status: string;
  status: "active" | "cancelled";
  created_by_name: string;
  created_at: string;
  purchase_value: string | null;
  gst_cost: string | null;
  markup: string | null;
  order_id?: number | null;
  order_no?: string;
  order_advance?: string;
  /** Savings Scheme (Batch C): paid from a disbursement (mode "Chit", never money). */
  scheme_paid?: string;
  scheme?: SchemeOnBill | null;
  scheme_ref?: string;
  /** A Repair order's bill: the Amount Charged (taxable), and what was repaired. It has no lines. */
  repair_charge?: string | null;
  repair_summary?: string;
}

export interface PagedSales {
  items: SaleRow[];
  total: number;
  page: number;
  page_size: number;
  cost_visible: boolean;
  summary: {
    count: number; bill_total: string; exchange_value: string; net_payable: string; amount_paid: string;
    amount_due: string; markup: string | null; credit_used: string; overdue_count: number; overdue_amount: string;
  };
}

export interface SaleFilters {
  date_from: string;
  date_to: string;
  bill_no: string;
  party_type: string;
  party_name: string;
  party_mobile: string;
  payment_status: string;
  delivery_status: string;
  status: string;
}

export const EMPTY_SALE_FILTERS: SaleFilters = {
  date_from: "", date_to: "", bill_no: "", party_type: "", party_name: "", party_mobile: "", payment_status: "",
  delivery_status: "", status: "",
};

export type SaleQuery = ListQuery & { search: string; filters: SaleFilters };

export async function fetchSalesPage(q: SaleQuery): Promise<PagedSales> {
  return (await api.get<PagedSales>("/sales", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir,
      search: q.search || undefined, ...filterParams({ ...q.filters }),
    },
  })).data;
}

export function useSales(q: SaleQuery) {
  return useQuery({ queryKey: ["sales", q], queryFn: () => fetchSalesPage(q), placeholderData: keepPreviousData });
}

// ------------------------------------------------------------------ Pending Payments (Stage 4)
export interface PendingFilters {
  date_from: string;
  date_to: string;
  bill_no: string;
  party_name: string;
  party_mobile: string;
  due_from: string;
  due_to: string;
  overdue: string;            // "" | "true"
  payment_status: string;
  delivery_status: string;
}

export const EMPTY_PENDING_FILTERS: PendingFilters = {
  date_from: "", date_to: "", bill_no: "", party_name: "", party_mobile: "", due_from: "", due_to: "", overdue: "",
  payment_status: "", delivery_status: "",
};

export type PendingQuery = ListQuery & { search: string; filters: PendingFilters };

export async function fetchPendingPage(q: PendingQuery): Promise<PagedSales> {
  return (await api.get<PagedSales>("/sales", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir, pending: true,
      search: q.search || undefined, ...filterParams({ ...q.filters }),
    },
  })).data;
}

export function usePendingPayments(q: PendingQuery) {
  return useQuery({ queryKey: ["sales", "pending", q], queryFn: () => fetchPendingPage(q), placeholderData: keepPreviousData });
}

// ------------------------------------------------------------------ Sold Items (Stage 4)
export interface SoldItemRow {
  sale_item_id: number;
  sale_id: number;
  bill_no: string;
  bill_date: string;
  party_type: "customer" | "dealer";
  customer_id: number | null;
  dealer_id: number | null;
  party_name: string;
  party_mobile: string;
  product_id: number;
  tag_number: string;
  item_name: string;
  category_name: string;
  subcategory_name: string;
  purity: string | null;
  pcs: number;
  net_wt: string;
  sale_value: string;
  discount_amount: string;
  /** pct / amount (line discount) or bill (share of the bill discount, ERP-DEV-074). */
  discount_type?: string | null;
  line_value: string;
  employee_name?: string;
  /** ERP-DEV-075: taken back later in an own-product exchange; this sale stands. */
  exchanged?: boolean;
  purchase_value: string | null;
  gst_cost: string | null;
  markup: string | null;
  payment_status: string;
  delivered: boolean;
  delivered_at: string | null;
  delivered_by_name: string;
}

export interface PagedSoldItems {
  items: SoldItemRow[];
  total: number;
  page: number;
  page_size: number;
  cost_visible: boolean;
  summary: {
    count: number; net_wt: string; sale_value: string; line_value: string; delivered: number; pending_delivery: number;
    purchase_value: string | null; gst_cost: string | null; markup: string | null;
  };
}

export interface SoldItemFilters {
  date_from: string;
  date_to: string;
  bill_no: string;
  party_type: string;
  /** The searchable Customer / Dealer filter: "customer:<id>" or "dealer:<id>" (owner 2026-12-22). */
  party: string;
  tag_number: string;
  category_id: string;
  subcategory_id: string;
  payment_status: string;
  delivery: string;
}

export const EMPTY_SOLD_ITEM_FILTERS: SoldItemFilters = {
  date_from: "", date_to: "", bill_no: "", party_type: "", party: "", tag_number: "", category_id: "",
  subcategory_id: "", payment_status: "", delivery: "",
};

export type SoldItemQuery = ListQuery & { search: string; filters: SoldItemFilters };

export async function fetchSoldItemsPage(q: SoldItemQuery): Promise<PagedSoldItems> {
  const { party, ...rest } = q.filters;
  const m = /^(customer|dealer):(\d+)$/.exec(party ?? "");
  return (await api.get<PagedSoldItems>("/sales/items", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir,
      search: q.search || undefined, ...filterParams({ ...rest }),
      ...(m ? { [m[1] === "customer" ? "customer_id" : "dealer_id"]: Number(m[2]) } : {}),
    },
  })).data;
}

export function useSoldItems(q: SoldItemQuery) {
  return useQuery({ queryKey: ["sales", "items", q], queryFn: () => fetchSoldItemsPage(q), placeholderData: keepPreviousData });
}

export function useSale(id: number | undefined) {
  return useQuery({
    queryKey: ["sale", id],
    queryFn: async () => (await api.get<SaleDetail>(`/sales/${id}`)).data,
    enabled: Boolean(id),
  });
}

export async function fetchSellable(tag: string): Promise<SellablePiece> {
  return (await api.get<SellablePiece>("/sales/sellable", { params: { tag } })).data;
}

/** ERP-DEV-075: one of the shop's sold pieces that can be taken back in exchange. */
export async function fetchOwnProduct(tag: string): Promise<OwnProduct> {
  return (await api.get<OwnProduct>("/sales/own-product", { params: { tag } })).data;
}

export interface CustomerBalance { customer_id: number; balance: string; available_credit: string }

export function useCustomerBalance(customerId: number | null) {
  return useQuery({
    queryKey: ["customer-balance", customerId],
    queryFn: async () => (await api.get<CustomerBalance>(`/sales/customer-balance/${customerId}`)).data,
    enabled: Boolean(customerId),
  });
}

export interface BalanceEntry {
  id: number;
  date: string;
  source_ref: string;
  sale_id: number | null;
  order_id?: number | null;
  operation: string;
  operation_label: string;
  amount: string;
  running_balance: string;
  narration: string;
  actor_name: string;
  created_at: string;
  /** Only with several branches. */
  branch_name: string;
}

export function useBalanceHistory(customerId: number | null, enabled = true) {
  return useQuery({
    queryKey: ["customer-balance-history", customerId],
    queryFn: async () => (await api.get<{ customer_id: number; balance: string; entries: BalanceEntry[] }>(
      `/sales/customer-balance/${customerId}/history`)).data,
    enabled: Boolean(customerId) && enabled,
  });
}

/** A bill with an amount outstanding, of any branch (ERP-DEV-099). ``branch_name`` is empty while the shop has one branch. */
export interface OpenBill { sale_id: number; bill_no: string; bill_date: string; branch_name: string; amount_due: string; can_open: boolean }

export function useOpenBills(customerId: number) {
  return useQuery({
    queryKey: ["customer-balance", customerId, "open-bills"],
    queryFn: async () => (await api.get<OpenBill[]>(`/sales/customer-balance/${customerId}/open-bills`)).data,
  });
}

/** Money collected on a bill as it was recorded: the answer for a bill the person may not open, and its printed receipt. */
export interface CollectionPaper {
  sale_id: number; event_no: number; receipt_no: string; date: string; seller: { name: string; address: string; gstin: string };
  bill_no: string; bill_date: string; bill_branch: string; elsewhere: boolean; customer_name: string; customer_mobile: string;
  payments: { mode: string; amount: string; reference: string }[]; received: string; due_before: string; due_after: string; cancelled: boolean;
}

export function useCollectionPaper(saleId: number, eventNo: number) {
  return useQuery({
    ...FRESH_PRINT,
    queryKey: ["sale-receipt", saleId, eventNo],
    queryFn: async () => (await api.get<CollectionPaper>(`/sales/${saleId}/receipts/${eventNo}`)).data,
  });
}

/** A tax document that saving a change will issue (GST Phase 1B), worked out by the server's own save code. */
export interface PlannedDocument { kind: string; text: string; number: string; taxable: string; tax: string; total: string }

export interface CancelPreview {
  documents?: PlannedDocument[];
  warnings?: string[];
  sale_id: number;
  bill_no: string;
  party_type: string;
  party_name: string;
  can_cancel: boolean;
  blocked: string[];
  pieces: { product_id: number; tag_number: string; item_name: string; delivered: boolean; delivered_at: string | null }[];
  any_delivered: boolean;
  money_paid: string;
  /** Savings scheme value the cancellation returns to its disbursement (not money). */
  scheme_returned?: string;
  paid_by_mode: { mode: string; amount: string }[];
  credit_used: string;
  exchange_excess: string;
  /** Exchange excess paid to the customer in cash: to be confirmed paid back on cancel. */
  excess_paid_out: string;
  excess_payout_mode: string;
  exchange: ExchangeLine[];
  needs_settlement: boolean;
  refund_modes: string[];
  cost_review: string[];
}

export function useCancelPreview(id: number | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ["sale-cancel-preview", id],
    queryFn: async () => (await api.get<CancelPreview>(`/sales/${id}/cancel-preview`)).data,
    enabled: Boolean(id) && enabled,
  });
}

/** The bill as an edit would leave it (owner 2026-12-12; POST /sales/{id}/edit-preview). */
export interface EditPreview {
  documents?: PlannedDocument[]; warnings?: string[];
  sale_id: number; bill_no: string; can_edit: boolean; blocked: string[]; error: string;
  pieces: { product_id: number; tag_number: string; item_name: string; delivered: boolean; delivered_at: string | null }[];
  removed: string[]; removed_delivered: boolean; discount_mode: string;
  subtotal: string; line_discount: string; bill_discount: string; taxable_value: string;
  cgst: string; sgst: string; igst: string; bill_total: string; exchange_value: string; net_payable: string;
  exchange_excess: string; max_final_amount: string;
  old_bill_total: string; old_net_payable: string; old_amount_due: string;
  amount_paid: string; credit_used: string; amount_due: string;
  /** Money paid above the new Net Payable: refund it or keep it as credit. */
  money_excess: string;
  /** Customer Balance given back automatically. */
  credit_returned: string;
  paid_by_mode: { mode: string; amount: string }[]; refund_modes: string[];
  excess_settlement: string; excess_payout_mode: string; extra_payout: string; payout_modes: string[];
  /** ERP-DEV-070: pieces added and the Silver Rate they are priced at. */
  added?: { product_id: number; tag_number: string; item_name: string; pricing: string; line_rate: string | null; sale_value: string }[];
  silver_rate?: string | null;
  /** A Product Order bill: its advance still applied after the edit. */
  order_id?: number | null;
  order_advance?: string;
  /** ERP-DEV-074: every line after the edit (its discount share and value). */
  lines?: { product_id: number; tag_number: string; sale_value: string; discount_amount: string; line_value: string; added: boolean;
    /** Owner 2026-12-24: the making charge and Sale MC after the edit; ``repriced`` when edited. */
    pricing?: string; mc_value?: string; sale_mc?: string | null; repriced?: boolean }[];
  /** Savings scheme reapplied by the edit (owner 2026-12-23); absent when the bill has none or only details change. */
  scheme_disb_no?: string; scheme_before?: string | null; scheme_paid?: string | null; scheme_returned?: string | null;
  scheme_waiver_before?: string | null; scheme_waiver?: string | null; scheme_rate?: string | null;
  scheme_grams_before?: string | null; scheme_grams?: string | null;
}

export interface EditAddLine { product_id: number; delivered: boolean; discount_type?: "pct" | "amount" | null; discount_value?: string | null;
  sale_mc?: string; sale_value?: string }
/** Owner 2026-12-24 (D4): a line already on the bill with its Sale MC or Sale Value edited. */
export interface EditRepriceLine { product_id: number; sale_mc?: string; sale_value?: string }

export interface EditDraft {
  remove_product_ids: number[];
  discount_mode: string;
  discount_pct: string | null;
  final_amount: string | null;
  add_lines?: EditAddLine[];
  reprice?: EditRepriceLine[];
  silver_rate?: string | null;
  employee_id?: number | null;
}

export function useEditPreview(id: number, draft: EditDraft, enabled: boolean) {
  return useQuery({
    queryKey: ["sale-edit-preview", id, draft],
    queryFn: async () => (await api.post<EditPreview>(`/sales/${id}/edit-preview`, draft)).data,
    enabled: Boolean(id) && enabled,
    placeholderData: (prev) => prev,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    // "customers" / "customer": their financials (No of Sales, Sales Value, ...) follow every bill.
    for (const key of ["sales", "sale", "gst", "sale-cancel-preview", "sale-edit-preview", "customer-balance", "customer-balance-history", "customers", "customer",
      "inventory", "asset", "dealer-outstanding", "dealer-balance", "dashboard-summary", "orders", "order"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useCreateSale() {
  const invalidate = useInvalidate();
  return useMutation({
    /** ``missed``: a sale of an earlier month entered today (GST, gst:close). */
    mutationFn: async ({ payload, key, missed }: { payload: Record<string, unknown>; key: string; missed?: boolean }) => {
      const res = await api.post<SaleDetail>(missed ? "/sales/missed" : "/sales", payload, { headers: { "Idempotency-Key": key } });
      return { ...res.data, replayed: res.headers["idempotent-replayed"] === "true" };
    },
    onSuccess: invalidate,
  });
}

export function useCancelSale(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) =>
      (await api.post<SaleDetail>(`/sales/${id}/cancel`, payload, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: invalidate,
  });
}

/** Correct the tax details of a bill's invoice (GST Phase 1B, Admin). */
export function useCorrectInvoice(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) =>
      (await api.post<SaleDetail>(`/sales/${id}/correct`, payload, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: invalidate,
  });
}

export function useEditSale(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) =>
      (await api.post<SaleDetail>(`/sales/${id}/edit`, payload, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: invalidate,
  });
}

/** Mark sold items delivered (one or several bills). Nothing financial changes. */
export function useDeliver() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ ids, key }: { ids: number[]; key: string }) =>
      (await api.post<{ sale_ids: number[] }>("/sales/deliver", { sale_item_ids: ids }, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: invalidate,
  });
}

/** Collect money against a customer bill's outstanding amount (optionally delivering items). */
export function useCollectPayment(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) =>
      (await api.post<SaleDetail | CollectionPaper>(`/sales/${id}/collect`, payload, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: invalidate,
  });
}

// ------------------------------------------------------------------ invoice and print settings
export type { PrintColumn };
export type { ArtworkKind, Invoice, PrintSettings, PrintSettingsOut, PrintableInvoice, SchemeOnBill };





export function useInvoice(id: number | undefined, statement = false) {
  return useQuery({
    ...FRESH_PRINT,
    queryKey: ["sale-invoice", id, statement],
    queryFn: async () => (await api.get<PrintableInvoice>(`/sales/${id}/invoice`, { params: statement ? { statement } : {} })).data,
    enabled: Boolean(id),
  });
}

export const SALE_INVOICE = "sale_invoice";

/** Settings → Sales Configuration (owner 2026-12-24), kept with the print settings. */
export const SALES_CONFIG = "sales_config";
export interface SalesConfig { allow_non_tag_entry: boolean }
export interface SalesConfigOut { version: number; settings: SalesConfig }

export function useSalesConfig(enabled = true) {
  return useQuery({
    queryKey: ["print-settings", SALES_CONFIG],
    queryFn: async () => (await api.get<SalesConfigOut>(`/print-settings/${SALES_CONFIG}`)).data,
    enabled,
  });
}

export function useSaveSalesConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { base_version: number; settings: SalesConfig }) =>
      (await api.put<SalesConfigOut>(`/print-settings/${SALES_CONFIG}`, body)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["print-settings", SALES_CONFIG] }),
  });
}

/** Non-Tag Entry from Add Sale: creates the piece (as Non-Tag Entry does) and returns it ready for the bill. One key
 *  per popup; a retry with the same key returns the same piece and creates nothing. */
export async function createNonTagForSale(payload: Record<string, unknown>, key: string): Promise<SellablePiece> {
  return (await api.post<SellablePiece>("/sales/non-tag-items", payload, { headers: { "Idempotency-Key": key } })).data;
}

export function usePrintSettings(enabled = true) {
  return useQuery({
    queryKey: ["print-settings", SALE_INVOICE],
    queryFn: async () => (await api.get<PrintSettingsOut>(`/print-settings/${SALE_INVOICE}`)).data,
    enabled,
  });
}

export function useSavePrintSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { base_version: number; settings: PrintSettings }) =>
      (await api.put<PrintSettingsOut>(`/print-settings/${SALE_INVOICE}`, body)).data,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["print-settings"] }); qc.invalidateQueries({ queryKey: ["sale-invoice"] }); },
  });
}

/** Upload / remove the logo of a document type's print settings (default: the sale invoice). */
export function useLogo(docType: string = SALE_INVOICE) {
  const qc = useQueryClient();
  const done = () => { qc.invalidateQueries({ queryKey: ["print-settings"] }); qc.invalidateQueries({ queryKey: ["print-logo"] }); };
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return (await api.post<PrintSettingsOut>(`/print-settings/${docType}/logo`, form)).data;
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => (await api.delete<PrintSettingsOut>(`/print-settings/${docType}/logo`)).data,
    onSuccess: done,
  });
  return { upload, remove };
}

/** The logo as an object URL (the endpoint needs the bearer token, so an <img src> cannot fetch it). */
export function useLogoUrl(hasLogo: boolean, version: number, docType: string = SALE_INVOICE) {
  return useQuery({
    queryKey: ["print-logo", docType, version],
    queryFn: async () => URL.createObjectURL((await api.get<Blob>(`/print-settings/${docType}/logo`, { responseType: "blob" })).data),
    enabled: hasLogo,
    staleTime: Infinity,
  });
}

/** Upload / remove the digital copy's heading artwork or watermark (owner 2026-12-24). */
export function useArtwork(kind: ArtworkKind) {
  const qc = useQueryClient();
  const done = () => { qc.invalidateQueries({ queryKey: ["print-settings"] }); qc.invalidateQueries({ queryKey: ["print-artwork"] }); };
  const upload = useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return (await api.post<PrintSettingsOut>(`/print-settings/${SALE_INVOICE}/artwork/${kind}`, form)).data;
    },
    onSuccess: done,
  });
  const remove = useMutation({
    mutationFn: async () => (await api.delete<PrintSettingsOut>(`/print-settings/${SALE_INVOICE}/artwork/${kind}`)).data,
    onSuccess: done,
  });
  return { upload, remove };
}

/** A digital-copy image as an object URL (the endpoint needs the bearer token). */
export function useArtworkUrl(kind: ArtworkKind, present: boolean, version: number) {
  return useQuery({
    queryKey: ["print-artwork", kind, version],
    queryFn: async () => URL.createObjectURL((await api.get<Blob>(`/print-settings/${SALE_INVOICE}/artwork/${kind}`, { responseType: "blob" })).data),
    enabled: present,
    staleTime: Infinity,
  });
}

export interface SupplyTaxes { cgst: string; sgst: string; igst: string; labels: string[]; error: string }
export interface SaleContext {
  bill_date: string; silver_rate: string | null; intra: SupplyTaxes; inter: SupplyTaxes;
  /** A Repair order's bill: the Tax Master's "Repair" / "Repair_Others" rows (18 %). */
  repair_intra?: SupplyTaxes | null; repair_inter?: SupplyTaxes | null;
  /** ERP-DEV-067: active employees. */
  employees?: { id: number; code: string; name: string }[];
}

/** The bill date's 99.9 rate (Silver Rate default) and the GST rates of each supply. */
export function useSaleContext(billDate: string) {
  return useQuery({
    queryKey: ["sale-context", billDate],
    queryFn: async () => (await api.get<SaleContext>("/sales/context", { params: { bill_date: billDate } })).data,
  });
}

/** The savings scheme use of a bill, as stored (backend SchemeOnBill). */
