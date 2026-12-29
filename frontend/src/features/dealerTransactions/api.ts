import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import type { ListQuery } from "@/core/listState";
import type { TaxDocument } from "@/features/gst/api";
import type { PlannedDocument } from "@/features/sales/api";
import type { Direction } from "./settlementRules";

/** A liability the dealer transaction can settle. Sale bills (Stage 5, ERP-DEV-042) are the
 * dealer's active sale bills with an amount due, and Purchase Return Notes what a return leaves
 * owed by the dealer: Debits settled only by a Receive. A bill credit (``sale_credit``, owner
 * 2026-12-19) is what a dealer sale bill left the dealer (money kept on a cancelled bill, an
 * exchange excess kept as credit): a Credit settled only by a Pay. ``metal_gst`` (GST Phase 1B) is the GST of a
 * silver entry that no settled row took: money only. */
export type Target = "opening" | "purchase" | "sale" | "purchase_return" | "sale_credit" | "metal_gst";

export interface OutstandingRow {
  target: Target;
  purchase_id: number | null;
  sale_id?: number | null;
  purchase_return_id?: number | null;
  gst_txn_id?: number | null;
  ref: string;
  date: string | null;
  txn_adjust_type: string;
  due_date?: string | null;
  net_payable?: string | null;   // sale bills: Net Payable
  paid?: string | null;          // sale bills: money paid at the counter (net of refunds)
  original_value: string;
  original_metal: string;
  settled_value: string;
  settled_metal: string;
  returned_value?: string;       // purchases: what active Purchase Returns took off it (signed)
  returned_metal?: string;
  remaining_value: string;
  remaining_metal: string;
}

export interface DealerOutstanding {
  dealer_id: number;
  dealer_name: string;
  short_code: string;
  contact_number: string;
  balance_value: string;
  balance_metal: string;
  opening_value: string;
  opening_metal: string;
  rows: OutstandingRow[];
  today_rate: string | null;
  today_rate_date: string;
}

export interface Allocation {
  id: number;
  version: number;
  target: Target;
  purchase_id: number | null;
  sale_id?: number | null;
  purchase_return_id?: number | null;
  gst_txn_id?: number | null;
  ref: string;
  value_by_money: string;
  value_by_metal: string;
  value_by_gst: string;           // settled with the GST of the silver (GST Phase 1B)
  metal_by_metal: string;
  metal_by_money: string;
  conversion_rate: string | null;
  ledger_entry_id: number | null;
  side?: "credit" | "debit" | null;   // Adjust only: credit = the shop owed it, debit = the dealer owed it
}

export interface Exchange {
  id: number;
  version: number;
  kind: "money" | "metal";
  line_no: number;
  mode: string;
  amount: string;
  reference: string;
  gross_wt: string;
  purity_pct: string;
  pure_wt: string;
}

/** GST on the silver of one version (GST Phase 1B). */
export interface MetalGstInfo {
  kind: "given" | "received"; hsn_code: string; pure_wt: string; rate_per_gram: string; tax_rate: string; supply: "intra" | "inter";
  taxable: string; cgst: string; sgst: string; igst: string; round_off: string; gst: string;
  supplier_invoice_no: string; supplier_invoice_date: string | null; open_value: string;
}
export interface SupplierGst {
  taxable: string; cgst: string; sgst: string; igst: string; round_off: string; invoice_no: string; invoice_date: string | null;
}
export interface GstPreview {
  gst: MetalGstInfo | null; charges_gst: boolean; rows: { ref: string; value: string }[]; documents: PlannedDocument[]; warnings: string[];
}

export interface TxnVersion {
  version: number;
  conversion_rate: string | null;
  allocations: Allocation[];
  payments: Exchange[];
  metals: Exchange[];
  money_total: string;
  metal_total: string;
  value_movement: string;
  metal_movement: string;
  gst: MetalGstInfo | null;
}

export interface DealerTxn {
  id: number;
  txn_no: string;
  txn_date: string;
  dealer_id: number;
  dealer_name: string;
  short_code: string;
  direction: Direction;
  status: "active" | "cancelled";
  version: number;
  money_total: string;
  metal_total: string;
  value_settled: string;
  metal_settled: string;
  conversion_rate: string | null;
  remark: string;
  created_by_name: string;
  created_at: string | null;
  /** Silver given on this Cash and Carry purchase: the entry is changed only with it. */
  owner_purchase_id: number | null;
}

