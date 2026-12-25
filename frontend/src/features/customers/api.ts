import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { MobileCheck } from "./mobile";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import { TYPE_AHEAD_LIMIT, suggestionLabel, uniqueSuggestions, type Suggestion } from "@/core/typeAhead";

export interface LookupRef {
  id: number;
  label: string;
}

export interface Customer {
  id: number;
  code: string;
  name: string;
  mobile: string;
  email: string;
  customer_type: LookupRef | null;
  is_chit_customer: boolean;
  address: string;
  pincode: string;
  gstin: string;
  /** Sent on the detail only (GST Phase 1A). */
  state_code?: string | null;
  gst_reg_type?: string | null;
  city: string;
  state: string;
  district: string;
  home_country: string;
  id_proof: string;
  dob: string | null;
  anniversary_date: string | null;
  religion: LookupRef | null;
  crm_status: LookupRef | null;
  is_active: boolean;
  enquiry_source: LookupRef | null;
  enroll_date: string | null;
  referred_by: LookupRef | null;
  referrer_name: string;
  referrer_mobile: string;
  referral_count: number;
  referral_points: string;
  referral_value: string;
  created_by_name: string;
  // aggregates (0/None until Sales module)
  no_of_sales: number;
  sales_value: string;
  last_purchase_date: string | null;
  last_visit_date: string | null;
  txn_value: string;
  credit_value: string;
  debit_value: string;
}

export interface Paged<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
}

/** The Customer List filter panel (ERP-DEV-012); every field given must match. */
export interface CustomerFilters {
  name: string;
  code: string;
  mobile: string;
  customer_type: string;
  city: string;
  status: "" | "active" | "inactive";
  chit_only: boolean;
}

export const EMPTY_CUSTOMER_FILTERS: CustomerFilters = {
  name: "", code: "", mobile: "", customer_type: "", city: "", status: "", chit_only: false,
};

export interface CustomerQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  filters?: CustomerFilters;
}

/** One page of the Customer List (also used, page by page, by "Download All"). */
export async function fetchCustomersPage(q: CustomerQuery): Promise<Paged<Customer>> {
  const f = q.filters ?? EMPTY_CUSTOMER_FILTERS;
  const params: Record<string, unknown> = {
    page: q.page,
    page_size: q.pageSize,
    ...filterParams({ f_name: f.name, f_code: f.code, f_mobile: f.mobile, f_customer_type: f.customer_type, f_city: f.city }),
  };
  if (f.status) params.active = f.status === "active";
  if (f.chit_only) params.chit_only = true;
  if (q.search) params.search = q.search;
  if (q.sortBy) {
    params.sort_by = q.sortBy;
    params.sort_dir = q.sortDir ?? "desc";
  }
  return (await api.get<Paged<Customer>>("/customers", { params })).data;
}

export function useCustomers(q: CustomerQuery) {
  return useQuery({
    queryKey: ["customers", q],
    queryFn: () => fetchCustomersPage(q),
    placeholderData: keepPreviousData,
  });
}

export function useCustomer(id: number | undefined) {
  return useQuery({
    queryKey: ["customer", id],
    queryFn: async () => (await api.get<Customer>(`/customers/${id}`)).data,
    enabled: Boolean(id),
  });
}

export function useCreateCustomer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.post<Customer>("/customers", payload)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["customers"] }),
  });
}

export function useUpdateCustomer(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: Record<string, unknown>) =>
      (await api.put<Customer>(`/customers/${id}`, payload)).data,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["customers"] });
      qc.invalidateQueries({ queryKey: ["customer", id] });
    },
  });
}

export function useDeleteCustomer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) =>
      (await api.delete(`/customers/${id}`)).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["customers"] }),
  });
}


/** Whether a mobile number is free (Phase 3, item 7). ``excludeId``: the customer being edited. */
export function useMobileCheck(mobile: string | null, excludeId?: number) {
  return useQuery({
    queryKey: ["customer-mobile-check", mobile, excludeId ?? null],
    queryFn: async ({ signal }) =>
      (await api.get<MobileCheck>("/customers/mobile-check", {
        params: { mobile, ...(excludeId ? { exclude_id: excludeId } : {}) }, signal,
      })).data,
    enabled: mobile !== null,
    staleTime: 0,
  });
}

/** Customer List > Mobile type-ahead (Phase 3, item 8): "mobile, name". */
export async function suggestCustomerMobiles(q: string, signal: AbortSignal): Promise<Suggestion[]> {
  const { data } = await api.get<Paged<Customer>>("/customers", { params: { f_mobile: q, page_size: TYPE_AHEAD_LIMIT }, signal });
  return uniqueSuggestions(data.items.map((c) => ({ value: c.mobile, label: suggestionLabel(c.mobile, c.name) })));
}
