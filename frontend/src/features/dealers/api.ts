import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import { TYPE_AHEAD_LIMIT, suggestionLabel, uniqueSuggestions, type Suggestion } from "@/core/typeAhead";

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
  /** Current Balance (ERP-DEV-011): opening (the Credit/Debit fields above, shown as
   *  "Opening Balance") + every dealer ledger entry. Signed: + Credit (shop owes dealer),
   *  - Debit (dealer owes shop). */
  balance_value: string;
  balance_metal: string;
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
  /** Totals over every dealer matching the filters (not only the page). */
  totals: DealerPageTotals & { balance_value: string; balance_metal: string };
}

/** The Dealer List filter panel (ERP-DEV-012); every field given must match. */
export interface DealerFilters {
  name: string;
  contact_number: string;
  short_code: string;
  /** The dealer master has no City field: City matches District or Taluk. */
  city: string;
  address: string;
  state: string;
  district: string;
  taluk: string;
  type_id: number | null;
  metal_type_id: number | null;
  date_from: string;          // enrollment date, ISO, inclusive
  date_to: string;
  status: "" | "active" | "inactive";
}

export const EMPTY_DEALER_FILTERS: DealerFilters = {
  name: "", contact_number: "", short_code: "", city: "", address: "", state: "", district: "",
  taluk: "", type_id: null, metal_type_id: null, date_from: "", date_to: "", status: "",
};

export interface DealerQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  filters?: DealerFilters;
}

/** One page of the Dealer List (also used, page by page, by "Download All"). */
export async function fetchDealersPage(q: DealerQuery): Promise<PagedDealers> {
  const { status, ...rest } = q.filters ?? EMPTY_DEALER_FILTERS;
  const params: Record<string, unknown> = { page: q.page, page_size: q.pageSize, ...filterParams(rest) };
  if (status) params.active = status === "active";
  if (q.search) params.search = q.search;
  if (q.sortBy) {
    params.sort_by = q.sortBy;
    params.sort_dir = q.sortDir ?? "desc";
  }
  return (await api.get<PagedDealers>("/dealers", { params })).data;
}

export function useDealers(q: DealerQuery) {
  return useQuery({
    queryKey: ["dealers", q],
    queryFn: () => fetchDealersPage(q),
    placeholderData: keepPreviousData,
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

/** Dealer List and Purchase List > Contact Number type-ahead (Phase 3, item 8): "contact, dealer". */
export async function suggestDealerContacts(q: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<PagedDealers>("/dealers", { params: { contact_number: q, page_size: TYPE_AHEAD_LIMIT }, signal });
  return uniqueSuggestions(data.items.map((d) => ({ value: d.contact_number, label: suggestionLabel(d.contact_number, d.name) })));
}
