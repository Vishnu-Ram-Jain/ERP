/**
 * Type-ahead suggestions (Phase 3, item 8). Pure helpers, unit-tested.
 *
 * Suggestions start after 5 characters, match anywhere ignoring case (done by the backend
 * list filters), and show at most 10 matches. Nothing is selected automatically.
 */
export const TYPE_AHEAD_MIN_CHARS = 5;
export const TYPE_AHEAD_LIMIT = 10;

/** The text to search for, or null while fewer than 5 characters are typed. */
export function typeAheadQuery(text: string | null | undefined, min = TYPE_AHEAD_MIN_CHARS): string | null {
  const t = (text ?? "").trim();
  return t.length >= min ? t : null;
}

export interface Suggestion {
  /** What fills the field when the suggestion is picked. */
  value: string;
  /** The line shown in the dropdown. */
  label: string;
}

/**
 * At most ``limit`` suggestions, one per value (the first wins): a dealer or number
 * appearing on several records is offered once.
 */
export function uniqueSuggestions(items: Suggestion[], limit = TYPE_AHEAD_LIMIT): Suggestion[] {
  const seen = new Set<string>();
  const out: Suggestion[] = [];
  for (const s of items) {
    const key = s.value.trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(s);
    if (out.length >= limit) break;
  }
  return out;
}

/** "a, b, c" without the empty parts. */
export function suggestionLabel(...parts: (string | number | null | undefined)[]): string {
  return parts.map((p) => (p === null || p === undefined ? "" : String(p).trim())).filter(Boolean).join(", ");
}
