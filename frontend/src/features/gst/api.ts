import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";
import { forgetShopHeader } from "@/core/printWindow";
import type { Tax } from "@/features/products/api";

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
