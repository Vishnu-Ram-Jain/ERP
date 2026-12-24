import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FRESH_PRINT } from "@/core/queryClient";
import { api } from "@/core/api";
import { filterParams } from "@/core/listFilters";
import { useInvalidateOrders } from "@/features/orders/api";
import type { ListQuery } from "@/core/listState";
import type { AdjustmentType, EntryKind, SchemeKind } from "./schemeRules";

/** Savings Scheme. Shapes mirror backend/app/modules/schemes/schemas.py. Money and grams are decimal strings. */
export interface Adjustment {
  purity_id: number; purity_label?: string; purity_value?: string;
  wastage_charge: string; wastage_charge_type: "%" | "flat"; mc_charge: string; mc_charge_type: "%" | "flat";
}

export interface SchemeType {
  id: number; name: string; group_code: string; kind: SchemeKind; months: number; min_due: string; max_due: string;
  bonus_type: "none" | "flat" | "percent" | "instalments"; bonus_value: string; late_rule: "flexible" | "within_days";
  late_days: number | null; adjustment_type: AdjustmentType; waive_purchase_wastage: boolean; refund_allowed: boolean;
  status: "draft" | "active" | "stopped"; remark: string; adjustments: Adjustment[]; chits: number; active_chits: number;
  capacity_left: number; terms_locked: boolean; created_at: string;
}
export type SchemeTypeBody = Omit<SchemeType, "id" | "chits" | "active_chits" | "capacity_left" | "terms_locked" | "created_at">;

export interface ChitRow {
  id: number; chit_no: string; group_code: string; scheme_type_id: number; scheme_name: string; kind: SchemeKind;
  adjustment_type: AdjustmentType; customer_id: number; customer_name: string; customer_mobile: string; employee_name: string;
  enrol_date: string; maturity_date: string; months: number; instalment: string; dues_paid: number; dues_overdue: number;
  overdue_amount: string; principal: string; grams: string | null; credibility: "good" | "neutral" | "poor"; collection_type: string;
  status: "active" | "closed" | "cancelled"; progress: string; gift_status: string; disb_no: string; source_ref: string; created_at: string;
}

export interface SchemePayment {
  id: number; receipt_no: string | null; chit_id: number; payment_date: string; entered_on: string; posting_date: string | null;
  entry_kind: EntryKind; instalments: number; due_from: number | null; due_to: number | null; amount: string;
  rate: string | null; grams: string | null; mode: string; reference: string; agent_id: number | null; agent_name: string;
  counter_no: string; collection_type: string; remarks: string; source_ref: string; status: "active" | "cancelled";
  version: number; cancel_reason: string; created_by_name: string; created_at: string;
}

export interface ChitDetail extends ChitRow {
  customer_address: string; employee_id: number | null; enrolment_type: string; bonus_type: string; bonus_value: string;
  late_rule: string; late_days: number | null; waive_purchase_wastage: boolean; refund_allowed: boolean; due_offset: number;
  remark: string; receipts: number; rounding_bound: string | null; next_due_no: number | null; next_due_date: string | null;
  instalments_complete: boolean; maturity_reached: boolean; adjustments: Adjustment[]; payments: SchemePayment[];
  gifts: { id: number; item: string; quantity: number; issue_date: string; employee_name: string; remarks: string; status: string; cancel_reason: string }[];
  events: { event_no: number; kind: string; date: string; reason: string; details: Record<string, unknown> | null; actor_name: string; created_at: string }[];
  cancel_reason: string; disbursement: Disbursement | null; past_disbursements: string[];
}

export interface ClosureOption { basis: "INR" | "WEIGHT"; principal: string; bonus: string; offer: string; value_inr: string | null; grams: string | null }
export interface ClosurePreview {
  chit_id: number; chit_no: string; kind: SchemeKind; closure_type: "maturity" | "early"; instalments_complete: boolean;
  maturity_reached: boolean; late_dues: number[]; bonus_eligible: boolean; bonus_reason: string; principal_cost: string;
  principal_grams: string | null; bonus: string; rate: string | null; options: ClosureOption[]; blocked: string;
}
export interface DisbursementEntry {
  id: number; kind: "refund" | "use" | "reversal"; entry_date: string; offer: string; bonus: string; principal: string; cost: string;
  forfeited_offer: string; forfeited_bonus: string; amount: string; rate: string | null; mode: string; reference: string;
  source_type: string; source_id: number | null; source_ref: string; reverses_id: number | null; reversed: boolean; reason: string;
  created_by_name: string; created_at: string;
}
export interface Disbursement {
  id: number; disb_no: string; chit_id: number; disb_date: string; closure_type: "maturity" | "early"; basis: "INR" | "WEIGHT";
  disbursement_type: "sale" | "new_advance"; rate: string | null; employee_name: string; principal_cost: string; principal_grams: string | null;
  principal_open: string; bonus_eligible: boolean; bonus_open: string; bonus_value: string; offer_amount: string; offer_reason: string;
  offer_left: string; bonus_left: string; principal_left: string; cost_left: string; available_inr: string | null; available_grams: string | null;
  use_status: string; remarks: string; status: string; cancel_reason: string; can_cancel: boolean; refundable: string | null;
  entries: DisbursementEntry[]; created_by_name: string; created_at: string;
}
export interface DisbursementVoucher {
  seller: { name: string; address: string; gstin: string }; show_rate: boolean; disbursement: Disbursement; chit_no: string; scheme_name: string; kind: SchemeKind;
  adjustment_type: AdjustmentType; customer_name: string; customer_mobile: string; customer_address: string; enrol_date: string;
  maturity_date: string; months: number; dues_paid: number;
}

