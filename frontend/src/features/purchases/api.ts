import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import type { PlannedDocument } from "@/features/sales/api";
import type { MetalRow } from "@/features/dealerTransactions/settlementRules";
import { TYPE_AHEAD_LIMIT, suggestionLabel, uniqueSuggestions, type Suggestion } from "@/core/typeAhead";

export interface LabelRef { id: number; label: string }
export interface NameRef { id: number; name: string }
export interface DealerRef { id: number; name: string; short_code: string; contact_number: string }

/** Per-line pricing method: "piece" = Piece Rate x Pcs; "gm" = weight-based. */
export type TransactionType = "piece" | "gm";

export interface PurchaseItem {
  id: number;
  line_no: number;
  hsn: LabelRef | null;
  category: NameRef | null;
  subcategory: NameRef | null;
  section: NameRef | null;
  /** Pricing method of the line; null = legacy line (combined calculation). */
  transaction_type: TransactionType | null;
  pcs: number;
  gross_wt: string;
  net_wt: string;
  purity: string;
  /** Owner 2026-12-12: the billed purity kept by a purity correction; null = none. */
  billed_purity?: string | null;
  misc_cost: string;
  stone_cost: string;
  calc_type: string;
  wastage: string;
  wst_type: string;
  tot_wst: string;
  touch_pct: string;
  pure_wt: string;
  mc_value: string;
  mc_units: string;
  mc_per_gram: string;
  mc_amt: string;
  piece_rate: string;
  piece_rate_units: string;
  tot_piece_rate: string;
  rate_per_gram: string;
  /** Other charges converted to weight at this line's Rate/Grm (Charges As Wt only). */
  charges_wt: string;
  sub_total: string;
  tax: LabelRef | null;
  tax_val: string;
  total_with_tax: string;
  remark: string;
  tagged_qty: number;
  tagged_g_wt: string;
  pending_qty: number;
  /** Fields that can no longer change because pieces were tagged from this line. */
  locked_fields: string[];
}

export type PurchaseStatus = "draft" | "posted" | "cancelled";

export interface ChangeLog {
  id: number;
  amendment_no: number;
  change_type: "update" | "add_line" | "remove_line" | "recompute" | "post" | "delete" | "image" | "cancel" | "reverse";
  purchase_item_id: number | null;
  line_no: number | null;
  field: string;
  old_value: string;
  new_value: string;
  reason: string;
  changed_by: number | null;
  changed_by_name: string;
  changed_at: string;
}

/** Dealer CR/DR Details. Signed figures: + Credit (the shop owes the dealer),
 *  - Debit (the dealer owes the shop). Balance = opening (dealer master) + ledger. */
export interface DealerCrDr {
  credit_value: string;
  debit_value: string;
  credit_metal: string;
  debit_metal: string;
  opening_value: string;
  opening_metal: string;
  /** Opening + ledger, without this purchase's own entries. */
  previous_value: string;
  previous_metal: string;
  curr_txn_value: string;
  curr_txn_metal: string;
  /** What this purchase adds to the outstanding balance (0 for Cash and Carry). */
  added_value: string;
  added_metal: string;
  bal_value: string;
  bal_metal: string;
  /** false: a historical purchase, recorded before the dealer ledger. */
  in_ledger: boolean;
}

export interface TaxLine { label: string; tax_type: string; rate: string; amount: string }

export interface Purchase {
  id: number;
  receipt_no: string | null;
  /** The number issued before the current Receipt No format (renumbered 2026-12-09), if any. */
  original_receipt_no: string | null;
  status: PurchaseStatus;
  posted_at: string | null;
  invoice_no: string;
  transaction_date: string | null;
  dealer: DealerRef | null;
  product_type: LabelRef | null;
  received_type: string;
  category_display: string;
  subcategory_display: string;
  floor_display: string;
  section_display: string;
  gross_wt: string;
  net_wt: string;
  tot_piece_rate: string;
  pure_wt: string;
  bill_value: string;
  tax_amount: string;
  total_with_tax: string;
  current_rate: string;
  /** Purchase List Metal Rate (ERP-DEV-010): the Rate/Grm shared by every weight line, or a
   *  historical purchase's Current Rate; null when there is none. */
  metal_rate: string | null;
  /** 2 = settlement rules; null = historical (original calculation, not in the ledger). */
  calc_version: number | null;
  total_cost_value: string;
  settle_pure_wt: string;
  pay_amount: string;
  /** Credit: the chosen mode. Cash and Carry: derived from the payments (one mode, "Split", or ""). */
  payment_mode: string;
  updated_at: string;
}

/** One payment of a Cash and Carry purchase (split payments, 2026-12-08). */
export interface PurchasePayment {
  id: number;
  line_no: number;
  mode: string;
  amount: string;
  reference: string;
}

