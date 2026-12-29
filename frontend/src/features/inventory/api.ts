import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import { TYPE_AHEAD_LIMIT, suggestionLabel, uniqueSuggestions, type Suggestion } from "@/core/typeAhead";
import type { HistoryEntry } from "./assetEdit";

export interface LabelRef { id: number; label: string }
export interface NameRef { id: number; name: string }
export interface SpecItem { name: string; value: string }
export interface ChargeItem { charge_type: string; units: string; pieces: number; value: string }

/** Pricing method inherited from the purchase line: "piece" assets have no weight/purity. */
export type AssetTransactionType = "piece" | "gm";

export interface Product {
  id: number;
  tag_number: string;
  /** null: direct (Non-Tag) entry, or tagged from a legacy purchase line. */
  transaction_type?: AssetTransactionType | null;
  rfid_tag_number: string;
  /** Tray Number (owner 2026-12-22): where the piece is kept; "" when not given. Never on the tag. */
  tray_no?: string;
  huid: string;
  receipt_number: string;
  inward_date: string | null;
  age_days: number;
  name: string;
  pcs: number;
  /** A Piece item's Purchase Piece Price is its cost: null without sale:view_cost (owner 2026-12-24). */
  pcs_rate: string | null;
  purchase_rate: string;
  gross_wt: string;
  less_wt: string;
  net_wt: string;
  pure_wt: string;
  avail_wt: string;
  product_type: LabelRef | null;
  category: NameRef | null;
  subcategory: NameRef | null;
  purity: LabelRef | null;
  net_mc: string;
  mc: string;
  mc_type: string;
  /** Sale MC (Phase 3); "0.00" when never set. */
  sale_mc: string;
  /** Owner 2026-12-12: the Sale MC's own type (/gm, /pcs, %) and the Sale Wastage. */
  sale_mc_type?: string;
  sale_wastage?: string;
  sale_wastage_type?: string;
  wastage: string;
  wastage_type: string;
  hm_charge: string;
  hm_tax_pct: string;
  hm_with_tax: string;
  /** null without sale:view_cost on a Piece item tagged from a purchase (it equals its Purchase Piece Price). */
  total_amount: string | null;
  /** Sales Stage 2: the cost (null = Not Available, or hidden without sale:view_cost). */
  purchase_value?: string | null;
  gst_cost?: string | null;
  /** Sale Rate (weight piece; "0.00" = priced at sale) or Sale Piece Price (null = Not Set). */
  sale_price?: string | null;
  inward_type: LabelRef | null;
  floor: LabelRef | null;
  section: LabelRef | null;
  weight_range: LabelRef | null;
  order_type: LabelRef | null;
  product_label: NameRef | null;
  dealer: NameRef | null;
  /** Set on a piece retagged from old silver (no dealer). */
  old_silver_line_id?: number | null;
  purchase_order_number: string;
  is_stone_product: boolean;
  stone_pcs: number;
  stone_wt: string;
  stone_cost: string;
  specifications: SpecItem[];
  additional_charges: ChargeItem[];
  portrait_image_path: string;
  landscape_image_path: string;
  product_video: string;
  brand: string;
  description: string;
  placeholder1: string;
  placeholder2: string;
  likes: number;
  wish: number;
  allow_ecatalogue: boolean;
  status: string;
  added_by_name: string;
  reason_for_edit: string;
  purchase_item_id?: number | null;
  purchase_id?: number | null;
  /** The Product Order it was bought for (its source; permanent), and the one it is or was reserved for. */
  order_item_id?: number | null;
  source_order?: OrderRef | null;
  linked_order?: OrderRef | null;
  purchase_line_no?: number | null;
  purchase_date?: string | null;
  created_at?: string;
  updated_at?: string;
  updated_by_name?: string;
  voided_at?: string | null;
  voided_by_name?: string;
  void_reason?: string;
}

export interface Summary {
  count: number;
  total_pcs: number;
  total_gross_wt: string;
  total_net_wt: string;
  total_pure_wt: string;
  total_amount: string;
}

export interface Paged {
  items: Product[];
  total: number;
  page: number;
  page_size: number;
  summary: Summary;
}

/** The Inventory List filter panel (ERP-DEV-012); every field given must match. */
export interface InventoryFilters {
  tag_number: string;
  receipt_no: string;          // the tag's receipt, or the purchase's earlier receipt number
  dealer_id: number | null;   // the searchable Dealer filter (owner 2026-12-22)
  tray_no: string;            // Tray Number (contains)
  category_id: number | null;
  subcategory_id: number | null;
  section_id: number | null;
  product_type_id: number | null;
  /** In stock by default; reversed / returned / voided pieces are kept for traceability. */
  status: "in_stock" | "gifted" | "reversed" | "returned" | "voided" | "in_transit" | "lost" | "all";
}

