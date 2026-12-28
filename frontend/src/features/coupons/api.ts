import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { clean } from "@/features/expenses/api";
import type { SaleDetail } from "@/features/sales/api";
import type { CodeFormat, CouponOffer, OutcomeBody } from "./couponRules";

export interface Counts {
  printed: number; waiting: number; remaining: number; cancelled_unprinted: number; cancelled_printed: number;
  redeemed: number; valid: number;
}
export interface Terms {
  version: number; amount: string; min_bill: string | null; valid_from: string; valid_until: string; description: string;
}
export interface Lot {
  id: number; lot_no: string; quantity: number; counts: Counts;
  /** Newest first; more than one after an edit of a partly printed lot. */
  terms: (Terms & { id: number; count: number })[];
  status: string; note: string; created_by_name: string; created_at: string;
  /** The one branch where the coupons can be used; null: every branch. */
  only_branch: string | null;
}
export interface PrintBrief {
  id: number; kind: "print" | "reprint"; quantity: number; state: "not_opened" | "waiting" | "closed"; printed: number;
  reason: string; note: string; requested_by_name: string; requested_at: string; outcome_by_name: string; outcome_at: string | null;
}
export interface LotDetail extends Lot {
  /** How many coupons Edit and Cancel remaining would touch. */
  changeable: number;
  waiting_answer: boolean;
  code_example: string;
  terms_history: (Terms & { reason: string; created_by_name: string; created_at: string })[];
  prints: PrintBrief[];
}
export interface CouponRow {
  id: number; serial: number; code: string; amount: string; valid_from: string; valid_until: string; status: string;
  print_state: "unprinted" | "in_print" | "printed"; waiting: boolean; printed_at: string | null; cancelled_at: string | null;
  cancel_reason: string;
}
export interface HistoryEntry { at: string; what: string; by: string; note: string }
export interface CouponDesign {
  title: string; terms: string; accent: string; show_logo: boolean; show_shop_name: boolean; show_lot_no: boolean; cut_lines: boolean;
}
export interface DesignSettings { version: number; design: CouponDesign; defaults: CouponDesign; shop_name: string; has_logo: boolean }
export interface FormatSettings extends CodeFormat { version: number; combinations: number; issued: number; letter: string }
export interface CouponValues {
  code: string; lot_no: string; serial: number; amount: string; min_bill: string | null; issued_on: string; valid_from: string;
  valid_until: string; description: string;
}
export interface PrintItem { position: number; coupon_id: number; values: CouponValues; result: "printed" | "not_printed" | null }
export interface PrintPreview {
  lot_id: number; lot_no: string; kind: "print" | "reprint"; design: CouponDesign; shop_name: string; items: PrintItem[];
}
export interface PrintRequest extends PrintPreview {
  id: number; state: PrintBrief["state"]; reason: string; note: string; requested_by_name: string; requested_at: string;
  handed_over_at: string | null; outcome_by_name: string; outcome_at: string | null;
}
export interface PrintBody { quantity?: number; coupon_ids?: number[]; reason?: string }

export interface LotFilters { search?: string; date_from?: string; date_to?: string; sort_by?: string; sort_dir?: "asc" | "desc" }
export interface TermsBody {
  amount: string; min_bill: string | null; valid_from: string; valid_until: string; description: string;
}

/** One use of a coupon on a bill. */
export interface Redemption {
  id: number; coupon_id: number; lot_id: number; lot_no: string; serial: number; code: string; sale_id: number; bill_no: string;
  customer: string; employee: string; amount: string; eligible_amount: string; redeemed_at: string; redeemed_by_name: string;
  reversed_at: string | null; reversed_by_name: string; reversal_reason: string;
}
export interface FoundCoupon {
  id: number; lot_id: number; lot_no: string; serial: number; code: string; amount: string; min_bill: string | null;
  valid_from: string; valid_until: string; description: string; status: string; generated_at: string; generated_by_name: string;
  printed_at: string | null; cancelled_at: string | null; cancel_reason: string; last_use: Redemption | null;
}
/** generated = unprinted + waiting + unused + redeemed + expired + cancelled. */
export interface ReportFigures {
  generated: number; unprinted: number; waiting: number; unused: number; redeemed: number; expired: number; cancelled: number;
  printed: number; discount: string;
}
export interface ReportRow extends ReportFigures {
  key: string; day: string; lots: number; lot_id: number | null; lot_no: string; description: string;
}

