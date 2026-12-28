import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import type { ListQuery } from "@/core/listState";
import type { Basis, Method } from "./returnRules";

/** A tagged piece that can be returned (or is on the return). */
export interface Piece {
  product_id: number;
  tag_number: string;
  status: string;
  dealer_id: number | null;
  dealer_name: string;
  short_code: string;
  purchase_id: number;
  receipt_no: string;
  purchase_date: string | null;
  purchase_item_id: number;
  line_no: number;
  transaction_type: string;
  weighted: boolean;
  category: string;
  subcategory: string;
  purity: string | null;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  wastage: string;
  wst_type: string;
  mc: string;
  mc_type: string;
  mc_amount: string;
  purchase_rate: string;
  piece_rate: string;
  purchase_value: string | null;
}

export interface LotLine {
  purchase_item_id: number;
  line_no: number;
  transaction_type: string;
  weighted: boolean;
  category: string;
  subcategory: string;
  purity: string | null;
  pcs: number;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  mc_amount: string;
  sub_total: string;
  rate_per_gram: string;
  piece_rate: string;
  wastage: string;
  wst_type: string;
  tagged_qty: number;
  tagged_g_wt: string;
  sold_qty: number;
  returned_tagged_qty: number;
  other_qty: number;
  returned_untagged_qty: number;
  returned_untagged_g_wt: string;
  pending_qty: number;
  pending_g_wt: string;
  tagged_value: string | null;
  untagged_returned_value: string | null;
  unallocated_value: string | null;
  pieces: Piece[];
}

export interface Lot {
  purchase_id: number;
  receipt_no: string;
  purchase_date: string | null;
  dealer_id: number | null;
  dealer_name: string;
  short_code: string;
  lines: LotLine[];
}

export interface ReturnItem {
  line_no: number;
  kind: "tagged" | "untagged";
  product_id: number | null;
  purchase_id: number;
  purchase_item_id: number;
  qty: number;
  weighted: boolean;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  mc_amount: string;
  purchase_value: string | null;
  cost_discrepancy: string | null;
  default_amount: string;
  settle_value: string;
  debit_value: string;
  debit_metal: string;
  snapshot: Record<string, string | number | null>;
}

export interface Application { target: "purchase" | "return"; purchase_id: number | null; ref: string; value: string; metal: string }

/** One dealer's return as calculated (preview) or saved. */
export interface ReturnBlock {
  dealer_id: number;
  dealer_name: string;
  short_code: string;
  contact_number: string;
  method: Method;
  metal_basis: Basis | null;
  method_label: string;
  items: ReturnItem[];
  total_pcs: number;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  purchase_value: string;
  mc_total: string;
  default_amount: string;
  settle_amount: string;
  amount_reason: string;
  settle_metal: string;
  ledger_value: string;
  ledger_metal: string;
  applications: Application[];
  applied_value: string;
  applied_metal: string;
  due_value: string;
  goods_due_value: string;       // without the GST of the dealer's credit notes, as printed
  due_metal: string;
  balance_before_value: string;
  balance_before_metal: string;
  balance_after_value: string;
  balance_after_metal: string;
  remark: string;
  warnings: string[];
}

export interface ReturnDetail extends ReturnBlock {
  id: number;
  return_no: string;
  batch_id: number;
  return_date: string;
  status: "active" | "cancelled";
  version: number;
  reason: string;
  /** The dealer's details of the day; `shop`: the address of a branch that has its own. */
  document: Record<string, string> & { shop?: { address: string; phone: string } };
  dealer_settled_value: string;
  dealer_settled_metal: string;
  settled_by: string[];
  cancel_reason: string;
  cancelled_at: string | null;
  created_by_name: string;
  created_at: string;
  batch_return_ids: number[];
  history: { action: string; created_at: string; actor_name: string; reason: string; version: number | null }[];
}

export interface Batch { batch_id: number; returns: ReturnDetail[] }

export interface ReturnRow {
  id: number;
  return_no: string;
  return_date: string;
  dealer_id: number;
  dealer_name: string;
  short_code: string;
  contact_number: string;
  status: "active" | "cancelled";
  version: number;
  method: Method;
  metal_basis: Basis | null;
  method_label: string;
  total_pcs: number;
  gross_wt: string;
  pure_wt: string;
  purchase_value: string;
  settle_amount: string;
  settle_metal: string;
  ledger_value: string;
  ledger_metal: string;
  due_value: string;
  due_metal: string;
  dealer_settled_value: string;
  dealer_settled_metal: string;
  receipt_nos: string;
  remark: string;
  created_by_name: string;
}

export interface ReturnSummary {
  count: number; total_pcs: number; gross_wt: string; pure_wt: string; purchase_value: string; settle_amount: string;
  settle_metal: string; due_value: string; due_metal: string; outstanding_value: string; outstanding_metal: string;
}

export interface PagedReturns { items: ReturnRow[]; total: number; page: number; page_size: number; summary: ReturnSummary }

