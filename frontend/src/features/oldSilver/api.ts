import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { ProcessStatus } from "./oldSilverRules";

/** Exchange old silver of an active bill (not the shop's own pieces). Values: cost holders only. */
export interface ExchangeItem {
  id: number;
  sale_id: number;
  bill_no: string;
  bill_date: string;
  party_name: string;
  line_no: number;
  category_name: string;
  subcategory_name: string;
  gross_wt: string;
  net_wt: string;
  purity_pct: string;
  pure_wt: string;
  value: string | null;
  process_status: ProcessStatus;
  batch_id: number | null;
  batch_no: string;
  batch_kind: string;
}

export interface ExchangeTotals { count: number; gross_wt: string; pure_wt: string; value: string | null }

export interface ExchangeList {
  items: ExchangeItem[];
  total: number;
  page: number;
  page_size: number;
  totals: Record<ProcessStatus, ExchangeTotals>;
}

export interface PieceRow {
  id: number;
  tag_number: string;
  gross_wt: string;
  pure_wt: string;
  status: string;
  purchase_value: string | null;
}

export interface BatchLine {
  id: number;
  line_no: number;
  old_silver_item_id: number;
  sale_id: number;
  bill_no: string;
  bill_date: string | null;
  category_id: number | null;
  category_name: string;
  subcategory_id: number | null;
  subcategory_name: string;
  gross_wt: string;
  net_wt: string;
  purity_pct: string;
  pure_wt: string;
  value: string | null;
  is_active: boolean;
  closed: boolean;
  tagged_count: number;
  tagged_wt: string;
  pending_wt: string;
  done: boolean;
  pieces: PieceRow[];
}

export interface Batch {
  id: number;
  batch_no: string;
  kind: "melting" | "receipt";
  batch_date: string;
  status: string;
  remark: string;
  item_count: number;
  gross_wt: string;
  net_wt: string;
  pure_wt: string;
  value: string | null;
  recovered_pure_wt: string | null;
  melting_pct: string | null;
  loss_wt: string | null;
  processed_at: string | null;
  cancel_reason: string;
  cancelled_at: string | null;
  created_at: string | null;
  tagged_count: number;
  can_cancel: boolean;
  cancel_blocker: string;
}

export interface BatchDetail extends Batch { lines: BatchLine[] }

/** ``sort_by`` / ``sort_dir``: the header sort, done by the server before paging. */
type Sort = { sort_by?: string; sort_dir?: "asc" | "desc" };

export interface ItemFilters extends Sort { status?: ProcessStatus | ""; date_from?: string; date_to?: string; search?: string }

const clean = (o: Record<string, unknown>) =>
  Object.fromEntries(Object.entries(o).filter(([, v]) => v !== "" && v !== undefined && v !== null));

export const fetchExchangeItems = async (f: ItemFilters, page: number, pageSize: number) =>
  (await api.get<ExchangeList>("/old-silver/items", { params: clean({ ...f, page, page_size: pageSize }) })).data;

export function useExchangeItems(f: ItemFilters, page: number, pageSize: number) {
  return useQuery({
    queryKey: ["old-silver-items", f, page, pageSize],
    queryFn: () => fetchExchangeItems(f, page, pageSize),
    placeholderData: keepPreviousData,
  });
}

export const fetchBatches = async (kind: "melting" | "receipt", page: number, pageSize: number, status = "",
  sort: Sort = {}) =>
  (await api.get<{ items: Batch[]; total: number }>("/old-silver/batches",
    { params: clean({ kind, status, page, page_size: pageSize, ...sort }) })).data;

export function useBatches(kind: "melting" | "receipt", page: number, pageSize: number, status = "", sort: Sort = {}) {
  return useQuery({
    queryKey: ["old-silver-batches", kind, status, page, pageSize, sort],
    queryFn: () => fetchBatches(kind, page, pageSize, status, sort),
    placeholderData: keepPreviousData,
  });
}

/** The Old Silver Receipt with exactly this ID, for the Tagging screen's search. */
export async function findOldSilverReceipt(no: string): Promise<number | null> {
  const { data } = await api.get<{ items: Batch[] }>("/old-silver/batches", { params: { kind: "receipt", search: no, page_size: 20 } });
  return data.items.find((b) => b.batch_no.toUpperCase() === no.toUpperCase())?.id ?? null;
}

