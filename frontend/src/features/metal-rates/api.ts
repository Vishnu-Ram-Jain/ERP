import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/core/api";

export interface Purity {
  id: number;
  rate_group_id: number;
  value: string;
  label: string;
  sort_order: number;
}

export interface RateGroup {
  id: number;
  name: string;
  sort_order: number;
  purities: Purity[];
}

export interface DailyRateRow {
  rate_group_id: number;
  group_name: string;
  purity_id: number;
  purity_value: string;
  purity_label: string;
  rate_date: string;
  rate_per_gram: string | null;
  /** True for the 99.9 purity: its rate is the one entered by hand; all others are calculated from it. */
  is_base: boolean;
}

export function useRateGroups() {
  return useQuery({
    queryKey: ["rate-groups"],
    queryFn: async () => (await api.get<RateGroup[]>("/metal-rates/groups")).data,
    staleTime: 5 * 60_000,
  });
}

export function useDailyRates(date: string) {
  return useQuery({
    queryKey: ["daily-rates", date],
    queryFn: async () =>
      (await api.get<DailyRateRow[]>("/metal-rates/daily", { params: { date } }))
        .data,
  });
}

/** Today's rates. Pass ``enabled: false`` for a user without rate access (no request). */
export function useLiveRates({ enabled = true }: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: ["live-rates"],
    queryFn: async () => (await api.get<DailyRateRow[]>("/metal-rates/live")).data,
    staleTime: 60_000,
    enabled,
  });
}

/** The permission codes GET /metal-rates/live accepts (backend READ dependency). */
export const RATE_READ_PERMS = ["metal_rate:read", "metal_rate:manage"];

/** Save the day's single manual rate (99.9 purity, per gram); the backend calculates the rest. */
export function useSetBaseRate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: { rate_date: string; base_rate: string }) =>
      (await api.put<DailyRateRow[]>("/metal-rates/daily", payload)).data,
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ["daily-rates", variables.rate_date] });
      qc.invalidateQueries({ queryKey: ["live-rates"] });
    },
  });
}

/**
 * The rates a base rate would produce, calculated by the backend (nothing is saved).
 * Only runs for a valid, debounced base rate that differs from the saved one.
 */
export function useRatePreview(baseRate: string | null) {
  return useQuery({
    queryKey: ["rate-preview", baseRate],
    queryFn: async ({ signal }) =>
      (await api.post<DailyRateRow[]>("/metal-rates/daily/preview", { base_rate: baseRate }, { signal })).data,
    enabled: baseRate !== null,
    staleTime: 60_000,
    placeholderData: (prev) => prev,
  });
}