/** The Metal Invoice of silver given on a Cash and Carry purchase (owner 2026-12-26). */
export interface SilverFigures {
  hsn_code: string; rate_per_gram: string; tax_rate: string; supply: string; pure_wt: string;
  taxable: string; cgst: string; sgst: string; igst: string; total: string;
}
export interface SilverOut extends SilverFigures {
  transaction_id: number; txn_no: string; txn_date: string; status: "active" | "cancelled";
  rows: { gross_wt: string; purity_pct: string; pure_wt: string }[]; invoice_no: string; dealer_owes: string;
}
export interface SilverPreview { figures: SilverFigures | null; txn_date: string | null; documents: PlannedDocument[]; warnings: string[] }

export interface PurchaseDetail extends Purchase {
  branch_id: number;
  dealer_id: number | null;
  product_type_id: number | null;
  txn_type: string;
  txn_adjust_type: string;
  business_model: string;
  cr_days: number;
  credit_date: string | null;
  bill_value_by: string;
  hallmark_charge: string;
  hm_tax_pct: string;
  hm_tax_value: string;
  hm_tax_with_charge: string;
  tax_detail_id: number | null;
  tax_detail: LabelRef | null;
  tax_basis: string;
  tax_type: string;
  tax_detail_sgst_id: number | null;
  tax_detail_sgst: LabelRef | null;
  tax_lines: TaxLine[];
  /** GST Phase 1A: what the purchase keeps for itself (rates and parts: null = split not available). */
  supplier_invoice_date: string | null;
  supplier_gstin: string;
  supplier_state_code: string;
  supplier_reg_type: string;
  cgst_rate: string | null;
  sgst_rate: string | null;
  igst_rate: string | null;
  cgst: string | null;
  sgst: string | null;
  igst: string | null;
  tax_source: string;
  gst_warning: string;
  /** No rate was kept: an amendment must choose the tax again. */
  tax_choice_needed: boolean;
  /** GST Phase 1B: the shop pays the GST itself, and the setting "silver as two sales" kept at posting. */
  reverse_charge: boolean;
  metal_two_supply: boolean | null;
  /** Why an imported purchase cannot be amended or cancelled. */
  import_blocked: string;
  metal_value: string;
  other_charges: string;
  gross_value: string;
  tax_base: string;
  charges_wt: string;
  round_off: string;
  tcs_collected: string;
  remark: string;
  invoice_total: string;
  silver: SilverOut | null;
  /** Cash and Carry payments (empty for Credit). */
  payments: PurchasePayment[];
  payments_total: string;
  /** Net Payable - payments total (negative when overpaid). */
  payment_balance: string;
  payment_status: "not_applicable" | "not_required" | "complete" | "incomplete" | "overpaid";
  /** A Cash and Carry purchase recorded with a single Payment Mode before split payments
   *  (no payment rows): that mode; else null. */
  recorded_payment_mode: string | null;
  image_path: string;
  tds_applicable_amt: string;
  tds_slab_pct: string;
  tds_amount: string;
  total_pcs: number;
  mc_amt: string;
  stone_cost: string;
  misc_cost: string;
  posted_by_name: string;
  cancelled_at: string | null;
  cancelled_by_name: string;
  cancel_reason: string;
  amendment_count: number;
  tagged_qty: number;
  items: PurchaseItem[];
  cr_dr: DealerCrDr;
}

export interface PurchaseSummary {
  count: number;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  bill_value: string;
  total_with_tax: string;
  total_cost_value: string;
}

export interface PagedPurchases {
  items: Purchase[];
  total: number;
  page: number;
  page_size: number;
  summary: PurchaseSummary;
}

/** The Purchase List filter panel (ERP-DEV-012); every field given must match. */
export interface PurchaseFilters {
  date_from: string;          // ISO date, inclusive
  date_to: string;            // ISO date, inclusive (the whole day)
  receipt_no: string;         // current or earlier receipt number
  dealer_id: number | null;   // the searchable Dealer filter (owner 2026-12-22)
  short_code: string;
  contact_number: string;
  product_type_id: number | null;
  invoice_no: string;
  status: "" | "draft" | "posted" | "cancelled";
}

export const EMPTY_PURCHASE_FILTERS: PurchaseFilters = {
  date_from: "", date_to: "", receipt_no: "", dealer_id: null, short_code: "",
  contact_number: "", product_type_id: null, invoice_no: "", status: "",
};

export interface PurchaseQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  filters?: PurchaseFilters;
}

/** One page of the Purchase List (also used, page by page, by "Download All"). */
export async function fetchPurchasesPage(q: PurchaseQuery): Promise<PagedPurchases> {
  const params: Record<string, unknown> = { page: q.page, page_size: q.pageSize, ...filterParams({ ...(q.filters ?? {}) }) };
  if (q.search) params.search = q.search;
  if (q.sortBy) { params.sort_by = q.sortBy; params.sort_dir = q.sortDir ?? "desc"; }
  return (await api.get<PagedPurchases>("/purchases", { params })).data;
}

export function usePurchases(q: PurchaseQuery) {
  return useQuery({
    queryKey: ["purchases", q],
    queryFn: () => fetchPurchasesPage(q),
    placeholderData: keepPreviousData,
  });
}

