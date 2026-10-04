import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface LabelRef { id: number; label: string }
export interface NameRef { id: number; name: string }
export interface SpecItem { name: string; value: string }
export interface ChargeItem { charge_type: string; units: string; pieces: number; value: string }

export interface Product {
  id: number;
  tag_number: string;
  rfid_tag_number: string;
  huid: string;
  receipt_number: string;
  inward_date: string | null;
  age_days: number;
  name: string;
  pcs: number;
  pcs_rate: string;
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
  wastage: string;
  wastage_type: string;
  hm_charge: string;
  hm_tax_pct: string;
  hm_with_tax: string;
  total_amount: string;
  inward_type: LabelRef | null;
  floor: LabelRef | null;
  section: LabelRef | null;
  weight_range: LabelRef | null;
  order_type: LabelRef | null;
  product_label: NameRef | null;
  dealer: NameRef | null;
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

export interface InventoryQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
}

export function useInventory(q: InventoryQuery) {
  return useQuery({
    queryKey: ["inventory", q],
    queryFn: async () => {
      const params: Record<string, unknown> = { page: q.page, page_size: q.pageSize };
      if (q.search) params.search = q.search;
      if (q.sortBy) { params.sort_by = q.sortBy; params.sort_dir = q.sortDir ?? "desc"; }
      return (await api.get<Paged>("/inventory", { params })).data;
    },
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

// ---------- Receipt-based tagging ----------
export interface ReceiptLine {
  purchase_item_id: number;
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
}

export interface ReceiptStatus {
  receipt_no: string;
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
  lines: ReceiptLine[];
}

export interface TaggedItemOut { id: number; tag_number: string; gross_wt: string; net_wt: string }
export interface TagResult { created: TaggedItemOut[]; line: ReceiptLine; warnings: string[] }

export function useReceiptStatus(receiptNo: string | null) {
  return useQuery({
    queryKey: ["receipt", receiptNo],
    queryFn: async () =>
      (await api.get<ReceiptStatus>(`/inventory/receipt/${encodeURIComponent(receiptNo!)}`)).data,
    enabled: Boolean(receiptNo),
    retry: false,
  });
}

export function useTagItems() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<TagResult>("/inventory/tag", payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["receipt"] });
      qc.invalidateQueries({ queryKey: ["inventory"] });
    },
  });
}
