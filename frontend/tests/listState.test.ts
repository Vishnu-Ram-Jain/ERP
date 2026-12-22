/**
 * List screens (ERP-DEV-012/013/015): the remembered list state (src/core/listState.ts) and
 * the filter helpers (src/core/listFilters.ts).
 * Run with: npm test
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_PAGE_SIZE, PAGE_SIZES, activeFilterCount, loadListState, saveListState,
  type KeyValueStore, type ListState,
} from "../src/core/listState.ts";
import { dateRangeError, filterParams, trimFilters } from "../src/core/listFilters.ts";

interface F { name: string; type_id: number | null; status: string }

const INITIAL: ListState<F> = {
  query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "transaction_date", sortDir: "desc" },
  search: "",
  filters: { name: "", type_id: null, status: "" },
  hidden: ["original_receipt_no"],
  filtersOpen: false,
};

function memoryStore(): KeyValueStore & { data: Map<string, string> } {
  const data = new Map<string, string>();
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => { data.set(k, v); } };
}

test("page sizes are 50 (default), 200, 500, 1000 and 2000", () => {
  assert.deepEqual([...PAGE_SIZES], [50, 200, 500, 1000, 2000]);
  assert.equal(DEFAULT_PAGE_SIZE, 50);
});

test("a saved state comes back unchanged (filters, search, sort, page, size, columns)", () => {
  const store = memoryStore();
  const state: ListState<F> = {
    query: { page: 3, pageSize: 500, sortBy: "receipt_no", sortDir: "asc" },
    search: "Y2627",
    filters: { name: "abc", type_id: 4, status: "posted" },
    hidden: ["contact", "metal_rate"],
    filtersOpen: true,
  };
  saveListState(store, "purchases", state);
  assert.deepEqual(loadListState(store, "purchases", INITIAL), state);
  // Each screen has its own entry.
  assert.deepEqual(loadListState(store, "dealers", INITIAL), INITIAL);
});

test("nothing stored, no storage or unreadable JSON gives the initial state", () => {
  assert.deepEqual(loadListState(memoryStore(), "purchases", INITIAL), INITIAL);
  assert.deepEqual(loadListState(null, "purchases", INITIAL), INITIAL);
  const store = memoryStore();
  store.data.set("silvix.list.purchases", "{not json");
  assert.deepEqual(loadListState(store, "purchases", INITIAL), INITIAL);
});

test("invalid stored values fall back field by field", () => {
  const store = memoryStore();
  store.data.set("silvix.list.purchases", JSON.stringify({
    query: { page: -2, pageSize: 250, sortBy: 7, sortDir: "sideways" },
    search: 12,
    filters: { name: "kept" },
    hidden: ["a", 3, "b"],
    filtersOpen: "yes",
  }));
  const s = loadListState(store, "purchases", INITIAL);
  assert.deepEqual(s.query, { page: 1, pageSize: 50, sortBy: "transaction_date", sortDir: "desc" });
  assert.equal(s.search, "");
  // A filter added since the state was saved takes its initial value.
  assert.deepEqual(s.filters, { name: "kept", type_id: null, status: "" });
  assert.deepEqual(s.hidden, ["a", "b"]);
  assert.equal(s.filtersOpen, false);
});

test("a storage that refuses to save does not break the list", () => {
  const store: KeyValueStore = { getItem: () => null, setItem: () => { throw new Error("quota"); } };
  assert.doesNotThrow(() => saveListState(store, "purchases", INITIAL));
});

test("active filters: only those holding a value count", () => {
  assert.equal(activeFilterCount({ name: "", type_id: null, status: "" }), 0);
  assert.equal(activeFilterCount({ name: "a", type_id: 0, status: "", x: undefined, y: [] }), 2);
  assert.equal(activeFilterCount({ chit: true, other: false }), 2);
});

test("filter parameters are trimmed and empty ones left out", () => {
  assert.deepEqual(
    filterParams({ dealer_name: "  ram  ", short_code: "", product_type_id: 3, status: null, x: undefined, contact: "   " }),
    { dealer_name: "ram", product_type_id: 3 },
  );
  assert.deepEqual(filterParams({ chit_only: false, n: 0 }), { chit_only: false, n: 0 });
});

test("applied filters are stored trimmed", () => {
  assert.deepEqual(trimFilters({ name: "  a b ", type_id: 2, status: "" }), { name: "a b", type_id: 2, status: "" });
});

test("date range: From after To is refused; equal dates and open ranges are fine", () => {
  assert.equal(dateRangeError("2026-12-10", "2026-12-09"), "From date must be on or before To date.");
  assert.equal(dateRangeError("2026-12-09", "2026-12-09"), null);
  assert.equal(dateRangeError("2026-04-01", ""), null);
  assert.equal(dateRangeError("", "2026-03-31"), null);
  assert.equal(dateRangeError(undefined, null), null);
  // Year boundary: compared as dates, not as text in DD-MM-YYYY.
  assert.equal(dateRangeError("2025-12-31", "2026-01-01"), null);
  assert.equal(dateRangeError("09-12-2026", ""), "From date is not a valid date.");
});

test("a stored filter the screen no longer has is dropped (owner 2026-12-22)", () => {
  const store = memoryStore();
  store.setItem("silvix.list.t", JSON.stringify({ filters: { name: "x", dealer: "old text" } }));
  const s = loadListState(store, "t", INITIAL);
  assert.deepEqual(s.filters, { name: "x", type_id: null, status: "" });
});
