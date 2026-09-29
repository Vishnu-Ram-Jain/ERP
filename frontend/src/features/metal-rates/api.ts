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

export function useLiveRates() {
  return useQuery({
    queryKey: ["live-rates"],
    queryFn: async () => (await api.get<DailyRateRow[]>("/metal-rates/live")).data,
    staleTime: 60_000,
  });
}

export interface SetRateItem {
  purity_id: number;
  rate_per_gram: string;
}

export function useSetDailyRates() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (payload: { rate_date: string; rates: SetRateItem[] }) =>
      (await api.put<DailyRateRow[]>("/metal-rates/daily", payload)).data,
    onSuccess: (_data, variables) => {
      qc.invalidateQueries({ queryKey: ["daily-rates", variables.rate_date] });
      qc.invalidateQueries({ queryKey: ["live-rates"] });
    },
  });
}
