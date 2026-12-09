/**
 * Filter panel helpers shared by the list screens (ERP-DEV-012). Pure functions, unit-tested.
 *
 * Filtering itself is done by the backend over all records (AND across fields,
 * case-insensitive "contains" for text, whole-day To date); these helpers only prepare the
 * request and check what the user typed before it is sent.
 */

export type FilterValue = string | number | boolean | null | undefined;

/** Request parameters: trimmed, with empty values left out (an empty field filters nothing). */
export function filterParams(filters: Record<string, FilterValue>): Record<string, string | number | boolean> {
  const out: Record<string, string | number | boolean> = {};
  for (const [k, v] of Object.entries(filters)) {
    if (v === null || v === undefined) continue;
    if (typeof v === "string") {
      const t = v.trim();
      if (t !== "") out[k] = t;
    } else {
      out[k] = v;
    }
  }
  return out;
}

/** Trims every text field (so "  abc " and "abc" are the same applied filter). */
export function trimFilters<F extends object>(filters: F): F {
  const out = { ...filters } as Record<string, unknown>;
  for (const [k, v] of Object.entries(out)) if (typeof v === "string") out[k] = v.trim();
  return out as F;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** A refusal message for a From/To pair (ISO dates), or null when it is fine or incomplete. */
export function dateRangeError(from: string | null | undefined, to: string | null | undefined): string | null {
  for (const [label, v] of [["From date", from], ["To date", to]] as const) {
    if (v && !ISO_DATE.test(v)) return `${label} is not a valid date.`;
  }
  if (from && to && from > to) return "From date must be on or before To date.";
  return null;
}
