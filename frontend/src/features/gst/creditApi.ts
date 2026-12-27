/** Server calls of input credit and GSTR-2B (GST Phase 2). Keys start with ["gst", "menu"] like the rest of the GST menu. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { GstBill, TaxParts } from "./creditRules";
import { MENU, type Paged } from "./returnsApi";

export interface TaxSum extends TaxParts { total: string }
export interface CreditRow {
  id: number; status: "active" | "cancelled"; source: string; source_id: number; ref: string; entry_date: string; period: string;
  supplier_name: string; supplier_gstin: string; doc_type: string; doc_no: string; doc_date: string | null; route: "other" | "reverse_charge";
  taxable: string; tax: string; pending: string; eligible: string; claimed: string; blocked: string; temporary: string; permanent: string;
  reduced: string; ready: string; state: "ready" | "waiting" | "decide" | "done"; waiting_for: string; match_result: string;
  match_period: string | null; claim_month: string | null; claim_limit: string | null; last_day_180: string | null;
  liability_period: string | null; discharged: boolean; reasons: string[];
}
export interface Line2b {
  id: number; section: string; list: string; period: string; supplier_gstin: string; supplier_name: string; doc_type: string; doc_no: string;
  doc_date: string; taxable: string; cgst: string; sgst: string; igst: string; tax: string; reverse_charge: boolean; reason_code: string;
  original_no: string;
}
export interface CreditEntry {
  id: number; kind: "move" | "reason"; from_state: string | null; to_state: string; cause: string; cause_name: string; amount: TaxSum;
  period: string; status: "posted" | "planned" | "withdrawn"; reason: string; entry_date: string; created_at: string; created_by_name: string;
}
export interface CreditDetail {
  row: CreditRow; recorded: TaxSum; states: Record<string, TaxSum>; filed: Record<string, TaxSum>;
  checks: { code: string; ok: boolean; text: string }[]; can_confirm: TaxSum; needs_reason: boolean; differences: Record<string, string>;
  match_id: number | null; line: Line2b | null;
  open_reasons: { entry_id: number; cause: string; cause_name: string; amount: TaxSum; period: string; reason: string }[]; entries: CreditEntry[];
}
export interface MonthCredit { period: string; planned: boolean; claimed: TaxSum; reversed: TaxSum; reclaimed: TaxSum; lost: TaxSum }

export interface Section2b { list: string; section: string; name: string; documents: number; taxable: string; cgst: string; sgst: string; igst: string }
export interface Change2b {
  kind: "new" | "changed" | "missing"; supplier_gstin: string; supplier_name: string; doc_type: string; doc_no: string; doc_date: string;
  tax: string; earlier_tax: string | null;
}
export interface Check2b {
  period: string; sha256: string; layout: string; generated_on: string | null; parts: number; documents: number; sections: Section2b[];
  replaces: number | null; changes: Change2b[]; month_filed: boolean;
}
export interface Import2b {
  id: number; period: string; version: number; status: "current" | "superseded"; parts: number; generated_on: string | null; documents: number;
  sections: Section2b[]; created_at: string; created_by_name: string;
}
export interface Suggestion2b {
  document_id: number; ref: string; supplier_name: string; supplier_gstin: string; doc_no: string; doc_date: string | null; tax: string; why: string;
}
export interface CompareRow {
  key: string; result: string; line: Line2b | null; document_id: number | null; documents: number; ref: string; supplier_name: string;
  supplier_gstin: string; doc_no: string; doc_date: string | null; our_taxable: string | null; our_tax: string | null; difference: string | null;
  match_id: number | null; decision: string; reason: string; automatic: boolean; portal_action: string; already_reversed: string; suggestions: Suggestion2b[];
}
export interface Comparison extends Paged<CompareRow> { period: string; uploaded: boolean; summary: { result: string; count: number; tax: string }[] }

export interface SavedBill extends GstBill {
  id: number; version: number; total: string; time_of_supply: string | null; time_rule: string; itc_document_id: number | null;
  states: Record<string, TaxSum>; locked: string; self_invoice_no: string; self_invoice_id: number | null;
}
export interface ReverseCase { key: string; name: string; code: string; rate: string; only_unregistered: boolean }

type Body = Record<string, unknown>;
const get = async <T,>(path: string, params?: Body) => (await api.get<T>(path, { params, paramsSerializer: { indexes: null } })).data;

export const fetchCredit = (params: Body) => get<Paged<CreditRow>>("/gst/input-credit", params);
export const useCredit = (params: Body) => useQuery({
  queryKey: [...MENU, "credit", params], queryFn: () => fetchCredit(params), staleTime: 0, placeholderData: (prev?: Paged<CreditRow>) => prev,
});
export const useCreditDetail = (id: number | null) => useQuery({
  queryKey: [...MENU, "credit-detail", id], queryFn: () => get<CreditDetail>(`/gst/input-credit/${id}`), enabled: id != null, staleTime: 0,
});
/** The credit of one purchase, silver entry or GST bill; null when it has none. */
export const useCreditOf = (source: "purchase" | "silver" | "bill", id: number | null | undefined, enabled = true) => useQuery({
  queryKey: [...MENU, "credit-of", source, id], queryFn: () => get<CreditDetail | null>(`/gst/input-credit/of/${source}/${id}`),
  enabled: enabled && Boolean(id), staleTime: 0,
});
export const useMonthCredit = (p: string) => useQuery({
  queryKey: [...MENU, "month-credit", p], queryFn: () => get<MonthCredit>(`/gst/months/${p}/input-credit`), enabled: Boolean(p), staleTime: 0,
});
export const useImports2b = (p: string) => useQuery({
  queryKey: [...MENU, "gstr2b", p], queryFn: () => get<Import2b[]>("/gst/gstr2b", { period: p }), enabled: Boolean(p), staleTime: 0,
});
export const fetchComparison = (p: string, params: Body) => get<Comparison>(`/gst/gstr2b/${p}/compare`, params);
export const useComparison2b = (p: string, params: Body) => useQuery({
  queryKey: [...MENU, "gstr2b-compare", p, params], queryFn: () => fetchComparison(p, params), staleTime: 0,
  placeholderData: (prev?: Comparison) => prev,
});
export const useReverseCases = (enabled: boolean) => useQuery({
  queryKey: ["gst", "reverse-charge-cases"], queryFn: () => get<ReverseCase[]>("/gst/reverse-charge-cases"), enabled, staleTime: 60_000,
});