export interface DealerTxnDetail extends DealerTxn {
  cancel_reason: string;
  cancelled_at: string | null;
  metal_two_supply: boolean | null;   // the setting saved with the entry; null before the GST register
  current: TxnVersion;
  versions: TxnVersion[];
  history: { action: string; created_at: string | null; actor_name: string; reason: string; version: number | null }[];
}

export interface DealerTxnFilters {
  date_from: string;
  date_to: string;
  txn_no: string;
  dealer_id: number | null;   // the searchable Dealer filter (owner 2026-12-22)
  contact_number: string;
  direction: string;
  status: string;
}

export const EMPTY_TXN_FILTERS: DealerTxnFilters = {
  date_from: "", date_to: "", txn_no: "", dealer_id: null, contact_number: "", direction: "", status: "",
};

export interface PagedDealerTxns {
  items: DealerTxn[];
  total: number;
  page: number;
  page_size: number;
  summary: { count: number; money_total: string; metal_total: string; value_settled: string; metal_settled: string };
}

export type DealerTxnQuery = ListQuery & { search: string; filters: DealerTxnFilters };

export async function fetchDealerTxnsPage(q: DealerTxnQuery): Promise<PagedDealerTxns> {
  return (await api.get<PagedDealerTxns>("/dealer-transactions", {
    params: {
      page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir,
      search: q.search || undefined, ...filterParams({ ...q.filters }),
    },
  })).data;
}

export function useDealerTxns(q: DealerTxnQuery) {
  return useQuery({ queryKey: ["dealer-transactions", q], queryFn: () => fetchDealerTxnsPage(q), placeholderData: keepPreviousData });
}

export function useDealerTxn(id: number | undefined) {
  return useQuery({
    queryKey: ["dealer-transaction", id],
    queryFn: async () => (await api.get<DealerTxnDetail>(`/dealer-transactions/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useOutstanding(dealerId: number | null, excludeTxnId?: number) {
  return useQuery({
    queryKey: ["dealer-outstanding", dealerId, excludeTxnId ?? null],
    queryFn: async () => (await api.get<DealerOutstanding>("/dealer-transactions/outstanding", {
      params: { dealer_id: dealerId, exclude_txn_id: excludeTxnId },
    })).data,
    enabled: Boolean(dealerId),
  });
}

/** Dealers for the type-ahead (name, short code or contact number). */
export function useDealerPicker(enabled = true) {
  return useQuery({
    queryKey: ["dealer-options", "with-contact"],
    queryFn: async () => (await api.get<{ items: { id: number; name: string; short_code: string; contact_number: string }[] }>(
      "/dealers", { params: { page: 1, page_size: 1000 } })).data.items,
    staleTime: 60_000,
    enabled,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["dealer-transactions", "dealer-transaction", "dealer-outstanding", "dealer-balance", "dealers",
      "dealer", "purchases", "purchase", "dashboard-summary", "purchase-returns", "purchase-return", "gst"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** What saving would do for GST; the query key is the entry itself, so an unchanged entry is not asked twice. */
export function useGstPreview(txnId: number | undefined, body: Record<string, unknown> | null) {
  return useQuery({
    queryKey: ["dealer-txn-gst", txnId ?? null, body], enabled: body != null, retry: false, staleTime: 0,
    placeholderData: (prev?: GstPreview) => prev,
    queryFn: async () => (await api.post<GstPreview>(`/dealer-transactions/${txnId ? `${txnId}/` : ""}gst-preview`, body)).data,
  });
}

export function useTxnDocuments(id: number) {
  return useQuery({ queryKey: ["gst", "txn-documents", id], queryFn: async () => (await api.get<TaxDocument[]>(`/dealer-transactions/${id}/documents`)).data });
}

export function useAddSupplierInvoice(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (body: { invoice_no: string; invoice_date: string }) =>
      (await api.post<DealerTxnDetail>(`/dealer-transactions/${id}/supplier-invoice`, body)).data,
    onSuccess: invalidate,
  });
}

export function useCreateDealerTxn() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) => {
      const res = await api.post<DealerTxnDetail>("/dealer-transactions", payload, { headers: { "Idempotency-Key": key } });
      return { ...res.data, replayed: res.headers["idempotent-replayed"] === "true" };
    },
    onSuccess: invalidate,
  });
}

export function useAmendDealerTxn(id: number) {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<DealerTxnDetail>(`/dealer-transactions/${id}`, payload)).data,
    onSuccess: invalidate,
  });
}

export function useCancelDealerTxn() {
  const invalidate = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, version, reason }: { id: number; version: number; reason: string }) =>
      (await api.post<DealerTxnDetail>(`/dealer-transactions/${id}/cancel`, { version, reason })).data,
    onSuccess: invalidate,
  });
}