export const EMPTY_INVENTORY_FILTERS: InventoryFilters = {
  tag_number: "", receipt_no: "", dealer_id: null, tray_no: "", category_id: null, subcategory_id: null,
  section_id: null, product_type_id: null, status: "in_stock",
};

export interface InventoryQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  filters?: InventoryFilters;
}

/** One page of the Inventory List (also used, page by page, by "Download All"). */
export async function fetchInventoryPage(q: InventoryQuery): Promise<Paged> {
  const f = q.filters ?? EMPTY_INVENTORY_FILTERS;
  const params: Record<string, unknown> = {
    page: q.page,
    page_size: q.pageSize,
    status: f.status,
    ...filterParams({
      f_tag_number: f.tag_number, f_receipt_no: f.receipt_no, dealer_id: f.dealer_id, f_tray_no: f.tray_no,
      category_id: f.category_id, subcategory_id: f.subcategory_id, section_id: f.section_id,
      product_type_id: f.product_type_id,
    }),
  };
  if (q.search) params.search = q.search;
  if (q.sortBy) { params.sort_by = q.sortBy; params.sort_dir = q.sortDir ?? "desc"; }
  return (await api.get<Paged>("/inventory", { params })).data;
}

export function useInventory(q: InventoryQuery) {
  return useQuery({
    queryKey: ["inventory", q],
    queryFn: () => fetchInventoryPage(q),
    placeholderData: keepPreviousData,
  });
}

