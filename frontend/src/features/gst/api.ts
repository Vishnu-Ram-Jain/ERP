import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { forgetShopHeader } from "@/core/printWindow";
import type { Tax } from "@/features/products/api";
import type { PlannedDocument } from "@/features/sales/api";
import type { Invoice, PrintSettings } from "@/features/sales/invoiceTypes";

export interface Registration {
  id: number; legal_name: string; trade_name: string; gstin: string; address: string; pincode: string;
  state_code: string; state: string; registration_type: string; registered_on: string; filing_frequency: string;
  status: string; valid_from: string; valid_to: string | null; change_reason: string; changed_by: string; updated_at: string;
}
export interface GstRate {
  id: number; code: string; variant: string; kind: "HSN" | "SAC"; description: string; unit_code: string; treatment: string;
  rate: string; valid_from: string; valid_to: string | null; statutory_from: string | null; reference: string;
}
export interface ComparisonRow {
  code: string; description: string; use: string; reference_rate: string | null; tax_master_rate: string | null;
  result: "same" | "different" | "no_reference" | "no_tax_row";
}
export interface MissingRow { id: number; name: string; missing: string[] }
export interface MissingList { total: number; items: MissingRow[] }
export interface MissingDetails { dealers: MissingList; purchases: MissingList; imports: MissingList }
export interface ImportRecord {
  id: number; source_system: string; entity_type: string; entity_id: number; source_ref: string; source_doc_no: string;
  source_doc_date: string | null; batch: string; gst_status: string; note: string;
}

type Body = Record<string, unknown>;
const get = async <T,>(path: string, params?: Body) => (await api.get<T>(path, { params })).data;

/** The State codes, for any signed-in user (customer and dealer forms). */
export function useGstStates() {
  return useQuery({ queryKey: ["gst-states"], queryFn: () => get<Record<string, string>>("/gst/states"), staleTime: Infinity });
}
export function useStateOptions() {
  const { data } = useGstStates();
  return Object.entries(data ?? {}).sort(([, a], [, b]) => a.localeCompare(b)).map(([value, name]) => ({ value, label: `${name} (${value})` }));
}

export const useRegistrations = () => useQuery({ queryKey: ["gst", "registrations"], queryFn: () => get<Registration[]>("/gst/registrations") });
export const useGstRates = () => useQuery({ queryKey: ["gst", "rates"], queryFn: () => get<GstRate[]>("/gst/rates") });
export const useComparison = (on: string) =>
  useQuery({ queryKey: ["gst", "comparison", on], queryFn: () => get<ComparisonRow[]>("/gst/comparison", { on }) });
export const useMissingDetails = () => useQuery({ queryKey: ["gst", "missing"], queryFn: () => get<MissingDetails>("/gst/missing") });
export const useImports = () => useQuery({ queryKey: ["gst", "imports"], queryFn: () => get<ImportRecord[]>("/gst/imports") });

/** One change of the GST masters; every list that shows them is read again. */
function useGstChange<V>(send: (v: V) => Promise<unknown>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: send,
    onSuccess: () => {
      forgetShopHeader();
      for (const key of ["gst", "taxes", "hsn-codes", "print-settings", "shop-header"]) qc.invalidateQueries({ queryKey: [key] });
    },
  });
}
export const useSaveRegistration = () => useGstChange(({ id, body }: { id: number | null; body: Body }) =>
  (id == null ? api.post("/gst/registrations", body) : api.put(`/gst/registrations/${id}`, body)));
export const useSaveRate = () => useGstChange(({ id, body }: { id: number | null; body: Body }) =>
  (id == null ? api.post("/gst/rates", body) : api.put(`/gst/rates/${id}`, body)));
export const useSaveTax = () => useGstChange(({ id, body }: { id: number | null; body: Body }) =>
  (id == null ? api.post<Tax>("/taxes", body) : api.put<Tax>(`/taxes/${id}`, body)));
export const useDeleteTax = () => useGstChange((id: number) => api.delete(`/taxes/${id}`));
export const useNewTaxRate = () => useGstChange((body: Body) => api.post("/taxes/new-rate", body));
export const useSetImportStatus = () => useGstChange(({ id, body }: { id: number; body: Body }) => api.put(`/gst/imports/${id}`, body));

