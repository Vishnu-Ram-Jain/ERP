/**
 * Tag Printing (P5) API hooks over the P3 / P4 / P4a endpoints and the P5 physical readiness
 * endpoint. Request and response shapes are exactly the server's (see ./types.ts).
 */
import { useMutation, useQuery, useQueryClient, type UseMutationResult } from "@tanstack/react-query";
import axios from "axios";
import { api } from "@/core/api";
import { connectionIsPrivate, OWNER_PASSPHRASE_HEADER } from "./physicalForms.ts";
import type { PhysicalHistory, PilotLabel } from "./p6Form.ts";
import type { OpenRequest, OutcomeBody } from "./openRequests.ts";
import { CLIENT_RENDERER_VERSION, ENV_HEADER, printEnvHeader, RENDERER_HEADER } from "./printFlow.ts";
import type { RequestStatus } from "./sentRequest.ts";
import type { Page, PositionsOut, PreviewOut, PrintRequestOut, ReadinessOut, TagPrintConfig, TagPrintConfigOut, VersionSummary } from "./types";

export const TAG_PRINT_CONFIG_KEY = ["tag-print", "config"] as const;
export const TAG_PRINT_READINESS_KEY = ["tag-print", "readiness"] as const;

/** The owner passphrase travels in a header, so it can never be part of a stored or echoed body. */
export function ownerHeaders(passphrase?: string) {
  if (passphrase && !connectionIsPrivate()) throw new Error("The owner passphrase is not sent over a connection that is not secure.");
  return passphrase ? { headers: { [OWNER_PASSPHRASE_HEADER]: passphrase } } : undefined;
}

/** Forgets a mutation as soon as it is answered, so the passphrase in its variables does not stay in memory. */
function forgetful<D, V>(m: UseMutationResult<D, Error, V>): Pick<UseMutationResult<D, Error, V>, "isPending"> & { mutateAsync: (v: V) => Promise<D> } {
  return { isPending: m.isPending, mutateAsync: async (v) => { try { return await m.mutateAsync(v); } finally { m.reset(); } } };
}

/** The numbered positions an unsaved configuration would have (saves nothing). */
export async function draftPositions(config: TagPrintConfig): Promise<PositionsOut> {
  return (await api.post<PositionsOut>("/tag-print/config/positions", { config })).data;
}

export function useTagPrintConfig(enabled = true) {
  return useQuery({
    queryKey: TAG_PRINT_CONFIG_KEY,
    queryFn: async () => (await api.get<TagPrintConfigOut>("/tag-print/config")).data,
    enabled,
    // The editor holds its own copy; a background refetch must never replace unsaved edits.
    refetchOnWindowFocus: false,
  });
}

export function useSaveTagPrintConfig() {
  const qc = useQueryClient();
  return forgetful(useMutation({
    mutationFn: async ({ ownerPassphrase, ...body }: { base_version: number; config: TagPrintConfig; ownerPassphrase?: string }) =>
      (await api.put<TagPrintConfigOut>("/tag-print/config", body, ownerHeaders(ownerPassphrase))).data,
    gcTime: 0,                                  // the passphrase must not stay in the mutation cache
    onSuccess: (data) => {
      qc.setQueryData(TAG_PRINT_CONFIG_KEY, data);
      qc.invalidateQueries({ queryKey: ["tag-print", "versions"] });
      qc.invalidateQueries({ queryKey: ["tag-print", "layout"] });
      qc.invalidateQueries({ queryKey: TAG_PRINT_READINESS_KEY });
    },
  }));
}

/** P5: the physical readiness the server derives for the saved version (read-only). */
export function useTagPrintReadiness(enabled = true) {
  return useQuery({
    queryKey: TAG_PRINT_READINESS_KEY,
    queryFn: async () => (await api.get<ReadinessOut>("/tag-print/physical/readiness")).data,
    enabled,
    refetchOnWindowFocus: false,
  });
}

/** P0 and every P6 record, newest first. */
export function usePhysicalHistory() {
  return useQuery({
    queryKey: ["tag-print", "physical-history"],
    queryFn: async () => (await api.get<PhysicalHistory>("/tag-print/physical/history")).data,
    refetchOnWindowFocus: false,
  });
}

