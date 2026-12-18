/**
 * Tag Printing (P5) API hooks over the P3 / P4 / P4a endpoints and the P5 physical readiness
 * endpoint. Request and response shapes are exactly the server's (see ./types.ts).
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { api } from "@/core/api";
import type { Page, PreviewOut, ReadinessOut, TagPrintConfig, TagPrintConfigOut, VersionSummary } from "./types";

export const TAG_PRINT_CONFIG_KEY = ["tag-print", "config"] as const;
export const TAG_PRINT_READINESS_KEY = ["tag-print", "readiness"] as const;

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
  return useMutation({
    mutationFn: async (body: { base_version: number; config: TagPrintConfig }) =>
      (await api.put<TagPrintConfigOut>("/tag-print/config", body)).data,
    onSuccess: (data) => {
      qc.setQueryData(TAG_PRINT_CONFIG_KEY, data);
      qc.invalidateQueries({ queryKey: ["tag-print", "versions"] });
      qc.invalidateQueries({ queryKey: ["tag-print", "layout"] });
      qc.invalidateQueries({ queryKey: TAG_PRINT_READINESS_KEY });
    },
  });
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
