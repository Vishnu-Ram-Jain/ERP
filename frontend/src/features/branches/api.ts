import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { forgetShopHeader } from "@/core/printWindow";
import type { Branch } from "@/core/branch";

export interface BranchDetail extends Omit<Branch, "is_active" | "is_default"> {
  number_code: string;
  address_line1: string;
  address_line2: string;
  city: string;
  state: string;
  state_code: string;
  pincode: string;
  phone: string;
  email: string;
  transit_alert_days: number;
  /** What its invoices are printed on: as the shop's setting, or its own. */
  invoice_paper: "shop" | "letterhead" | "plain";
  opened_on: string | null;
  closed_on: string | null;
  employees: { id: number; name: string; is_default: boolean }[];
}

export interface BranchList {
  items: BranchDetail[];
  logins_without_branch: { username: string; full_name: string; reason: string }[];
  tags_left: number;
  tags_warning: boolean;
}

export function useBranchList() {
  return useQuery({ queryKey: ["branches", "manage"], queryFn: async () => (await api.get<BranchList>("/branches/manage")).data });
}

/** Every branch by name, for the employee form. */
export function useBranchNames() {
  return useQuery({
    queryKey: ["branches", "names"],
    queryFn: async () => (await api.get<{ id: number; name: string; status: Branch["status"] }[]>("/branches/names")).data,
  });
}

/** One change of a branch; every list of branches is read again. */
export function useBranchChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, action, body }: { id?: number; action: "save" | "status" | "remove"; body?: unknown }) => {
      if (action === "remove") return api.delete(`/branches/${id}`);
      if (action === "status") return api.post(`/branches/${id}/status`, body);
      return id ? api.put(`/branches/${id}`, body) : api.post("/branches", body);
    },
    onSuccess: () => {
      forgetShopHeader();
      return qc.invalidateQueries({ queryKey: ["branches"] });
    },
  });
}
