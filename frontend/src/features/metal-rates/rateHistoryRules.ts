/**
 * Rate History on the Silver Rate screen (Phase 3, item 2). Pure helpers, unit-tested.
 *
 * The history itself comes from GET /metal-rates/history (one purity, optional From/To,
 * newest first). Nothing here changes or recalculates a stored rate.
 */
import type { ExportColumn } from "../../core/listExport.ts";

export interface PurityOptionSource {
  name: string;
  purities: { id: number; value: string; label: string }[];
}

export interface PurityOption { value: number; label: string }

/** Every configured purity, labelled "<group> <purity>", in the configured order. */
export function purityOptions(groups: PurityOptionSource[]): PurityOption[] {
  return groups.flatMap((g) => g.purities.map((p) => ({ value: p.id, label: `${g.name} ${p.label}` })));
}

/** The 99.9 purity (the entered rate), else the first configured purity, else null. */
export function defaultPurityId(groups: PurityOptionSource[]): number | null {
  const all = groups.flatMap((g) => g.purities);
  return (all.find((p) => Number(p.value) === 99.9) ?? all[0])?.id ?? null;
}

export interface HistoryFilters { date_from: string; date_to: string; purity_id: number | null }

export interface HistoryRow { rate_date: string; rate_per_gram: string }

/** Newest date first (the API already sorts so; kept here so the table never depends on it). */
export function newestFirst<T extends { rate_date: string }>(rows: T[]): T[] {
  return [...rows].sort((a, b) => (a.rate_date < b.rate_date ? 1 : a.rate_date > b.rate_date ? -1 : 0));
}

/** The Excel columns: the table's own columns, as typed cells. */
export const HISTORY_EXPORT_COLUMNS: ExportColumn<HistoryRow>[] = [
  { key: "rate_date", title: "Date", kind: "date", value: (r) => r.rate_date },
  { key: "rate_per_gram", title: "Rate per gram", kind: "money", value: (r) => r.rate_per_gram },
];