// ------------------------------------------------------------------ GST register and tax documents (Phase 1B)
export interface GstOption {
  id: number; option_key: string; value: string; valid_from: string; valid_to: string | null; reason: string; updated_at: string;
}
export interface RegisterState {
  starts_on: string | null; active: boolean; metal_two_supply: boolean; reverse_charge: boolean; cash_limit: string | null;
  today: string; shop_state: string;
  /** The codes silver to a dealer may carry, and the one of the setting. */
  silver_codes: { code: string; description: string }[]; silver_code: string;
}
export interface TaxDocument {
  id: number; doc_type: "INV" | "CN" | "DN" | "MI" | "SI" | "PV"; title: string; doc_no: string; revision_no: number;
  status: "issued" | "superseded" | "cancelled"; statutory: boolean; gst_effective: boolean; document_date: string;
  reporting_period: string | null; sale_id: number | null; dealer_transaction_id: number | null; purchase_id: number | null;
  source_ref: string; party_type: string; party_name: string; party_gstin: string; place_of_supply: string; supply: string | null;
  taxable: string; cgst: string; sgst: string; igst: string; total: string; reason: string; cancel_reason: string;
  address_missing: boolean; to_send: boolean; sent_at: string | null; created_at: string;
  grams: string | null; rate_per_gram: string | null; purity: string; payout: string;
  links: { relation: string; no: string; date: string | null }[];
}
export interface PaperLine {
  serial: number; description: string; hsn: string; unit: string; quantity: string; pcs: number; gross: string | null;
  net: string | null; purity: string | null; taxable: string; cgst: string; sgst: string; igst: string; total: string;
}
/** What is printed on every tax document except a bill's own invoice, exactly as saved when it was issued. */
export interface Paper {
  title: string; doc_type: TaxDocument["doc_type"]; doc_no: string; revision_no: number; document_date: string;
  transaction_date: string; source_ref: string; supply_date: string | null; seller: Invoice["seller"];
  party: { name: string; code: string; mobile: string; address: string; state: string; gstin: string; type: string };
  address_missing: boolean; place_of_supply: string; supply: string | null; delivery_address: string; reverse_charge: boolean;
  gst_effective: boolean; tax_rate: string; originals: { relation: string; no: string; date: string | null }[];
  lines: PaperLine[]; taxable: string; cgst: string; sgst: string; igst: string; round_off: string; total: string; reason: string;
  settles?: string[]; supplier_invoice_no?: string; supplier_invoice_date?: string;
  set_off?: string; paid_out?: string; payout_mode?: string; kept_as_credit?: string; rate_per_gram?: string; note?: string;
}
export interface DocumentPrint {
  document: TaxDocument; invoice: Invoice | null; paper: Paper | null; settings: PrintSettings; settings_version: number;
  has_logo: boolean; has_heading_artwork: boolean; has_watermark: boolean;
  details: { party_address: string; state: string; reason: string; created_at: string; created_by_name: string }[];
}

/** Whether the GST register runs on ``on`` (default today). Any signed-in user. */
export const useRegisterState = (on?: string) => useQuery({
  queryKey: ["gst", "state", on ?? "today"], queryFn: () => get<RegisterState>("/gst/state", on ? { on } : {}), staleTime: 60_000,
});
/** The State of a buyer and whether the address is recorded (the tax type of a new bill follows it). */
export const useBuyerState = (type: "customer" | "dealer", id: number | null | undefined, enabled: boolean) => useQuery({
  queryKey: ["gst", "buyer", type, id], enabled: enabled && Boolean(id), staleTime: 0,
  queryFn: () => get<{ state_code: string; address_missing: boolean }>("/gst/buyer", { party_type: type, party_id: id }),
});
export const useGstOptions = () => useQuery({ queryKey: ["gst", "options"], queryFn: () => get<GstOption[]>("/gst/options") });
export const useSetOption = () => useGstChange((body: Body) => api.post("/gst/options", body));

export const useSaleDocuments = (saleId: number) => useQuery({
  queryKey: ["gst", "sale-documents", saleId], queryFn: () => get<TaxDocument[]>(`/sales/${saleId}/documents`), enabled: saleId > 0,
});
export const useDocumentPrint = (id: number) => useQuery({
  queryKey: ["gst", "document", id], queryFn: () => get<DocumentPrint>(`/gst/documents/${id}`), enabled: id > 0, staleTime: 0,
});
/** An image printed on a saved document: its own copy, never today's settings. */
export const useDocumentFile = (id: number | null | undefined, kind: "logo" | "heading" | "watermark", present: boolean) => useQuery({
  queryKey: ["gst-document-file", id, kind], enabled: Boolean(id) && present, staleTime: Infinity,
  queryFn: async () => URL.createObjectURL((await api.get<Blob>(`/gst/documents/${id}/files/${kind}`, { responseType: "blob" })).data),
});
export const useMarkSent = () => useGstChange((id: number) => api.post(`/gst/documents/${id}/sent`));
export const useAddAddress = () => useGstChange(({ id, body }: { id: number; body: Body }) => api.post(`/gst/documents/${id}/address`, body));

export interface CorrectionPreview { documents: PlannedDocument[]; warnings: string[]; cgst: string; sgst: string; igst: string; bill_total: string }
export const useCorrectPreview = (saleId: number, body: Body | null) => useQuery({
  queryKey: ["gst", "correct-preview", saleId, body], enabled: body != null, retry: false, placeholderData: (prev?: CorrectionPreview) => prev,
  queryFn: async () => (await api.post<CorrectionPreview>(`/sales/${saleId}/correct-preview`, body)).data,
});