export interface PagedChits {
  items: ChitRow[]; total: number; page: number; page_size: number; summary: { count: number; principal: string; grams: string };
}

export interface PaymentVersion {
  version: number; payment_date: string; instalments: number; amount: string; rate: string | null; grams: string | null;
  mode: string; reference: string; agent_name: string; counter_no: string; collection_type: string; remarks: string;
  reason: string; created_by_name: string; created_at: string;
}

export interface SchemeReceipt {
  seller: { name: string; address: string; gstin: string }; show_rate: boolean; receipt_no: string; payment_id: number; status: string; chit_no: string;
  scheme_name: string; kind: SchemeKind; customer_name: string; customer_mobile: string; customer_address: string;
  payment_date: string; entered_on: string; entry_kind: EntryKind; instalments: number; due_from: number | null; due_to: number | null;
  months: number; amount: string; rate: string | null; grams: string | null; mode: string; reference: string; agent_name: string;
  principal: string; total_grams: string | null; dues_paid: number; maturity_date: string; version: number; cancel_reason: string;
}

export interface Passbook {
  seller: { name: string; address: string; gstin: string }; show_rate: boolean; chit_no: string; scheme_name: string; kind: SchemeKind;
  adjustment_type: AdjustmentType; customer_name: string; customer_mobile: string; customer_address: string; enrol_date: string;
  maturity_date: string; months: number; instalment: string; bonus_text: string; status: string;
  rows: { receipt_no: string; payment_date: string; due_from: number | null; due_to: number | null; amount: string; rate: string | null;
    grams: string | null; mode: string; status: string; cumulative_amount: string; cumulative_grams: string | null }[];
  principal: string; grams: string | null; dues_paid: number; printed_on: string;
}

export interface ChitFilters { status: string; progress: string; kind: string; scheme_type_id: string; date_from: string; date_to: string }
export const EMPTY_CHIT_FILTERS: ChitFilters = { status: "", progress: "", kind: "", scheme_type_id: "", date_from: "", date_to: "" };
export type ChitQuery = ListQuery & { search: string; filters: ChitFilters };

export async function fetchChitsPage(q: ChitQuery): Promise<PagedChits> {
  return (await api.get<PagedChits>("/schemes/chits", {
    params: { page: q.page, page_size: q.pageSize, sort_by: q.sortBy, sort_dir: q.sortDir, search: q.search || undefined, ...filterParams({ ...q.filters }) },
  })).data;
}

export const useChits = (q: ChitQuery) =>
  useQuery({ queryKey: ["scheme-chits", q], queryFn: () => fetchChitsPage(q), placeholderData: keepPreviousData });

export const useCustomerChits = (customerId: number) => useQuery({
  queryKey: ["scheme-chits", "customer", customerId],
  queryFn: async () => (await api.get<PagedChits>("/schemes/chits", { params: { customer_id: customerId, page_size: 200 } })).data,
});

export const useChit = (id: number | undefined) => useQuery({
  queryKey: ["scheme-chit", id], queryFn: async () => (await api.get<ChitDetail>(`/schemes/chits/${id}`)).data, enabled: Boolean(id),
});

export const useSchemeTypes = () => useQuery({
  queryKey: ["scheme-types"], queryFn: async () => (await api.get<SchemeType[]>("/schemes/types")).data,
});

export const useSchemeRate = (on: string | null) => useQuery({
  queryKey: ["scheme-rate", on], queryFn: async () => (await api.get<{ date: string; rate: string | null }>("/schemes/rate", { params: { on } })).data,
  enabled: Boolean(on),
});

export const usePaymentVersions = (id: number | null) => useQuery({
  queryKey: ["scheme-payment-versions", id], enabled: Boolean(id),
  queryFn: async () => (await api.get<PaymentVersion[]>(`/schemes/payments/${id}/versions`)).data,
});

export const useSchemeReceipt = (id: number) => useQuery({
  ...FRESH_PRINT, queryKey: ["scheme-receipt", id], queryFn: async () => (await api.get<SchemeReceipt>(`/schemes/payments/${id}/receipt`)).data,
});

export const useClosurePreview = (id: number, enabled: boolean) => useQuery({
  queryKey: ["scheme-closure", id], enabled, queryFn: async () => (await api.get<ClosurePreview>(`/schemes/chits/${id}/closure`)).data,
});

export const useDisbursementVoucher = (id: number) => useQuery({
  ...FRESH_PRINT, queryKey: ["scheme-voucher", id], queryFn: async () => (await api.get<DisbursementVoucher>(`/schemes/disbursements/${id}/voucher`)).data,
});

