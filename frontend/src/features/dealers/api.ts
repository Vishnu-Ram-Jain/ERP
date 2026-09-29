import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface LookupRef {
  id: number;
  label: string;
}

export interface Dealer {
  id: number;
  unique_id: string;
  name: string;
  short_code: string;
  type: LookupRef | null;
  metal_type: LookupRef | null;
  country_code: string;
  contact_number: string;
  email: string;
  landline: string;
  enroll_date: string | null;
  credit_value: string;
  debit_value: string;
  credit_metal: string;
  debit_metal: string;
  min_credit_value: string;
  max_credit_value: string;
  min_debit_value: string;
  max_debit_value: string;
  dealer_tax: string;
  smith_tax: string;
  address1: string;
  address2: string;
  landmark: string;
  pincode: string;
  country: string;
  state: string;
  district: string;
  taluk: string;
  latitude: string;
  longitude: string;
  digi_pincode: string;
  description: string;
  proof_type: LookupRef | null;
  id_proof_number: string;
  gstin_number: string;
  bill_adjust_type: LookupRef | null;
  is_active: boolean;
}

export interface DealerPageTotals {
  count: number;
  credit_value: string;
  debit_value: string;
  credit_metal: string;
  debit_metal: string;
}

export interface PagedDealers {
  items: Dealer[];
  total: number;
  page: number;
  page_size: number;
  page_totals: DealerPageTotals;
}

export interface DealerFilters {
  name?: string;
  contact_number?: string;
  short_code?: string;
  address?: string;
  state?: string;
  district?: string;
  taluk?: string;
  type_id?: number;
  metal_type_id?: number;
  date_from?: string;
  date_to?: string;
}

export interface DealerQuery extends DealerFilters {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
}

export function useDealers(q: DealerQuery) {
  return useQuery({
    queryKey: ["dealers", q],
    queryFn: async () => {
      const params: Record<string, unknown> = {
        page: q.page,
        page_size: q.pageSize,
      };
      if (q.search) params.search = q.search;
      if (q.sortBy) {
        params.sort_by = q.sortBy;
        params.sort_dir = q.sortDir ?? "desc";
      }
      for (const k of [
        "name", "contact_number", "short_code", "address", "state",
        "district", "taluk", "type_id", "metal_type_id", "date_from", "date_to",
      ] as const) {
        if (q[k] !== undefined && q[k] !== "" && q[k] !== null) params[k] = q[k];
      }
      return (await api.get<PagedDealers>("/dealers", { params })).data;
    },
  });
}

export function useDealer(id: number | undefined) {
  return useQuery({
    queryKey: ["dealer", id],
    queryFn: async () => (await api.get<Dealer>(`/dealers/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useCreateDealer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<Dealer>("/dealers", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dealers"] }),
  });
}

export function useUpdateDealer(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<Dealer>(`/dealers/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["dealers"] });
      qc.invalidateQueries({ queryKey: ["dealer", id] });
    },
  });
}

export function useDeleteDealer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => (await api.delete(`/dealers/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["dealers"] }),
  });
}
