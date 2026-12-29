import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useAuth } from "@/core/auth";
import type { Branch } from "@/core/branch";
import type { QueryState } from "@/components/DataTable";
import { newIdempotencyKey } from "@/features/inventory/api";
import type { ArrivedBody, DraftLine, Kind, LineBody, Tab, TransferStatus } from "./transferRules";

/** Goods of the present branch that can be put on a transfer. */
export interface Goods extends Omit<DraftLine, "key" | "send_pieces" | "send_weight" | "value"> {
  pieces: number;
  weight: string;
}

export interface TransferLine {
  id: number; line_no: number; kind: Kind; status: string; tag_number: string;
  purchase_item_id: number | null; old_silver_item_id: number | null; order_id: number | null;
  item_name: string; purchase_ref: string; dealer_name: string;
  sent_pcs: number; sent_wt: string; gross_wt: string; net_wt: string; pure_wt: string; purity_pct: string | null; hsn_code: string;
  challan_value: string; cost_as_sent: string | null;
  received_pcs: number; received_wt: string; returned_pcs: number; returned_wt: string; written_off_pcs: number; written_off_wt: string;
  difference_wt: string; left_pcs: number; left_wt: string; difference_allowed: string; can_accept_difference: boolean;
}

export interface TransferEvent {
  id: number; event_no: number; kind: string; event_date: string; created_at: string; branch: string; by: string; line_no: number | null;
  item: string; pieces: number; weight: string; measured_wt: string | null; cost_value: string | null; reason: string;
  expense_id: number | null; reversed: boolean;
}

export interface TransferRow {
  id: number; transfer_no: string | null; status: TransferStatus; from_branch_id: number; from_branch: string; to_branch_id: number;
  to_branch: string; transfer_date: string | null; created_at: string; request_note: string; pieces: number; gross_wt: string;
  left_pcs: number; left_wt: string; days: number | null; late: boolean;
}

export interface Transfer extends TransferRow {
  version: number; carried_by: string; vehicle_no: string; remark: string; cancel_reason: string; called_back: boolean;
  lines: TransferLine[]; events: TransferEvent[];
}

export interface ChallanSide { branch: string; address: string; phone: string; gstin: string; shop: string }
export interface Challan {
  /** Missing on a challan before 2026-12-29, whose value was net weight × rate; later ones say it in their notes. */
  value_rule?: number;
  title: string; number: string; date: string; from: ChallanSide; to: ChallanSide; registered_name: string; rate: string | null;
  lines: { no: number; kind: Kind; tag: string; item: string; ref: string; hsn: string; pieces: number; gross: string; net: string;
    purity: string | null; value: string; owner?: string }[];
  carried_by: string; vehicle_no: string; remark: string;
  totals: { pieces: number; gross: string; net: string; value: string }; notes: string[];
}

/** The small numbers, and every branch of the shop (also those the person does not work in). */
export interface Waiting {
  to_send: number; to_receive: number; on_the_way: number; differences: number; late: number; cash_to_receive: number;
  branches: { id: number; name: string; status: Branch["status"] }[];
}

export interface CheckResult {
  checked_at: string; lines: number; transfers: number;
  goods: { place: string; pieces: number; gross_wt: string }[];
  money: { mode: string; branches: string; shop: string }[];
  problems: { check: string; problem: string; purchase_ref: string; transfer_no: string }[];
}

const KEY = "stock-transfers";
const URL = "/stock-transfers";

export function useWaiting() {
  const { can } = useAuth();
  return useQuery({
    queryKey: [KEY, "waiting"], enabled: can("stock_transfer:read", "cash_transfer:read"), refetchInterval: 60_000,
    queryFn: async () => (await api.get<Waiting>(`${URL}/waiting`)).data,
  });
}

export async function fetchTransfers(tab: Tab, q: QueryState & { search: string }) {
  return (await api.get<{ items: TransferRow[]; total: number }>(URL, { params: {
    tab, search: q.search || undefined, page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir } })).data;
}

export function useTransfers(tab: Tab, q: QueryState & { search: string }) {
  return useQuery({ queryKey: [KEY, "list", tab, q], queryFn: () => fetchTransfers(tab, q), placeholderData: (old) => old });
}

export function useTransfer(id: number | undefined) {
  return useQuery({ queryKey: [KEY, "one", id], enabled: Boolean(id), queryFn: async () => (await api.get<Transfer>(`${URL}/${id}`)).data });
}

export function useChallan(id: number) {
  return useQuery({ queryKey: [KEY, "challan", id],
    queryFn: async () => (await api.get<{ challan: Challan; status: TransferStatus }>(`${URL}/${id}/challan`)).data });
}

export function useTransferCheck(on: boolean) {
  return useQuery({ queryKey: [KEY, "check"], enabled: on, gcTime: 0, staleTime: 0, queryFn: async () => (await api.get<CheckResult>(`${URL}/check`)).data });
}

/** A purchase with untagged goods in this branch. */
export interface PurchaseHere {
  receipt_no: string; original_receipt_no: string | null; dealer_name: string; transaction_date: string | null; pieces: number; weight: string;
}
export async function findPurchases(q: string, signal: AbortSignal) {
  return (await api.get<PurchaseHere[]>(`${URL}/purchases`, { params: { q }, signal })).data;
}

export async function findGoods(kind: Kind, q = "") {
  return (await api.get<Goods[]>(`${URL}/goods`, { params: { kind, q } })).data;
}

export interface DraftBody { to_branch_id: number; lines: LineBody[]; remark: string; carried_by: string; vehicle_no: string }
type Step = "cancel" | "dispatch" | "receive" | "call-back" | "return" | "difference" | "write-off" | "found" | "settle-repair";
export interface RepairBody {
  version: number; line_id: number; reason: string; compensation: { amount: string; mode: string; reference: string } | null;
}
type StepBody = { version: number; reason?: string; line_ids?: number[]; lines?: ArrivedBody[] } | RepairBody;
export type Save =
  | { what: "request"; body: { from_branch_id: number; note: string } }
  | { what: "draft"; body: DraftBody }
  | { what: "change"; id: number; body: DraftBody & { version: number } }
  | { what: "step"; id: number; step: Step; body: StepBody };

/** One save. The same save sent again (a double click, a lost answer) has the same key and is done once. */
export function useSaveTransfer() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ key = newIdempotencyKey(), ...s }: Save & { key?: string }) => {
      const headers = { "Idempotency-Key": key };
      if (s.what === "change") return (await api.put<Transfer>(`${URL}/${s.id}`, s.body)).data;
      const path = s.what === "request" ? "/requests" : s.what === "draft" ? "" : `/${s.id}/${s.step}`;
      return (await api.post<Transfer>(`${URL}${path}`, s.body, { headers })).data;
    },
    // Stock, purchases, silver, old silver, orders and expenses can all have changed.
    onSuccess: () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "branches" }),
  });
}