interface Page<T> { items: T[]; total: number; page: number; page_size: number }
export type FoundList = Page<FoundCoupon> & { details_hidden: boolean };
export type CouponReport = Page<ReportRow> & { lots: number; totals: ReportFigures };
export type RedemptionList = Page<Redemption> & { used: number; reversed: number; discount: string };
const KEY = "coupons";
const withKey = (key: string) => ({ headers: { "Idempotency-Key": key } });
/** Another person may print or cancel at any time, and the print page is another tab: read again on return. */
const live = { refetchOnWindowFocus: "always", staleTime: 0 } as const;

function useChange<V, R>(run: (v: V) => Promise<R>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: run, onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }) });
}

// ------------------------------------------------------------------ lots
export const useLots = (f: LotFilters, page: number, pageSize: number) => useQuery({
  queryKey: [KEY, "lots", f, page, pageSize],
  queryFn: async () => (await api.get<Page<Lot>>("/coupons/lots", { params: clean({ ...f, page, page_size: pageSize }) })).data,
  placeholderData: keepPreviousData,
  ...live,
});

export const useLot = (id: number) => useQuery({
  queryKey: [KEY, "lot", id],
  queryFn: async () => (await api.get<LotDetail>(`/coupons/lots/${id}`)).data,
  ...live,
});

export const useCoupons = (lotId: number, params: { state?: string; sort_by?: string; sort_dir?: string }, page: number,
  pageSize: number) => useQuery({
  queryKey: [KEY, "coupons", lotId, params, page, pageSize],
  queryFn: async () => (await api.get<Page<CouponRow>>(`/coupons/lots/${lotId}/coupons`,
    { params: clean({ ...params, page, page_size: pageSize }) })).data,
  placeholderData: keepPreviousData,
  ...live,
});

export const useCouponHistory = (id: number) => useQuery({
  queryKey: [KEY, "history", id],
  queryFn: async () => (await api.get<HistoryEntry[]>(`/coupons/${id}/history`)).data,
});

export const useGenerate = () => useChange(async (v: { body: TermsBody & { quantity: number; note: string; all_branches: boolean }; key: string }) =>
  (await api.post<LotDetail>("/coupons/lots", v.body, withKey(v.key))).data);

export const useEditTerms = () => useChange(async (v: { id: number;
  body: TermsBody & { base_version: number; expected_count: number; reason: string } }) =>
  (await api.put<LotDetail>(`/coupons/lots/${v.id}/terms`, v.body)).data);

export const useEditNote = () => useChange(async (v: { id: number; note: string }) =>
  (await api.put<LotDetail>(`/coupons/lots/${v.id}/note`, { note: v.note })).data);

export const useCancelRemaining = () => useChange(async (v: { id: number; expected_count: number; reason: string }) =>
  (await api.post<LotDetail>(`/coupons/lots/${v.id}/cancel-remaining`, { expected_count: v.expected_count, reason: v.reason })).data);

export const useCancelCoupon = () => useChange(async (v: { id: number; reason: string }) =>
  (await api.post<LotDetail>(`/coupons/${v.id}/cancel`, { reason: v.reason })).data);

// ------------------------------------------------------------------ printing
export const usePrintPreview = (lotId: number | null, body: PrintBody) => useQuery({
  queryKey: [KEY, "preview", lotId, body],
  queryFn: async () => (await api.post<PrintPreview>(`/coupons/lots/${lotId}/print-preview`, body)).data,
  enabled: lotId !== null,
  gcTime: 0,
});

