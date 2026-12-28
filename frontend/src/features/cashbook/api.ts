import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { useAuth } from "@/core/auth";
import { ALL, requestBranch } from "@/core/branch";
import type { QueryState } from "@/components/DataTable";
import type { CashStatus, CountState, EntryKind } from "./cashRules";

export interface CashNow {
  branch_id: number; branch: string; opening_day: string | null; opening_amount: string | null; cash: string | null; below_zero: boolean;
  open_difference: string | null;
}
export interface CashDay {
  day: string; opening: string; received: string; paid: string; transfers: string; bank: string; owner: string; difference: string; closing: string;
  count_id: number | null;
}
export interface CashCount {
  id: number; day: string; count_no: number; expected: string; counted: string; difference: string; reason: string; by: string; created_at: string;
  state: CountState; expected_now: string | null; difference_now: string | null; count_again: boolean;
}
export interface CashEntry {
  id: number; day: string; kind: string; amount: string; reference: string; reason: string; is_reversed: boolean; reverses_id: number | null;
  by: string; created_at: string; can_reverse: boolean;
}
export interface CashBook extends CashNow {
  start: string | null; end: string | null; days: CashDay[]; totals: CashDay | null;
  other_modes: { mode: string; money_in: string; money_out: string; net: string; count: number }[];
  counts: CashCount[]; entries: CashEntry[]; never_found: string; several_branches: boolean;
}
export interface CashMove {
  key: string; source: string; source_label: string; txn_type: string; doc_no: string; doc_id: number | null; party: string; mode: string;
  reference: string; money_in: string; money_out: string; user: string; hidden: boolean;
}
export interface CashTransferRow {
  id: number; transfer_no: string; from_branch_id: number; from_branch: string; to_branch_id: number; to_branch: string; day: string; amount: string;
  method: string; reference: string; remark: string; status: CashStatus; received: string; returned: string; difference: string; left: string;
  days: number | null; late: boolean; by: string;
}
export interface CashTransfer extends CashTransferRow {
  version: number;
  events: { id: number; kind: string; day: string; branch: string; amount: string; reason: string; reversed: boolean; by: string; created_at: string }[];
}

const SENT = "cash-transfers";
const BOOK = ["report", "cash-book"];                     // "report": the Refresh button of the period bar

export function useCashBook(range: { date_from: string; date_to: string }, ok: boolean) {
  return useQuery({ queryKey: [...BOOK, "book", range], enabled: ok, staleTime: 0, placeholderData: (old: CashBook | undefined) => old,
    queryFn: async () => (await api.get<CashBook>("/cash-book", { params: range })).data });
}

/** The drawers of the branches shown that are below zero. */
export function useCashBelowZero() {
  const { can } = useAuth();
  return useQuery({ queryKey: [...BOOK, "below-zero"], enabled: can("cash_book:read"), staleTime: 0,
    queryFn: async () => (await api.get<{ branch: string; cash: string }[]>("/cash-book/below-zero")).data });
}

/** The drawer now. All branches together have no drawer of their own. */
export function useCashNow() {
  const { can } = useAuth();
  return useQuery({ queryKey: [...BOOK, "now"], enabled: can("cash_book:read") && requestBranch() !== ALL, staleTime: 0,
    queryFn: async () => (await api.get<CashNow>("/cash-book/now")).data });
}

export function useCashDay(day: string) {
  return useQuery({ queryKey: [...BOOK, "day", day], staleTime: 0, queryFn: async () => (await api.get<CashMove[]>("/cash-book/day", { params: { day } })).data });
}

export async function fetchCashTransfers(tab: "open" | "all", q: QueryState & { search: string }) {
  return (await api.get<{ items: CashTransferRow[]; total: number }>("/cash-transfers", { params: {
    tab, search: q.search || undefined, page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir } })).data;
}

export function useCashTransfers(tab: "open" | "all", q: QueryState & { search: string }) {
  return useQuery({ queryKey: [SENT, "list", tab, q], staleTime: 0, queryFn: () => fetchCashTransfers(tab, q), placeholderData: (old) => old });
}

export function useCashTransfer(id: number) {
  return useQuery({ queryKey: [SENT, "one", id], staleTime: 0, queryFn: async () => (await api.get<CashTransfer>(`/cash-transfers/${id}`)).data });
}

export type CashStep = "receive" | "call-back" | "return" | "difference" | "found";
export type CashSave =
  | { path: "/cash-book/opening"; body: { day: string; amount: string; reason: string } }
  | { path: "/cash-book/entries"; body: { kind: EntryKind; day: string; amount: string; reference: string; reason: string } }
  | { path: `/cash-book/entries/${number}/reverse`; body: { reason: string } }
  | { path: "/cash-book/counts"; body: { counted: string; reason: string } }
  | { path: `/cash-book/counts/${number}/accept`; body: { difference: string; reason: string } }
  | { path: "/cash-transfers"; body: { to_branch_id: number; amount: string; method: string; day: string; reference: string; remark: string } }
  | { path: `/cash-transfers/${number}/${CashStep}`; body: { version: number; amount?: string; reason?: string } };

/** One save. ``key`` belongs to the opened form: the same form sent twice (a double click, a lost answer) is saved once. */
export function useCashSave() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ key, path, body }: CashSave & { key: string }) =>
      (await api.post<{ id?: number; transfer_no?: string }>(path, body, { headers: { "Idempotency-Key": key } })).data,
    onSuccess: () => qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "branches" }),
  });
}