export function usePurchase(id: number | undefined) {
  return useQuery({
    queryKey: ["purchase", id],
    queryFn: async () => (await api.get<PurchaseDetail>(`/purchases/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useCreatePurchase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<PurchaseDetail>("/purchases", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["purchases"] }),
  });
}

export function useUpdatePurchase(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<PurchaseDetail>(`/purchases/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purchases"] });
      qc.invalidateQueries({ queryKey: ["purchase", id] });
    },
  });
}

/** Drafts only — a posted purchase is cancelled, never deleted. */
export function useDeletePurchase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`/purchases/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["purchases"] }),
  });
}

function useInvalidatePurchase() {
  const qc = useQueryClient();
  return (id: number) => {
    qc.invalidateQueries({ queryKey: ["purchases"] });
    qc.invalidateQueries({ queryKey: ["purchase", id] });
    qc.invalidateQueries({ queryKey: ["purchase-history", id] });
    qc.invalidateQueries({ queryKey: ["receipt"] });
    qc.invalidateQueries({ queryKey: ["inventory"] });
    // Posting, amending and cancelling move dealer ledger balances.
    qc.invalidateQueries({ queryKey: ["dealer-balance"] });
    qc.invalidateQueries({ queryKey: ["dealers"] });   // Current Balance column (ERP-DEV-011)
    qc.invalidateQueries({ queryKey: ["dealer"] });
    // Silver given on a Cash and Carry purchase is a Dealer Transaction with its Metal Invoice.
    for (const key of ["dealer-transactions", "dealer-transaction", "dealer-outstanding", "shop-metal", "gst"]) qc.invalidateQueries({ queryKey: [key] });
  };
}

/** DRAFT -> POSTED: issues the Receipt No and locks the purchase. */
export function usePostPurchase() {
  const invalidate = useInvalidatePurchase();
  return useMutation({
    mutationFn: async ({ id, silver = [], silver_hsn = null }: { id: number; silver?: MetalRow[]; silver_hsn?: string | null }) =>
      (await api.post<PurchaseDetail>(`/purchases/${id}/post`, { silver, silver_hsn })).data,
    onSuccess: (d) => invalidate(d.id),
  });
}

/** The Metal Invoice of the silver entered; nothing is saved. The query key is the entry itself. */
export function useSilverPreview(body: Record<string, unknown> | null) {
  return useQuery({
    queryKey: ["purchase-silver", body], enabled: body != null, retry: false, staleTime: 0,
    placeholderData: (prev?: SilverPreview) => prev,
    queryFn: async () => (await api.post<SilverPreview>("/purchases/silver-preview", body)).data,
  });
}

/** Controlled amendment of a POSTED purchase (purchase:amend). */
export function useAmendPurchase(id: number) {
  const invalidate = useInvalidatePurchase();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<PurchaseDetail>(`/purchases/${id}/amend`, payload)).data,
    onSuccess: () => invalidate(id),
  });
}

/** Controlled cancellation of a POSTED purchase: kept for history, tagged pieces reversed. */
export function useCancelPurchase() {
  const invalidate = useInvalidatePurchase();
  return useMutation({
    mutationFn: async ({ id, reason }: { id: number; reason: string }) =>
      (await api.post<PurchaseDetail>(`/purchases/${id}/cancel`, { reason })).data,
    onSuccess: (d) => invalidate(d.id),
  });
}

export function usePurchaseHistory(id: number | undefined, enabled = true) {
  return useQuery({
    queryKey: ["purchase-history", id],
    queryFn: async () => (await api.get<ChangeLog[]>(`/purchases/${id}/history`)).data,
    enabled: Boolean(id) && enabled,
  });
}

export function useDealerBalance(dealerId: number | null) {
  return useQuery({
    queryKey: ["dealer-balance", dealerId],
    queryFn: async () => (await api.get<DealerCrDr>(`/purchases/dealer/${dealerId}/balance`)).data,
    enabled: Boolean(dealerId),
  });
}

export function useDealerOptions() {
  return useQuery({
    queryKey: ["dealer-options"],
    queryFn: async () => {
      const data = (await api.get<{ items: { id: number; name: string; short_code: string }[] }>(
        "/dealers", { params: { page: 1, page_size: 200 } },
      )).data;
      return data.items;
    },
    staleTime: 60_000,
  });
}

/** Purchase List > Purchase ID type-ahead (Phase 3, item 8): current or earlier Purchase ID. */
export async function suggestPurchaseIds(q: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<PagedPurchases>("/purchases", { params: { receipt_no: q, page_size: TYPE_AHEAD_LIMIT }, signal });
  return uniqueSuggestions(data.items.filter((p) => p.receipt_no).map((p) => ({
    value: p.receipt_no!,
    label: suggestionLabel(
      p.receipt_no,
      p.original_receipt_no ? `earlier ${p.original_receipt_no}` : null,
      p.dealer?.name,
      p.transaction_date ? p.transaction_date.split("-").reverse().join("-") : null,
    ),
  })));
}