export interface UnpaidRow {
  document_id: number; source: string; source_id: number; ref: string; supplier_name: string; supplier_gstin: string; doc_no: string;
  doc_date: string | null; last_day: string | null; days_left: number | null; invoice: string; returned: string; unpaid: string; tax: string;
  claimed: string; pending: string; at_risk: string; reversed: string; state: string;
  proposal: { kind: string; period: string; as_of: string; amount: TaxSum; invoice: string; returned: string; kept: string; unpaid: string; redo: boolean; can_decide: boolean } | null;
}
export interface InterestResult { interest: string | null; problem: string; parts: { amount: string; since: string; until: string; days: number; interest: string }[] }
export interface InterestAdjustment { calculated: string; adjusted: string; difference: string; reason: string; filed_on: string; actor_name: string; at: string }
export interface InterestRow {
  entry_id: number; document_id: number; ref: string; doc_no: string; supplier_name: string; period: string; cause: string; amount: TaxSum; given_back_on: string;
  planned: boolean; method_a: InterestResult; method_b: InterestResult; method: "a" | "b" | null; reviewed: string | null;
  /** The adjustment behind the reviewed amount, and every one ever made. */
  adjustment: InterestAdjustment | null; adjustments: InterestAdjustment[];
}
export interface CreditProblem { code: string; text: string; document_id: number | null; entry_id: number | null; ref: string }
export interface LedgerLine {
  id: number; entry_date: string; line_no: number; reference: string; kind: "credit" | "debit"; return_period: string | null; cgst: string; sgst: string;
  igst: string; balance_cgst: string; balance_sgst: string; balance_igst: string; status: string; reason: string; follows: boolean;
}
export interface FilingDocument { id: number; ref: string; doc_no: string; doc_date: string | null; period: string; claimed: string; state: string; note: string }
export interface SupplierFiling { supplier_gstin: string; supplier_name: string; claimed: string; to_check: number; documents: FilingDocument[] }
export interface FilingYear { fy: string; check_by: string; reverse_by: string; suppliers: SupplierFiling[] }
export interface EarlierPurchase {
  purchase_id: number; ref: string; entry_date: string; dealer_name: string; invoice_no: string; invoice_date: string | null; tax: string; on_credit: boolean;
}
export const useUnpaid = () => useQuery({ queryKey: [...MENU, "unpaid"], queryFn: () => get<UnpaidRow[]>("/gst/unpaid-180"), staleTime: 0 });
export const useInterest = (filedOn: string | null, period: string) => useQuery({
  queryKey: [...MENU, "interest", period, filedOn], queryFn: () => get<InterestRow[]>("/gst/reversal-interest", { period, filed_on: filedOn ?? undefined }), staleTime: 0,
});
export const useCreditProblems = (p: string) => useQuery({
  queryKey: [...MENU, "credit-problems", p], queryFn: () => get<CreditProblem[]>(`/gst/months/${p}/credit-problems`), enabled: Boolean(p), staleTime: 0,
});
export const useCreditLedger = () => useQuery({ queryKey: [...MENU, "credit-ledger"], queryFn: () => get<LedgerLine[]>("/gst/credit-ledger"), staleTime: 0 });
export const useSupplierFiling = (fy: string) => useQuery({
  queryKey: [...MENU, "supplier-filing", fy], queryFn: () => get<FilingYear>("/gst/supplier-filing", { fy }), staleTime: 0,
});
export const useEarlier = (enabled: boolean) => useQuery({
  queryKey: [...MENU, "earlier"], queryFn: () => get<EarlierPurchase[]>("/gst/earlier-purchases"), enabled, staleTime: 0,
});