export function useBatch(id: number | null) {
  return useQuery({
    queryKey: ["old-silver-batch", id],
    queryFn: async () => (await api.get<BatchDetail>(`/old-silver/batches/${id}`)).data,
    enabled: !!id,
  });
}

function useInvalidate() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["old-silver-items", "old-silver-batches", "old-silver-batch", "shop-metal", "inventory"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useCreateBatch() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ kind, itemIds, key }: { kind: "melting" | "receipts"; itemIds: number[]; key: string }) =>
      (await api.post<BatchDetail>(`/old-silver/${kind}`, { item_ids: itemIds },
        { headers: { "Idempotency-Key": key } })).data,
    onSuccess: done,
  });
}

export function useProcessMelting() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, pure, pct }: { id: number; pure?: string; pct?: string }) =>
      (await api.post<BatchDetail>(`/old-silver/melting/${id}/process`,
        pure ? { recovered_pure_wt: pure } : { melting_pct: pct })).data,
    onSuccess: done,
  });
}

export function useCancelBatch() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ id, reason }: { id: number; reason: string }) =>
      (await api.post<BatchDetail>(`/old-silver/batches/${id}/cancel`, { reason })).data,
    onSuccess: done,
  });
}

export interface TagPieceIn {
  gross_wt: string;
  sale_mc: string;
  sale_mc_type: "/gm" | "/pcs";
  sale_price?: string;
  category_id: number | null;
  subcategory_id: number | null;
  section_id: number | null;
}

export function useTagLine() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ batchId, lineId, items, key }: { batchId: number; lineId: number; items: TagPieceIn[]; key: string }) =>
      (await api.post<{ created: { id: number; tag_number: string }[] }>(`/old-silver/receipts/${batchId}/lines/${lineId}/tag`, { items },
        { headers: { "Idempotency-Key": key } })).data,
    onSuccess: done,
  });
}

export function useCloseLine() {
  const done = useInvalidate();
  return useMutation({
    mutationFn: async ({ batchId, lineId, reason }: { batchId: number; lineId: number; reason: string }) =>
      (await api.post<BatchDetail>(`/old-silver/receipts/${batchId}/lines/${lineId}/close`, { reason })).data,
    onSuccess: done,
  });
}

// ------------------------------------------------------------------ Shop Metal Stock
export interface MetalSummary { balance: string; activated_at: string; opening_set: boolean }

export interface Movement {
  id: number;
  movement_date: string;
  source_type: string;
  source_id: number | null;
  source_version: number | null;
  reference: string;
  pure_wt: string;
  gross_wt: string | null;
  purity_pct: string | null;
  balance_after: string;
  reverses_id: number | null;
  reason: string;
  created_by_name: string;
  created_at: string | null;
}

export function useMetalSummary(enabled = true) {
  return useQuery({
    queryKey: ["shop-metal", "summary"],
    queryFn: async () => (await api.get<MetalSummary>("/shop-metal")).data,
    enabled,
  });
}

export const fetchMovements = async (params: { date_from?: string; date_to?: string; source_type?: string } & Sort, page: number,
  pageSize: number) =>
  (await api.get<{ items: Movement[]; total: number }>("/shop-metal/movements",
    { params: clean({ ...params, page, page_size: pageSize }) })).data;

export function useMovements(params: { date_from?: string; date_to?: string; source_type?: string } & Sort, page: number,
  pageSize: number) {
  return useQuery({
    queryKey: ["shop-metal", "movements", params, page, pageSize],
    queryFn: () => fetchMovements(params, page, pageSize),
    placeholderData: keepPreviousData,
  });
}

export interface MetalEntryIn {
  pure_wt?: string;
  gross_wt?: string;
  purity_pct?: string;
  movement_date?: string;
  reason: string;
  direction?: "add" | "reduce";
}

export function useMetalEntry() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ kind, body }: { kind: "opening" | "adjustments"; body: MetalEntryIn }) =>
      (await api.post<Movement>(`/shop-metal/${kind}`, clean({ ...body }))).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["shop-metal"] }),
  });
}
