/**
 * List screen state kept while the user opens a record and comes back (ERP-DEV-012/013):
 * applied filters, search, sort, page, page size and hidden columns. Stored per screen in
 * sessionStorage (this browser tab only; cleared when the tab closes). Never holds secrets.
 */
import { useCallback, useEffect, useRef, useState } from "react";

/** Page sizes the list screens offer (ERP-DEV-015); the first is the default. */
export const PAGE_SIZES = [50, 200, 500, 1000, 2000] as const;
export const DEFAULT_PAGE_SIZE = PAGE_SIZES[0];

export interface ListQuery {
  page: number;
  pageSize: number;
  sortBy?: string;
  sortDir?: "asc" | "desc";
}

export interface ListState<F> {
  query: ListQuery;
  search: string;
  filters: F;
  hidden: string[];
  filtersOpen: boolean;
}

export interface KeyValueStore {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

const PREFIX = "silvix.list.";

/** A stored state, checked field by field; anything missing or invalid falls back to `initial`. */
export function loadListState<F>(store: KeyValueStore | null, key: string, initial: ListState<F>): ListState<F> {
  if (!store) return initial;
  let raw: unknown;
  try {
    raw = JSON.parse(store.getItem(PREFIX + key) ?? "null");
  } catch {
    return initial;
  }
  if (!raw || typeof raw !== "object") return initial;
  const s = raw as Partial<ListState<F>>;
  const q = (s.query ?? {}) as Partial<ListQuery>;
  const pageSize = (PAGE_SIZES as readonly number[]).includes(Number(q.pageSize)) ? Number(q.pageSize) : initial.query.pageSize;
  return {
    query: {
      page: Number.isInteger(q.page) && (q.page as number) >= 1 ? (q.page as number) : 1,
      pageSize,
      sortBy: typeof q.sortBy === "string" ? q.sortBy : initial.query.sortBy,
      sortDir: q.sortDir === "asc" || q.sortDir === "desc" ? q.sortDir : initial.query.sortDir,
    },
    search: typeof s.search === "string" ? s.search : initial.search,
    // Only the screen's current filter fields: a field a screen no longer has (e.g. a name
    // filter replaced by a searchable id filter) is dropped, never sent or counted.
    filters: s.filters && typeof s.filters === "object"
      ? Object.fromEntries(Object.entries(initial.filters as object).map(([k, v]) =>
        [k, k in (s.filters as object) ? (s.filters as Record<string, unknown>)[k] : v])) as F
      : initial.filters,
    hidden: Array.isArray(s.hidden) ? s.hidden.filter((x): x is string => typeof x === "string") : initial.hidden,
    filtersOpen: typeof s.filtersOpen === "boolean" ? s.filtersOpen : initial.filtersOpen,
  };
}

export function saveListState<F>(store: KeyValueStore | null, key: string, state: ListState<F>): void {
  try {
    store?.setItem(PREFIX + key, JSON.stringify(state));
  } catch {
    /* storage full or disabled: the list still works, it just is not remembered */
  }
}

/** Filters that hold a value (for "n filters applied" and the empty-result message). */
export function activeFilterCount(filters: object): number {
  return Object.values(filters).filter((v) => v !== undefined && v !== null && v !== "" &&
    !(Array.isArray(v) && v.length === 0)).length;
}

function sessionStore(): KeyValueStore | null {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

/** The list state of one screen, remembered for this browser tab. */
export function useListState<F extends object>(key: string, initial: ListState<F>) {
  const initialRef = useRef(initial);
  const [state, setState] = useState<ListState<F>>(() => loadListState(sessionStore(), key, initial));
  useEffect(() => { saveListState(sessionStore(), key, state); }, [key, state]);

  const setQuery = useCallback((q: ListQuery | ((q: ListQuery) => ListQuery)) =>
    setState((s) => ({ ...s, query: typeof q === "function" ? q(s.query) : q })), []);
  const setSearch = useCallback((search: string) =>
    setState((s) => ({ ...s, search, query: { ...s.query, page: 1 } })), []);
  /** Applying or clearing filters always goes back to page 1. */
  const applyFilters = useCallback((filters: F) =>
    setState((s) => ({ ...s, filters, query: { ...s.query, page: 1 } })), []);
  const resetFilters = useCallback(() =>
    setState((s) => ({ ...s, filters: initialRef.current.filters, search: "", query: { ...s.query, page: 1 } })), []);
  const setHidden = useCallback((hidden: string[]) => setState((s) => ({ ...s, hidden })), []);
  const setFiltersOpen = useCallback((filtersOpen: boolean) => setState((s) => ({ ...s, filtersOpen })), []);

  return { ...state, setQuery, setSearch, applyFilters, resetFilters, setHidden, setFiltersOpen };
}
