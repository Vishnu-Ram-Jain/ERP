import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { downloadProtectedFile } from "@/core/protectedFiles";
import type { NumberBody } from "./numberRules";
import type { PdfPrinter } from "./pdfCheckRules";

const KEY = "whatsapp";

/** One backend .env value: secrets show only whether they are set (the server never sends them). */
export interface ConfigItem { name: string; secret: boolean; required: boolean; set: boolean; value: string | null }
export interface Configuration {
  items: ConfigItem[]; configured: boolean; webhook_configured: boolean; pdf_retention_days: number;
  worker_enabled: boolean; webhook_path: string;
}
export interface SettingsState {
  version: number; enabled: boolean; webhooks_enabled: boolean; active: boolean; webhooks_active: boolean;
  last_test_at: string | null; last_test_ok: boolean | null; last_test_detail: string; last_webhook_at: string | null;
}
export interface WhatsAppSettings { configuration: Configuration; state: SettingsState; pdf_printer: PdfPrinter }
export interface TestResult { ok: boolean; checks: { name: string; ok: boolean; detail: string }[]; state: SettingsState }
export interface WhatsAppStatus { active: boolean; delivery_status: boolean }

/** Whether WhatsApp actions are shown at all (every signed-in user may ask). */
export const useWhatsAppStatus = () => useQuery({
  queryKey: [KEY, "status"], staleTime: 60_000,
  queryFn: async () => (await api.get<WhatsAppStatus>("/whatsapp/status")).data,
});

export const useWhatsAppSettings = () => useQuery({
  queryKey: [KEY, "settings"], queryFn: async () => (await api.get<WhatsAppSettings>("/whatsapp/settings")).data,
});

export const useSaveWhatsAppSettings = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { base_version: number; enabled: boolean; webhooks_enabled: boolean }) =>
      (await api.put<WhatsAppSettings>("/whatsapp/settings", v)).data,
    onSuccess: (data) => { qc.setQueryData([KEY, "settings"], data); qc.invalidateQueries({ queryKey: [KEY, "status"] }); },
  });
};

/** Reads the business number and the template from Meta. Sends no message. */
export const useTestWhatsApp = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => (await api.post<TestResult>("/whatsapp/settings/test")).data,
    onSuccess: () => qc.invalidateQueries({ queryKey: [KEY, "settings"] }),
  });
};

/** Prints a sample invoice (no real bill) to a PDF with this API's PDF printer. Sends nothing, keeps nothing. */
export const useCheckPdfPrinter = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => (await api.post<PdfPrinter>("/whatsapp/settings/pdf-check")).data,
    onSuccess: (pdf_printer) => qc.setQueryData<WhatsAppSettings>([KEY, "settings"],
      (old) => (old ? { ...old, pdf_printer } : old)),
  });
};

// ------------------------------------------------------------------ customers' WhatsApp numbers (phase 2)
export interface NumberRow {
  id: number; number: string | null; display: string; no_whatsapp: boolean; source: string; is_current: boolean;
  set_by_name: string; set_at: string; source_sale_id: number | null; ended_by_name: string; ended_at: string | null;
  end_reason: string;
}
export interface CustomerNumber {
  customer_id: number; customer_name: string; current: NumberRow | null;
  suggestion: { number: string | null; display: string; source: "registered_mobile" } | null;
  history: NumberRow[]; can_change: boolean; can_record_first: boolean;
}

const numberKey = (customerId: number) => [KEY, "customer-number", customerId];

export const useCustomerNumber = (customerId: number, enabled = true) => useQuery({
  queryKey: numberKey(customerId), enabled: enabled && customerId > 0,
  queryFn: async () => (await api.get<CustomerNumber>(`/whatsapp/customers/${customerId}/number`)).data,
});

export const saveCustomerNumber = async (customerId: number, body: NumberBody) =>
  (await api.post<CustomerNumber>(`/whatsapp/customers/${customerId}/number`, body)).data;

export const useChangeCustomerNumber = (customerId: number) => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: NumberBody) => saveCustomerNumber(customerId, body),
    onSuccess: (data) => qc.setQueryData(numberKey(customerId), data),
    onError: () => qc.invalidateQueries({ queryKey: numberKey(customerId) }),
  });
};

