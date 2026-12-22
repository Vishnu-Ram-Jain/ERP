import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import type { NumberBody } from "./numberRules";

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
export interface WhatsAppSettings { configuration: Configuration; state: SettingsState }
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
