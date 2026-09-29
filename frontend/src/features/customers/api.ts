import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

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

export interface CustomerQuery {
  search?: string;
  sortBy?: string;
  sortDir?: "asc" | "desc";
  page: number;
  pageSize: number;
  chitOnly?: boolean;
}

export function useCustomers(q: CustomerQuery) {
  return useQuery({
    queryKey: ["customers", q],
    queryFn: async () => {
      const params: Record<string, unknown> = {
        page: q.page,
        page_size: q.pageSize,
      };
      if (q.search) params.search = q.search;
      if (q.chitOnly) params.chit_only = true;
      if (q.sortBy) {
        params.sort_by = q.sortBy;
        params.sort_dir = q.sortDir ?? "desc";
      }
      return (await api.get<Paged<Customer>>("/customers", { params })).data;
    },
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