/** The newest TEST ONLY requests: a P6 test run names the ones that were printed for it. */
export function useTestRequests() {
  return useQuery({
    queryKey: ["tag-print", "test-requests"],
    queryFn: async () => (await api.get<Page<{ request_id: number; requested_at: string; config_version: number }>>(
      "/tag-print/requests", { params: { kind: "test", page_size: 100 } })).data,
    staleTime: 0,
  });
}

export function usePilotLabels(acceptanceId: number) {
  return useQuery({
    queryKey: ["tag-print", "pilot-labels", acceptanceId],
    queryFn: async () => (await api.get<{ labels: PilotLabel[] }>(`/tag-print/physical/acceptances/${acceptanceId}/pilot-labels`)).data,
    staleTime: 0,
  });
}

/** Records one physical decision (`POST /tag-print/physical/...`). The page reads everything again afterwards, also
 *  after a refusal: the answer may be about a state this page has not seen yet. */
export function usePhysicalAction<T = unknown>() {
  const qc = useQueryClient();
  return forgetful(useMutation({
    mutationFn: async ({ path, body, ownerPassphrase }: { path: string; body: unknown; ownerPassphrase?: string }) =>
      (await api.post<T>(`/tag-print/physical/${path}`, body, ownerHeaders(ownerPassphrase))).data,
    gcTime: 0,                                  // the passphrase must not stay in the mutation cache
    onSettled: () => {
      qc.invalidateQueries({ queryKey: TAG_PRINT_READINESS_KEY });
      qc.invalidateQueries({ queryKey: ["tag-print", "physical-history"] });
    },
  }));
}

export function useTagPrintVersions(page: number, pageSize: number, enabled = true) {
  return useQuery({
    queryKey: ["tag-print", "versions", page, pageSize],
    queryFn: async () =>
      (await api.get<Page<VersionSummary>>("/tag-print/config/versions", { params: { page, page_size: pageSize } })).data,
    enabled,
  });
}

/** Read-only item preview (P4a; needs tag_print_settings:manage AND inventory:read). */
export async function fetchItemPreview(tagNumber: string): Promise<PreviewOut> {
  return (await api.get<PreviewOut>("/tag-print/preview", { params: { tag_number: tagNumber } })).data;
}

/** Whether the signed-in user's earlier print request with this key was recorded (read-only). */
export async function fetchRequestStatus(key: string): Promise<RequestStatus> {
  return (await api.get<RequestStatus>("/tag-print/requests/status", { headers: { "Idempotency-Key": key } })).data;
}

/** The renderer and browser signals every print call carries. */
export const printHeaders = () => ({
  [RENDERER_HEADER]: String(CLIENT_RENDERER_VERSION), [ENV_HEADER]: printEnvHeader(navigator as never),
});

export const OPEN_REQUESTS_KEY = ["tag-print-open-requests"] as const;

/** Every print request whose outcome is not known, whoever made it and on whatever computer. */
export function useOpenRequests() {
  return useQuery({
    queryKey: OPEN_REQUESTS_KEY,
    queryFn: async () => (await api.get<{ items: OpenRequest[] }>("/tag-print/requests/unresolved")).data.items,
    staleTime: 0, refetchOnWindowFocus: true, refetchInterval: 30_000,
  });
}

/** The labels of the user's own request whose print dialog never opened. */
export async function resumeRequest(id: number): Promise<PrintRequestOut> {
  return (await api.post<PrintRequestOut>(`/tag-print/requests/${id}/resume`, {}, { headers: printHeaders() })).data;
}

/** Must succeed BEFORE the print dialog opens; the server records it once per request, ever. */
export async function recordHandover(id: number, pageToken: string): Promise<void> {
  await api.post(`/tag-print/requests/${id}/handover`, { page_token: pageToken }, { headers: printHeaders() });
}

export interface OutcomeAnswer { request_id: number; pilot_ended: boolean; void_labels: { tag_number: string }[] }
export async function reportOutcome(id: number, body: OutcomeBody): Promise<OutcomeAnswer> {
  return (await api.post<OutcomeAnswer>(`/tag-print/requests/${id}/outcome`, body)).data;
}

/** The server's error envelope: `{code, message, details}`. */
export interface ApiErrorBody {
  code?: string;
  message?: string;
  details?: Record<string, unknown> & { field_errors?: Record<string, string> };
}

export function apiError(err: unknown): { status: number | null; body: ApiErrorBody } {
  if (axios.isAxiosError(err)) {
    return { status: err.response?.status ?? null, body: (err.response?.data ?? {}) as ApiErrorBody };
  }
  return { status: null, body: {} };
}