/** One step; the GST screens are read again, also after a refusal (someone else may have been first). */
function useStep<V, R = unknown>(send: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: send, onSettled: () => qc.invalidateQueries({ queryKey: ["gst"] }) });
}
export const useCreditStep = () => useStep(async ({ id, what, body }: { id: number; what: string; body: Body }) =>
  (await api.post<CreditDetail>(`/gst/input-credit/${id}/${what}`, body)).data);
export const useConfirmMany = () => useStep(async (ids: number[]) => (await api.post<number>("/gst/input-credit/confirm", { ids })).data);
export const useGstPost = () => useStep(({ path, body }: { path: string; body: Body }) => api.post(`/gst/${path}`, body));
export const useLineStep = () => useStep(({ path, body }: { path: string; body: Body }) => api.post(`/gst/gstr2b/${path}`, body));

const form = (files: File[], more: Record<string, string> = {}) => {
  const f = new FormData();
  files.forEach((x) => f.append("files", x));
  Object.entries(more).forEach(([k, v]) => f.append(k, v));
  return f;
};
export const useCheck2b = () => useMutation({
  mutationFn: async ({ period, files }: { period: string; files: File[] }) => (await api.post<Check2b>(`/gst/gstr2b/${period}/check`, form(files))).data,
});
export const useImport2b = () => useStep(async ({ period, files, sha256 }: { period: string; files: File[]; sha256: string }) =>
  (await api.post<{ imported: Import2b; joined: number; carried_over: number; changes: Change2b[] }>(`/gst/gstr2b/${period}/import`, form(files, { sha256 }))).data);