export interface ReturnFilters {
  date_from: string;
  date_to: string;
  dealer_id: number | null;
  short_code: string;
  contact_number: string;
  return_no: string;
  receipt_no: string;
  tag_number: string;
  category_id: number | null;
  subcategory_id: number | null;
  method: string;
  status: string;
}

export const EMPTY_RETURN_FILTERS: ReturnFilters = {
  date_from: "", date_to: "", dealer_id: null, short_code: "", contact_number: "", return_no: "", receipt_no: "",
  tag_number: "", category_id: null, subcategory_id: null, method: "", status: "",
};

/** What the API takes for one item. */
export type ItemIn = { product_id: number } | { purchase_item_id: number; qty: number; gross_wt?: string };

export interface DealerBlockIn {
  dealer_id: number;
  method: Method;
  metal_basis: Basis | null;
  settle_amount: string | null;
  amount_reason: string;
  remark: string;
  items: ItemIn[];
}

export type ReturnQuery = ListQuery & { search: string; filters: ReturnFilters };

export async function fetchReturnsPage(q: ReturnQuery): Promise<PagedReturns> {
  return (await api.get<PagedReturns>("/purchase-returns", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir,
      search: q.search || undefined, ...filterParams({ ...q.filters }),
    },
  })).data;
}

export function useReturns(q: ReturnQuery) {
  return useQuery({ queryKey: ["purchase-returns", q], queryFn: () => fetchReturnsPage(q), placeholderData: keepPreviousData });
}

export function useReturn(id: number | undefined) {
  return useQuery({
    queryKey: ["purchase-return", id],
    queryFn: async () => (await api.get<ReturnDetail>(`/purchase-returns/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useBatch(id: number | undefined) {
  return useQuery({
    queryKey: ["purchase-return", "batch", id],
    queryFn: async () => (await api.get<Batch>(`/purchase-returns/batches/${id}`)).data,
    enabled: Boolean(id),
  });
}

export async function fetchPiece(tag: string): Promise<Piece> {
  return (await api.get<Piece>("/purchase-returns/piece", { params: { tag } })).data;
}

export async function fetchLot(receiptNo: string, returnId?: number): Promise<Lot> {
  return (await api.get<Lot>("/purchase-returns/lot", { params: { receipt_no: receiptNo, return_id: returnId } })).data;
}

export async function previewReturns(dealers: DealerBlockIn[], returnId?: number): Promise<ReturnBlock[]> {
  return (await api.post<{ blocks: ReturnBlock[] }>("/purchase-returns/preview", { dealers, return_id: returnId ?? null }))
    .data.blocks;
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["purchase-returns", "purchase-return", "dealer-outstanding", "dealer-balance", "dealers", "dealer",
      "dealer-transactions", "purchases", "purchase", "inventory", "products", "receipt-status", "dashboard-summary"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useCreateReturns() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: { reason: string; dealers: DealerBlockIn[] }; key: string }) => {
      const res = await api.post<Batch>("/purchase-returns", payload, { headers: { "Idempotency-Key": key } });
      return { ...res.data, replayed: res.headers["idempotent-replayed"] === "true" };
    },
    onSuccess: invalidate,
  });
}

export function useAmendReturn(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<ReturnDetail>(`/purchase-returns/${id}`, payload)).data,
    onSuccess: invalidate,
  });
}

export function useCancelReturn() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, version, reason }: { id: number; version: number; reason: string }) =>
      (await api.post<ReturnDetail>(`/purchase-returns/${id}/cancel`, { version, reason })).data,
    onSuccess: invalidate,
  });
}

// ------------------------------------------------------------------ print settings (Return Note)
export const PURCHASE_RETURN_DOC = "purchase_return";

export interface ReturnPrintSettings {
  general: {
    company_name: string; address: string; contact: string; gstin: string; title: string; paper_size: "A4";
    header_text: string; footer_message: string; signature_label: string; dealer_signature_label: string;
    show_logo: boolean;
  };
  columns: { key: string; heading: string; visible: boolean }[];
  sections: Record<string, boolean>;
}

export interface ReturnPrintSettingsOut {
  document_type: string;
  version: number;
  has_logo: boolean;
  gstin_from_registration: boolean;
  settings: ReturnPrintSettings;
  defaults: ReturnPrintSettings;
  catalogue: { key: string; heading: string; visible: boolean; mandatory: boolean }[];
}

export function useReturnPrintSettings(enabled = true) {
  return useQuery({
    queryKey: ["print-settings", PURCHASE_RETURN_DOC],
    queryFn: async () => (await api.get<ReturnPrintSettingsOut>(`/print-settings/${PURCHASE_RETURN_DOC}`)).data,
    enabled,
  });
}

export function useSaveReturnPrintSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { base_version: number; settings: ReturnPrintSettings }) =>
      (await api.put<ReturnPrintSettingsOut>(`/print-settings/${PURCHASE_RETURN_DOC}`, body)).data,
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["print-settings"] }); },
  });
}
