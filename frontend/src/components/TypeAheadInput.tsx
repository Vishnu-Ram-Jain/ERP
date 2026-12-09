import { AutoComplete, Spin } from "antd";
import { useQuery } from "@tanstack/react-query";
import { useDebouncedValue } from "@/core/useDebouncedValue";
import { typeAheadQuery, type Suggestion } from "@/core/typeAhead";

/**
 * A text field that offers up to 10 matching records once 5 characters are typed
 * (Phase 3, item 8). Typing still works as before: the list screen's Search and Reset are
 * unchanged, and nothing is picked automatically (no first option pre-selected).
 *
 * Requests are debounced; the query key holds the searched text, so an older, slower answer
 * never replaces the current one. Keyboard (arrows, Enter) and mouse both pick a suggestion.
 */
export function TypeAheadInput({
  value, onChange, onPick, fetchSuggestions, queryKey, placeholder, disabled,
}: {
  value: string;
  onChange: (v: string) => void;
  /** Called after a suggestion fills the field (e.g. load the purchase). */
  onPick?: (v: string) => void;
  fetchSuggestions: (q: string, signal: AbortSignal) => Promise<Suggestion[]>;
  /** Distinguishes the suggestion lists of different fields (and their extra filters). */
  queryKey: unknown[];
  placeholder?: string;
  disabled?: boolean;
}) {
  const q = typeAheadQuery(useDebouncedValue(value, 300));
  const current = typeAheadQuery(value) === q;   // the answer shown belongs to what is typed
  const { data, isFetching } = useQuery({
    queryKey: ["type-ahead", ...queryKey, q],
    queryFn: ({ signal }) => fetchSuggestions(q!, signal),
    enabled: q !== null && !disabled,
    staleTime: 30_000,
  });
  const options = q !== null && current ? (data ?? []).map((s) => ({ value: s.value, label: s.label })) : [];
  const waiting = typeAheadQuery(value) !== null && (!current || isFetching);
  return (
    <AutoComplete
      style={{ width: "100%" }}
      value={value}
      options={options}
      disabled={disabled}
      allowClear
      placeholder={placeholder}
      defaultActiveFirstOption={false}
      filterOption={false}
      onChange={(v) => onChange(v ?? "")}
      onSelect={(v: string) => { onChange(v); onPick?.(v); }}
      notFoundContent={
        typeAheadQuery(value) === null ? null
          : waiting ? <Spin size="small" />
          : "No matches"
      }
    />
  );
}
