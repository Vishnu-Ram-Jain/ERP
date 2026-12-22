/**
 * Searchable Dealer and Customer / Dealer filters (owner 2026-12-22, item 13). They search the
 * server as the user types (so every record is reachable, not only the first page) and hold the
 * record's id, never its name; the list filters by that id. They use the filter-options endpoints
 * (id, name and code only), open to the users of those screens without the dealer or customer
 * module's own read permission (owner's final review 2026-12-22).
 */
import { useMemo, useState } from "react";
import { Select, Tag } from "antd";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/core/api";

type Opt = { id: number; name: string; extra: string };
const fetchOptions = async (kind: "dealer" | "customer", params: { search?: string; id?: number }): Promise<Opt[]> =>
  (await api.get<Opt[]>(`/${kind}s/filter-options`, { params })).data;

const searchDealers = (term: string) => fetchOptions("dealer", { search: term || undefined });
const searchCustomers = (term: string) => fetchOptions("customer", { search: term || undefined });

/** The chosen record's own name when it is not among the search results (e.g. after a reload). */
function useChosen(kind: "dealer" | "customer" | null, id: number | null) {
  return useQuery({
    queryKey: ["filter-chosen", kind, id],
    queryFn: async () => (await fetchOptions(kind!, { id: id! }))[0] ?? null,
    enabled: Boolean(kind && id),
    staleTime: 300_000,
  }).data;
}

const label = (o: Opt) => (o.extra ? `${o.name} · ${o.extra}` : o.name);

/** Dealer filter: the value is the dealer's id (null = all dealers). */
export function DealerFilterSelect({ value, onChange }: { value: number | null; onChange: (id: number | null) => void }) {
  const [term, setTerm] = useState("");
  const { data, isFetching } = useQuery({
    queryKey: ["dealer-filter", term], queryFn: () => searchDealers(term), staleTime: 30_000,
  });
  const chosen = useChosen(value ? "dealer" : null, value);
  const options = useMemo(() => {
    const list = [...(data ?? [])];
    if (chosen && !list.some((o) => o.id === chosen.id)) list.unshift(chosen);
    return list.map((o) => ({ value: o.id, label: label(o) }));
  }, [data, chosen]);
  return (
    <Select showSearch allowClear filterOption={false} style={{ width: "100%" }} placeholder="All dealers"
      loading={isFetching} value={value ?? undefined} onSearch={setTerm} options={options}
      onChange={(v) => { onChange(v ?? null); setTerm(""); }}
      notFoundContent={isFetching ? "Searching…" : "No dealer found"} />
  );
}

/** "customer:12" / "dealer:3" (or "" for everyone) — one filter value for either kind of party. */
export function parseParty(v: string): { kind: "customer" | "dealer"; id: number } | null {
  const m = /^(customer|dealer):(\d+)$/.exec(v ?? "");
  return m ? { kind: m[1] as "customer" | "dealer", id: Number(m[2]) } : null;
}

/** Customer / Dealer filter: both kinds in one search, each option marked with its kind. */
export function PartyFilterSelect({ value, onChange, kinds = ["customer", "dealer"] }: {
  value: string;
  onChange: (v: string) => void;
  kinds?: ("customer" | "dealer")[];
}) {
  const [term, setTerm] = useState("");
  const wantC = kinds.includes("customer");
  const wantD = kinds.includes("dealer");
  const { data, isFetching } = useQuery({
    queryKey: ["party-filter", term, wantC, wantD],
    queryFn: async () => {
      const [cs, ds] = await Promise.all([wantC ? searchCustomers(term) : [], wantD ? searchDealers(term) : []]);
      return { cs, ds };
    },
    staleTime: 30_000,
  });
  const p = parseParty(value);
  const chosen = useChosen(p?.kind ?? null, p?.id ?? null);
  const options = useMemo(() => {
    const cs = [...(data?.cs ?? [])];
    const ds = [...(data?.ds ?? [])];
    if (chosen && p) {
      const list = p.kind === "customer" ? cs : ds;
      if (!list.some((o) => o.id === chosen.id)) list.unshift(chosen);
    }
    const opt = (kind: string, o: Opt) => ({
      value: `${kind}:${o.id}`,
      label: <span><Tag color={kind === "customer" ? "blue" : "gold"} style={{ marginRight: 6 }}>{kind === "customer" ? "Customer" : "Dealer"}</Tag>{label(o)}</span>,
    });
    return [
      ...(wantC && cs.length ? [{ label: "Customers", options: cs.map((o) => opt("customer", o)) }] : []),
      ...(wantD && ds.length ? [{ label: "Dealers", options: ds.map((o) => opt("dealer", o)) }] : []),
    ];
  }, [data, chosen, p?.kind, wantC, wantD]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Select showSearch allowClear filterOption={false} style={{ width: "100%" }} placeholder="All"
      loading={isFetching} value={value || undefined} onSearch={setTerm} options={options}
      onChange={(v) => { onChange(v ?? ""); setTerm(""); }}
      notFoundContent={isFetching ? "Searching…" : "No match"} />
  );
}
