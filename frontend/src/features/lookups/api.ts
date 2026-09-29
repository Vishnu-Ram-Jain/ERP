import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface LookupItem {
  id: number;
  category: string;
  label: string;
  value: string;
  is_active: boolean;
}

export const LOOKUP = {
  department: "department",
  designation: "designation",
  workShift: "work_shift",
  bloodGroup: "blood_group",
  bank: "bank",
  customerType: "customer_type",
  crmStatus: "crm_status",
  enquirySource: "enquiry_source",
  religion: "religion",
  referredBy: "referred_by",
  dealerType: "dealer_type",
  metalType: "metal_type",
  proofType: "proof_type",
  billAdjustType: "bill_adjust_type",
  floor: "floor",
  section: "section",
  weightRange: "weight_range",
  inwardType: "inward_type",
  orderType: "order_type",
} as const;

export function useLookup(category: string) {
  return useQuery({
    queryKey: ["lookup", category],
    queryFn: async () => (await api.get<LookupItem[]>(`/lookups/${category}`)).data,
    staleTime: 5 * 60_000,
    enabled: Boolean(category),
  });
}

export function useAddLookup(category: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (label: string) =>
      (await api.post<LookupItem>(`/lookups/${category}`, { label })).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lookup", category] }),
  });
}