export function useProduct(id: number | undefined) {
  return useQuery({
    queryKey: ["product", id],
    queryFn: async () => (await api.get<Product>(`/inventory/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useAssetByTag(tag: string | null) {
  return useQuery({
    queryKey: ["asset", tag],
    queryFn: async () => (await api.get<Product>(`/inventory/asset/${encodeURIComponent(tag!)}`)).data,
    enabled: Boolean(tag),
    retry: false,
  });
}

export function useCreateProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<Product>("/inventory", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["inventory"] }),
  });
}

/** Void a tagged piece (soft delete, reason required). Its Tag Number is retired. */
export function useDeleteProduct() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, reason }: { id: number; reason: string }) =>
      (await api.delete(`/inventory/${id}`, { params: { reason } })).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["inventory"] });
      qc.invalidateQueries({ queryKey: ["receipt"] });
    },
  });
}

/** Edit an asset in stock (ERP-DEV-033): the changed fields plus a reason. Refreshes the
 *  list, the asset, the purchase's tagging availability and the dashboard. */
export function useUpdateProduct(id: number | undefined) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<Product>(`/inventory/${id}`, payload)).data,
    onSuccess: () => {
      for (const key of ["inventory", "product", "asset", "receipt", "product-history", "dashboard-summary"]) {
        qc.invalidateQueries({ queryKey: [key] });
      }
    },
  });
}

/** Change History of an asset (its audit entries, oldest first). */
export function useProductHistory(id: number | undefined) {
  return useQuery({
    queryKey: ["product-history", id],
    queryFn: async () => (await api.get<HistoryEntry[]>(`/inventory/${id}/history`)).data,
    enabled: Boolean(id),
  });
}

// ---------- Receipt-based tagging ----------
export interface ReceiptLine {
  purchase_item_id: number;
  line_no?: number;
  /** The purchase line's Transaction Type: decides how its pieces are tagged. */
  transaction_type: AssetTransactionType | null;
  /** Purchase value of the whole line (Piece: Qty x Piece Rate). */
  sub_total?: string;
  category: NameRef | null;
  subcategory: NameRef | null;
  section: NameRef | null;
  purity: string;
  total_qty: number;
  total_g_wt: string;
  wst: string;
  mc: string;
  stone_cost: string;
  tagged_qty: number;
  tagged_g_wt: string;
  pending_qty: number;
  pending_g_wt: string;
  /** Returned to the dealer untagged (Purchase Return): no longer pending. */
  returned_qty?: number;
  returned_g_wt?: string;
  /** Pieces of the line in another branch, or on the way there. */
  elsewhere_qty?: number;
  product_type_id: number | null;
  category_id: number | null;
  subcategory_id: number | null;
  section_id: number | null;
  mc_value: string;
  mc_units: string;
  wastage: string;
  wst_type: string;
  piece_rate: string;
  piece_rate_units?: string;
  /** The line's Rate/Grm (per gram of pure weight). */
  rate_per_gram?: string;
}

export interface OrderRef { id: number; order_no: string; reserved: boolean }

export interface ReceiptStatus {
  receipt_no: string;
  purchase_id?: number | null;
  invoice_no?: string;
  dealer: NameRef | null;
  transaction_date: string | null;
  product_type: LabelRef | null;
  product_type_id: number | null;
  total_qty: number;
  tagged_qty: number;
  pending_qty: number;
  total_g_wt: string;
  tagged_g_wt: string;
  pending_g_wt: string;
  /** Returned to the dealer untagged (Purchase Return): neither tagged nor pending. */
  returned_qty?: number;
  returned_g_wt?: string;
  lines: ReceiptLine[];
}

export interface TaggedItemOut {
  id: number; tag_number: string; transaction_type: AssetTransactionType | null;
  gross_wt: string; net_wt: string; pcs_rate: string; sale_price?: string | null;
}
export interface TagResult {
  created: TaggedItemOut[]; line?: ReceiptLine; warnings: string[];
  /** Pieces tagged for a Product Order: the order after the tagging. */
  order?: { order_id: number; order_no: string; order_item_id: number; order_status: string; reserved_qty: number; qty: number } | null;
  /** True when the server returned the stored result of an already-completed request. */
  replayed?: boolean;
}

export function useReceiptStatus(receiptNo: string | null) {
  return useQuery({
    queryKey: ["receipt", receiptNo],
    queryFn: async () =>
      (await api.get<ReceiptStatus>(`/inventory/receipt/${encodeURIComponent(receiptNo!)}`)).data,
    enabled: Boolean(receiptNo),
    retry: false,
  });
}

/** A new idempotency key (UUID v4). Uses getRandomValues, which unlike
 *  crypto.randomUUID also works when the app is served over plain http on the LAN. */
export function newIdempotencyKey(): string {
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

/** Recovery: the caller's own completed tagging under ``key`` (needs inventory:read).
 *  A 404 "not_found" answer (nothing recorded for the caller) is thrown as an error. */
export async function fetchTagRequestStatus(key: string) {
  const res = await api.get<{ status: "recorded"; receipt_no: string; purchase_item_id: number; result: TagResult }>(
    `/inventory/tag-requests/${encodeURIComponent(key)}`,
  );
  return {
    recorded: true as const, receiptNo: res.data.receipt_no, purchaseItemId: res.data.purchase_item_id,
    result: res.data.result as unknown as Record<string, unknown>,
  };
}

/** Tag pieces. ``key`` identifies the tagging OPERATION: send the same key only when
 *  retrying that same operation; the server then returns the original result. */
export function useTagItems() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ payload, key }: { payload: Record<string, unknown>; key: string }) => {
      const res = await api.post<TagResult>("/inventory/tag", payload, { headers: { "Idempotency-Key": key } });
      return { ...res.data, replayed: res.headers["idempotent-replayed"] === "true" };
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["receipt"] });
      qc.invalidateQueries({ queryKey: ["inventory"] });
    },
  });
}

/** Inventory List > Tag Number type-ahead (Phase 3, item 8): "tag, item, G.Wt". ``status``: the list's status filter. */
export async function suggestTagNumbers(q: string, status: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<Paged>("/inventory", {
    params: { f_tag_number: q, page_size: TYPE_AHEAD_LIMIT, ...(status ? { status } : {}) }, signal,
  });
  return uniqueSuggestions(data.items.map((p) => ({
    value: p.tag_number, label: suggestionLabel(p.tag_number, p.name, `G.Wt ${Number(p.gross_wt).toFixed(3)} g`),
  })));
}

/** A purchase the Add Product type-ahead offers: posted, with pieces still to tag. */
export interface ReceiptSuggestion {
  receipt_no: string;
  original_receipt_no: string | null;
  dealer_name: string;
  transaction_date: string | null;
  pending_qty: number;
}

/** Add Product > Purchase ID type-ahead (Phase 3, item 8): current or earlier Purchase ID. */
export async function suggestTaggablePurchases(q: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<ReceiptSuggestion[]>("/inventory/receipt-suggestions", { params: { q }, signal });
  return uniqueSuggestions(data.map((r) => ({
    value: r.receipt_no,
    label: suggestionLabel(
      r.receipt_no,
      r.original_receipt_no ? `earlier ${r.original_receipt_no}` : null,
      r.dealer_name,
      r.transaction_date ? r.transaction_date.split("-").reverse().join("-") : null,
      `${r.pending_qty} piece${r.pending_qty === 1 ? "" : "s"} to tag`,
    ),
  })));
}