// ------------------------------------------------------------------ sending invoices and the history (phase 5)
export interface SentDocument {
  id: number; revision_no: number; is_revised: boolean; file_name: string; size_bytes: number; page_count: number;
  created_at: string; file_expires_at: string; file_available: boolean;
}
export interface Attempt {
  id: number; sale_id: number; bill_no: string; customer_id: number; customer_name: string; recipient: string;
  recipient_source: string; number_saved: boolean; kind: "send" | "retry" | "resend"; retry_of_id: number | null;
  acknowledged_uncertain: boolean; status: string; failure_stage: string; error_code: string; error_title: string;
  auto_attempts: number; next_attempt_at: string | null; requested_by_name: string; requested_at: string;
  accepted_at: string | null; sent_at: string | null; delivered_at: string | null; read_at: string | null;
  failed_at: string | null; document: SentDocument | null;
}
export interface Suggestion { number: string | null; display: string; source: "stored_whatsapp" | "registered_mobile" }
export interface SaleWhatsApp {
  sale_id: number; bill_no: string; bill_date: string; customer_id: number | null; customer_name: string;
  eligible: boolean; reason: string | null; delivery_status: boolean; suggestion: Suggestion | null; no_whatsapp: boolean;
  can_send: boolean; can_resend: boolean; can_save_number: boolean; accepted: boolean; changed_since_sent: boolean;
  in_flight: Attempt | null; attempts: Attempt[];
}
export interface SendBody {
  recipient: string; kind: "send" | "retry" | "resend"; retry_of_id: number | null; save_number: boolean;
  acknowledge_uncertain: boolean;
}

const saleKey = (saleId: number) => [KEY, "sale", saleId];

export const useSaleWhatsApp = (saleId: number, enabled = true) => useQuery({
  queryKey: saleKey(saleId), enabled: enabled && saleId > 0, retry: false,
  refetchInterval: (q) => (q.state.data?.in_flight ? 5000 : false),     // the bill's tag follows a send under way
  queryFn: async () => (await api.get<SaleWhatsApp>(`/whatsapp/sales/${saleId}`)).data,
});

/** One attempt, polled every 2 s while it is on its way (the dialog stops polling when it closes). */
export const useAttempt = (id: number | null, inFlight: (a: Attempt) => boolean) => useQuery({
  queryKey: [KEY, "attempt", id], enabled: !!id,
  queryFn: async () => (await api.get<Attempt>(`/whatsapp/messages/${id}`)).data,
  refetchInterval: (q) => (q.state.data && !inFlight(q.state.data) ? false : 2000),
});

export const useSendInvoice = (saleId: number) => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ body, key }: { body: SendBody; key: string }) =>
      (await api.post<Attempt>(`/whatsapp/sales/${saleId}/send`, body, { headers: { "Idempotency-Key": key } })).data,
    onSettled: (data) => {
      qc.invalidateQueries({ queryKey: saleKey(saleId) });
      if (data) qc.invalidateQueries({ queryKey: [KEY, "customer-number", data.customer_id] });
    },
  });
};

export interface HistoryParams {
  date_from: string; date_to: string; status?: string; search?: string; page?: number; page_size?: number;
  sort_by?: string; sort_dir?: "asc" | "desc";
}
export interface HistoryList {
  items: Attempt[]; total: number; page: number; page_size: number;
  accepted: number; failed: number; uncertain: number; in_progress: number;
}
const clean = (p: object) => Object.fromEntries(Object.entries(p).filter(([, v]) => v !== undefined && v !== ""));

export const whatsAppHistory = async (params: HistoryParams) =>
  (await api.get<HistoryList>("/whatsapp/messages", { params: clean(params) })).data;

/** Keyed under "report" as the Reports pages are, so their Refresh button reads it again. */
export const useWhatsAppHistory = (params: HistoryParams, enabled = true) => useQuery({
  queryKey: ["report", KEY, "history", params], queryFn: () => whatsAppHistory(params), enabled, retry: false,
  placeholderData: keepPreviousData,
});

/** The exact PDF an attempt sent. A refusal (410 after the retention period) comes back as a Blob: read its message. */
export async function downloadSentPdf(attempt: Attempt): Promise<void> {
  try {
    await downloadProtectedFile(`/whatsapp/messages/${attempt.id}/pdf`, attempt.document?.file_name ?? "Invoice.pdf");
  } catch (e) {
    const data = (e as { response?: { data?: unknown } }).response?.data;
    if (data instanceof Blob) {
      let msg = "";
      try { msg = (JSON.parse(await data.text()) as { message?: string }).message ?? ""; } catch { /* not JSON */ }
      if (msg) throw new Error(msg);
    }
    throw e;
  }
}
