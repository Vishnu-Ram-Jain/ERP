import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface Ref {
  id: number;
  label?: string;
  name?: string;
}

export interface ProductType {
  id: number;
  name: string;
  description: string;
  order_no: number;
  is_active: boolean;
  is_editable: boolean;
}

export function useProductTypes() {
  return useQuery({
    queryKey: ["product-types"],
    queryFn: async () => (await api.get<ProductType[]>("/product-types")).data,
  });
}

export function useProductTypeOptions() {
  return useQuery({
    queryKey: ["product-type-options"],
    queryFn: async () =>
      (await api.get<{ id: number; label: string }[]>("/product-types/options")).data,
    staleTime: 5 * 60_000,
  });
}

export function useCreateProductType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<ProductType>("/product-types", payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["product-types"] });
      qc.invalidateQueries({ queryKey: ["product-type-options"] });
    },
  });
}

export function useUpdateProductType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: Record<string, unknown> }) =>
      (await api.put<ProductType>(`/product-types/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["product-types"] });
      qc.invalidateQueries({ queryKey: ["product-type-options"] });
    },
  });
}

export function useDeleteProductType() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`/product-types/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["product-types"] }),
  });
}

/** The specifications a piece of this type, category and subcategory can be given; the server decides which fit. */
export function useSpecificationChoices(piece: { product_type_id?: number; category_id?: number; subcategory_id?: number }) {
  return useQuery({
    queryKey: ["product-specifications", "options", piece],
    queryFn: async () => (await api.get<{ id: number; name: string; value: string }[]>("/product-specifications/options", { params: piece })).data,
    enabled: Boolean(piece.subcategory_id),
  });
}

/** Generic delete for a meta table (invalidates its list query). */
export function useDeleteMeta(path: string, key: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`${path}/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [key] }),
  });
}

export function useUpdateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: Record<string, unknown> }) =>
      (await api.put(`/product-categories/${id}`, payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["product-categories"] }),
  });
}

/** Generic create/update for a meta table (invalidates its list query). */
export function useCreateMeta(path: string, key: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post(path, payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [key] }),
  });
}

export function useUpdateMeta(path: string, key: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: Record<string, unknown> }) =>
      (await api.put(`${path}/${id}`, payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [key] }),
  });
}

// ---- Purity (from the rates module, surfaced under Meta Data) ----
export interface Purity {
  id: number;
  value: string;
  label: string;
  is_active: boolean;
  product_type: { id: number; label: string } | null;
}

export function usePurities() {
  return useQuery({
    queryKey: ["purities"],
    queryFn: async () => (await api.get<Purity[]>("/metal-rates/purities")).data,
  });
}

export function useCreatePurity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post("/metal-rates/purities", payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purities"] });
      qc.invalidateQueries({ queryKey: ["rate-groups"] });
    },
  });
}

export function useUpdatePurity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, payload }: { id: number; payload: Record<string, unknown> }) =>
      (await api.put(`/metal-rates/purities/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purities"] });
      qc.invalidateQueries({ queryKey: ["rate-groups"] });
    },
  });
}

export function useDeletePurity() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`/metal-rates/purities/${id}`)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["purities"] });
      qc.invalidateQueries({ queryKey: ["rate-groups"] });
    },
  });
}

// ---- dropdown option hooks ----
export function useCategoryOptions() {
  return useQuery({
    queryKey: ["category-options"],
    queryFn: async () =>
      (await api.get<{ id: number; name: string; product_type?: { id: number; label?: string } | null; hsn_id?: number | null; hsn_code?: string }[]>("/product-categories")).data,
    staleTime: 60_000,
  });
}

export function useSubcategoryOptions() {
  return useQuery({
    queryKey: ["subcategory-options"],
    queryFn: async () =>
      (await api.get<{ id: number; name: string; category: { id: number; name: string } | null }[]>(
        "/product-subcategories",
      )).data,
    staleTime: 60_000,
  });
}

// ---- generic list hook for the simpler meta tables ----
export function useMetaList<T = Record<string, unknown>>(path: string, key: string) {
  return useQuery({
    queryKey: [key],
    queryFn: async () => (await api.get<T[]>(path)).data,
  });
}

export function useCreateCategory() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post("/product-categories", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["product-categories"] }),
  });
}

// ---- Product Sections (Meta Data; also the Section dropdown source) ----
export interface Section {
  id: number;
  name: string;
  floor_id: number | null;
  floor: { id: number; label: string } | null;
  is_active: boolean;
}

export function useSections() {
  return useQuery({
    queryKey: ["product-sections"],
    queryFn: async () => (await api.get<Section[]>("/product-sections")).data,
    staleTime: 60_000,
  });
}

// ---- HSN Codes (Meta Data) ----
export interface HsnCode {
  id: number;
  hsn_code: string;
  /** The description, unit and today's rate of Settings → GST. */
  hsn_name: string;
  unit_code: string;
  gst_rate: string | null;
  categories: string[];
  is_active: boolean;
  note: string;
}

// ---- Tax master ----
export interface Tax {
  id: number;
  label: string;
  tax_type: string;
  rate: string;
  purpose: string;
  is_active: boolean;
  /** Dates the row applies (null = no limit), and why it was changed. */
  valid_from: string | null;
  valid_to: string | null;
  note: string;
}

export function useTaxes() {
  return useQuery({
    queryKey: ["taxes"],
    queryFn: async () => (await api.get<Tax[]>("/taxes")).data,
    staleTime: 5 * 60_000,
  });
}

export function useHsnCodes() {
  return useQuery({
    queryKey: ["hsn-codes"],
    queryFn: async () => (await api.get<HsnCode[]>("/hsn-codes")).data,
    staleTime: 60_000,
  });
}