export const usePassbook = (id: number) => useQuery({
  ...FRESH_PRINT, queryKey: ["scheme-passbook", id], queryFn: async () => (await api.get<Passbook>(`/schemes/chits/${id}/passbook`)).data,
});

function useInvalidateSchemes() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["scheme-chits", "scheme-chit", "scheme-types", "scheme-receipt", "scheme-passbook", "scheme-payment-versions", "scheme-closure", "scheme-voucher", "scheme-open", "report"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

/** Every chit write: POST/PUT /schemes{path} under an Idempotency-Key; answers the chit. */
export function useChitWrite() {
  const done = useInvalidateSchemes();
  return useMutation({
    mutationFn: async ({ path, body, key, method = "post" }: { path: string; body: unknown; key: string; method?: "post" | "put" }) =>
      (await api.request<ChitDetail>({ url: `/schemes${path}`, method, data: body, headers: { "Idempotency-Key": key } })).data,
    onSuccess: done,
  });
}

export function useSaveSchemeType() {
  const done = useInvalidateSchemes();
  return useMutation({
    mutationFn: async ({ id, body }: { id?: number; body: SchemeTypeBody }) =>
      (id ? await api.put<SchemeType>(`/schemes/types/${id}`, body) : await api.post<SchemeType>("/schemes/types", body)).data,
    onSuccess: done,
  });
}

// ------------------------------------------------------------------ redemption (Batch C)
/** A disbursement the customer can use now (GET /schemes/disbursements/open). */
export interface OpenDisbursement {
  id: number; disb_no: string; chit_id: number; chit_no: string; scheme_name: string; basis: "INR" | "WEIGHT";
  adjustment_type: AdjustmentType; waives: boolean; available_inr: string | null; available_grams: string | null;
  offer_left: string; value_today: string | null; rate_today: string | null;
}
/** What the disbursement does on the bill being entered (POST /schemes/quote; nothing is saved). */
export interface SchemeQuote {
  disbursement_id: number; disb_no: string; adjustment_type: AdjustmentType; waives: boolean; rate: string | null;
  lines: { index: number; tag: string; covered_grams: string; waiver: string }[];
  waiver: string; covered_grams: string; bill_total: string; net_payable: string; payable_before: string;
  max_amount: string; amount: string; grams: string | null; rounding: string; left_after: string | null; customer_pays: string;
}

export function useOpenDisbursements(customerId: number | null, enabled = true) {
  return useQuery({
    queryKey: ["scheme-open", customerId],
    enabled: enabled && customerId != null,
    queryFn: async () => (await api.get<OpenDisbursement[]>("/schemes/disbursements/open", { params: { customer_id: customerId } })).data,
  });
}

/** The quote for a bill body; ``body`` null while the bill is not ready (keyed on the body, so it follows every change). */
export function useSchemeQuote(body: object | null) {
  const text = body ? JSON.stringify(body) : "";
  return useQuery({
    queryKey: ["scheme-quote", text],
    enabled: body != null,
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 0,
    queryFn: async () => (await api.post<SchemeQuote>("/schemes/quote", JSON.parse(text))).data,
  });
}

/** Transfer a disbursement to a New order as advance, or return a transfer (order:update). */
export function useSchemeTransfer() {
  const done = useInvalidateSchemes();
  const orders = useInvalidateOrders();
  return useMutation({
    mutationFn: async ({ path, body, key: k }: { path: string; body: unknown; key: string }) =>
      (await api.post<{ order_id: number }>(`/schemes${path}`, body, { headers: { "Idempotency-Key": k } })).data,
    onSuccess: () => { done(); orders(); },
  });
}

// ------------------------------------------------------------------ Batch D: customer statement and dashboard
export interface StatementRow {
  date: string; chit_id: number; chit_no: string; document: string; description: string; cash: string; inr: string; grams: string;
  balance_inr: string; balance_grams: string; status: string;
}
export interface CustomerStatement {
  customer_id: number; chits: ChitRow[]; rows: StatementRow[]; received: string; refunded: string; available_inr: string; available_grams: string;
}
export function useCustomerStatement(customerId: number) {
  return useQuery({
    queryKey: ["schemes", "statement", customerId],
    queryFn: async () => (await api.get<CustomerStatement>(`/schemes/customers/${customerId}/statement`)).data,
  });
}

export interface SchemeDashboard {
  date_from: string; date_to: string; active_chits: number; active_money: number; active_weight: number;
  today_receipts: number; today_amount: string; today_grams: string; period_receipts: number; period_amount: string; period_grams: string;
  overdue_chits: number; overdue_dues: number; overdue_amount: string; maturing_chits: number; matured_unclosed: number;
  unused_disbursements: number; unused_inr: string; unused_grams: string; money_held: string; weight_held: string; weight_cost: string;
  weight_value: string | null; rate_today: string | null; pending_gifts: number;
}
export function useSchemeDashboard(range: { date_from: string; date_to: string }) {
  return useQuery({
    queryKey: ["schemes", "dashboard", range],
    queryFn: async () => (await api.get<SchemeDashboard>("/schemes/dashboard", { params: range })).data,
    placeholderData: keepPreviousData,
  });
}
