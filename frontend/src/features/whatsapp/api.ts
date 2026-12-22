import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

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