export const usePrintRequest = (id: number | null) => useQuery({
  queryKey: [KEY, "print", id],
  queryFn: async () => (await api.get<PrintRequest>(`/coupons/print-requests/${id}`)).data,
  enabled: id !== null,
  ...live,
});

export const requestPrint = async (lotId: number, body: PrintBody, key: string) =>
  (await api.post<PrintRequest>(`/coupons/lots/${lotId}/print-requests`, body, withKey(key))).data;
export const handover = async (id: number, pageToken: string) =>
  (await api.post<PrintRequest>(`/coupons/print-requests/${id}/handover`, { page_token: pageToken })).data;
export const useOutcome = () => useChange(async (v: { id: number; body: OutcomeBody }) =>
  (await api.post<PrintRequest>(`/coupons/print-requests/${v.id}/outcome`, v.body)).data);

// ------------------------------------------------------------------ use on a bill
export interface CouponCheckBody {
  code: string; bill_date: string; party_type: string; b2b: boolean; discount_mode: string; subtotal: string;
}
export const useCheckCoupon = () => useMutation({
  mutationFn: async (body: CouponCheckBody) => (await api.post<CouponOffer>("/coupons/check", body)).data,
});

/** The coupon a saved bill was made with, or null. Asked only for a bill with line discounts, which is how one is stored. */
export const useBillCoupon = (saleId: number | undefined, hasLineDiscount: boolean) => useQuery({
  queryKey: [KEY, "bill", saleId],
  queryFn: async () => (await api.get<{ code: string } | null>(`/coupons/by-bill/${saleId}`)).data,
  enabled: Boolean(saleId) && hasLineDiscount,
});

/** Saves a bill with its coupon, both or neither. `payload` is the body of POST /sales, without a discount. */
export function useCreateCouponBill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ code, payload, key }: { code: string; payload: Record<string, unknown>; key: string }) => {
      const res = await api.post<SaleDetail>("/coupons/bills", { code, bill: payload }, withKey(key));
      return { ...res.data, replayed: res.headers["idempotent-replayed"] === "true" };
    },
    // A bill changes sales, stock, balances, the dashboard and the coupon: whatever is open is read again.
    onSuccess: () => { qc.invalidateQueries(); },
  });
}

// ------------------------------------------------------------------ finding and reports
type CouponReportName = "find" | "report" | "redemptions";
type CouponReportParams = Record<string, string | number | undefined>;
export const couponReport = async <T>(name: CouponReportName, params: CouponReportParams): Promise<T> =>
  (await api.get<T>(`/coupons/${name}`, { params: clean(params) })).data;

/** Keyed under "report" as the Reports pages are, so their Refresh button reads it again. */
export const useCouponReport = <T>(name: CouponReportName, params: CouponReportParams, enabled = true) => useQuery({
  queryKey: ["report", KEY, name, params],
  queryFn: () => couponReport<T>(name, params),
  placeholderData: name === "find" ? undefined : keepPreviousData,
  enabled,
  retry: false,
  ...live,
});

// ------------------------------------------------------------------ settings
export const useFormat = (enabled = true) => useQuery({
  queryKey: [KEY, "format"], enabled, queryFn: async () => (await api.get<FormatSettings>("/coupons/format")).data,
});
export const useSaveFormat = () => useChange(async (v: CodeFormat & { base_version: number }) =>
  (await api.put<FormatSettings>("/coupons/format", v)).data);
export const useDesign = (enabled = true) => useQuery({
  queryKey: [KEY, "design"], enabled, queryFn: async () => (await api.get<DesignSettings>("/coupons/design")).data,
});
export const useSaveDesign = () => useChange(async (v: { base_version: number; design: CouponDesign }) =>
  (await api.put<DesignSettings>("/coupons/design", v)).data);
/** The logo of the Bill Print Configuration, for people who print coupons without Sales permissions. */
export const useCouponLogo = (hasLogo: boolean) => useQuery({
  queryKey: [KEY, "logo"],
  queryFn: async () => URL.createObjectURL((await api.get<Blob>("/coupons/logo", { responseType: "blob" })).data),
  enabled: hasLogo,
});
