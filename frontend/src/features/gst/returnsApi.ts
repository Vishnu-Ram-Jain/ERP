/** Server calls of the GST menu (GST Phase 1B, batch 3). Every query key starts with ["gst", "menu"]: one refresh reads all. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { TaxDocument } from "./api";
import type { Pack } from "./pack";
import type { Figures, Form, MonthStatus } from "./returnRules";

export interface Filing {
  form: Form; arn: string; filed_on: string; figures: Figures; portal: Figures; difference: Figures; open_exceptions: number;
  reason: string; created_at: string; created_by_name: string;
}
export interface MonthRow {
  period: string; status: MonthStatus; version: number; documents: number; total: Figures; gstr1_due: string; gstr3b_due: string;
  late: string; filings: Filing[]; reviewed_at: string | null; reviewed_by_name: string; note: string;
}
export interface Check {
  no: number; title: string; rule: string; state: "agrees" | "differs" | "waiting"; left_label: string; left: string | null;
  right_label: string; right: string | null; problems: string[];
}
export interface OpenPoint {
  key: string; period: string; code: string; type: "blocking" | "statutory" | "information"; title: string; text: string; ref: string;
  entity_type: string; entity_id: number | null; amount: string | null; point: number | null; open_type: string; open_id: number | null;
  carried: boolean; state: "open" | "explained" | "accountant_position"; note: string; given_by: string; given_on: string | null;
  reference: string;
}
export interface MonthDetail extends MonthRow { checks: Check[]; exceptions: OpenPoint[]; may_review: boolean; review_blockers: string[] }
export interface Overview { starts_on: string | null; today: string; reverse_charge: boolean; months: MonthDetail[] }

export interface ReturnRow extends Figures {
  id: number; doc_type: string; title: string; doc_no: string; document_date: string; party_name: string; party_gstin: string;
  place_of_supply: string; table: string; rate: string; total: string; original: string;
}
export interface PlaceRow extends Figures { place_of_supply: string; supply: string; rate: string }
export interface HsnRow extends Figures { business: boolean; hsn_code: string; unit_code: string; rate: string; quantity: string }
export interface SeriesRow { doc_type: string; nature: string; first_no: string; last_no: string; total: number; cancelled: number; net: number }
export interface AmendmentRow extends Figures {
  correction_id: number; table: string; doc_no: string; document_date: string; party_name: string; party_gstin: string; period: string;
  filed: Figures; correct: Figures; reported: boolean;
}
export interface TableRow extends Figures { table: string; title: string; documents: number }
export interface Gstr1 {
  period: string; tables: TableRow[]; documents: Figures; amendments_total: Figures; total: Figures; rows: ReturnRow[];
  consumers: PlaceRow[]; amendments: AmendmentRow[]; hsn: HsnRow[]; series: SeriesRow[]; no_effect: ReturnRow[];
}
export interface MissingItem { code: string; text: string; count: number | null; value: string | null; tax: string | null }
export interface Gstr3b { period: string; heading: string; outward: Figures; inward_reverse: Figures; other_states: PlaceRow[]; missing: MissingItem[] }
export interface Correction {
  id: number; kind: string; period: string; doc_no: string; document_id: number | null; sale_id: number | null; party_name: string;
  filed: Figures; filed_gstin: string; correct: Figures; change: Figures; route: string; target_period: string; status: string;
  reason: string; accountant_reference: string; created_at: string; created_by_name: string;
}
export interface StatutoryPoint {
  no: number; title: string; question: string; done: string; needed_for: string; answered: boolean; note: string; given_by: string;
  given_on: string | null; reference: string;
}
export interface PurchaseRow {
  key: string; kind: "purchase" | "silver"; id: number; ref: string; date: string; dealer_name: string; dealer_gstin: string;
  invoice_no: string; invoice_date: string | null; taxable: string | null; cgst: string | null; sgst: string | null; igst: string | null;
  tax: string; reverse_charge: boolean; warnings: string[];
}
export interface DealerNoteRow {
  key: string; kind: "CN" | "DN"; return_id: number | null; purchase_id: number | null; return_no: string; return_date: string; dealer_name: string; dealer_gstin: string; note_no: string;
  note_date: string | null; received_on: string | null; taxable: string | null; cgst: string | null; sgst: string | null;
  igst: string | null; tax: string | null; state: "received" | "waiting" | "cancelled";
}
export interface Paged<T> { items: T[]; total: number; totals: Record<string, string> }

type Body = Record<string, unknown>;
export const MENU = ["gst", "menu"];
const get = async <T,>(path: string, params?: Body) => (await api.get<T>(path, { params })).data;
const useMenu = <T,>(key: unknown[], path: string, enabled = true) =>
  useQuery({ queryKey: [...MENU, ...key], queryFn: () => get<T>(path), enabled, staleTime: 0 });

export const useGstOverview = () => useMenu<Overview>(["overview"], "/gst/overview");
export const useGstMonths = () => useMenu<MonthRow[]>(["months"], "/gst/months");
export const useGstMonth = (p: string | null) => useMenu<MonthDetail>(["month", p], `/gst/months/${p}`, Boolean(p));
export const useGstr1 = (p: string | null) => useMenu<Gstr1>(["gstr1", p], `/gst/months/${p}/gstr1`, Boolean(p));
export const useGstr3b = (p: string | null) => useMenu<Gstr3b>(["gstr3b", p], `/gst/months/${p}/gstr3b`, Boolean(p));
export const useCorrections = () => useMenu<Correction[]>(["corrections"], "/gst/corrections");
export const useStatutoryPoints = () => useMenu<StatutoryPoint[]>(["points"], "/gst/points");
export const fetchPack = (p: string) => get<Pack>(`/gst/months/${p}/pack`);

export type Register = "documents" | "registers/purchases" | "registers/dealer-credit-notes";
export const fetchRegister = <T,>(name: Register, params: Body) => get<Paged<T>>(`/gst/${name}`, params);
export const useRegister = <T,>(name: Register, params: Body) => useQuery({
  queryKey: [...MENU, name, params], queryFn: () => fetchRegister<T>(name, params), staleTime: 0,
  placeholderData: (prev: Paged<T> | undefined) => prev,
});
/** The documents a correction may name: issued invoices and notes of a filed month. */
export const useMonthDocuments = (p: string | null) => useQuery({
  queryKey: [...MENU, "pick", p], enabled: Boolean(p), staleTime: 0,
  queryFn: () => get<Paged<TaxDocument>>("/gst/documents", { period: p, status: "issued", statutory: true, page_size: 2000 }),
});

/** One step of a month; everything of the GST menu is read again, also after a refusal (someone else may have been first). */
function useStep<V>(send: (v: V) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: send, onSettled: () => qc.invalidateQueries({ queryKey: ["gst"] }) });
}
export const useReview = () => useStep(({ period, body }: { period: string; body: Body }) => api.post(`/gst/months/${period}/review`, body));
export const useReopen = () => useStep(({ period, body }: { period: string; body: Body }) => api.post(`/gst/months/${period}/reopen`, body));
export const useRecordFiling = () => useStep(({ period, body }: { period: string; body: Body }) => api.post(`/gst/months/${period}/filings`, body));
export const useAddNotes = () => useStep(({ period, body }: { period: string; body: Body }) => api.post(`/gst/months/${period}/notes`, body));
export const useAnswerPoint = () => useStep(({ no, body }: { no: number; body: Body }) => api.post(`/gst/points/${no}`, body));
export const useAddCorrection = () => useStep((body: Body) => api.post("/gst/corrections", body));
export const useWithdrawCorrection = () => useStep(({ id, body }: { id: number; body: Body }) => api.post(`/gst/corrections/${id}/withdraw`, body));
