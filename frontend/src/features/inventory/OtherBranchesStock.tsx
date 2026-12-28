/** Stock enquiry (ERP-DEV-099): what the other branches have, found by tag or item. No cost; a piece is sold here only after a
 *  Stock Transfer. */
import { useState } from "react";
import { Tag } from "antd";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { api } from "@/core/api";
import { DEFAULT_PAGE_SIZE, PAGE_SIZES, type ListQuery } from "@/core/listState";

interface OtherPiece {
  id: number; tag_number: string; name: string; category: string; subcategory: string; purity: string; pcs: number;
  gross_wt: string; net_wt: string; branch_name: string; availability: "available" | "reserved" | "in_transit";
}

const STATE = { available: ["Available", "green"], reserved: ["Kept for an order", "orange"], in_transit: ["On the way", "blue"] } as const;
const g = (v: string) => (Number(v) > 0 ? Number(v).toFixed(3) : "—");

export function OtherBranchesStock() {
  const [query, setQuery] = useState<ListQuery>({ page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "branch_name", sortDir: "asc" });
  const [search, setSearch] = useState("");
  const [hidden, setHidden] = useState<string[]>([]);
  const term = search.trim();
  const { data, isFetching } = useQuery({
    queryKey: ["other-branches-stock", term, query], enabled: term.length >= 2, placeholderData: keepPreviousData,
    queryFn: async () => (await api.get<{ items: OtherPiece[]; total: number }>("/inventory/other-branches", { params: {
      search: term, page: query.page, page_size: query.pageSize, sort_by: query.sortBy, sort_dir: query.sortDir } })).data,
  });
  const found = term.length >= 2 ? data : undefined;
  const columns: DataColumn<OtherPiece>[] = [
    { key: "branch_name", title: "Branch", dataIndex: "branch_name", sorter: true },
    { key: "availability", title: "Available", sorter: true, render: (r) => <Tag color={STATE[r.availability][1]}>{STATE[r.availability][0]}</Tag>, exportValue: (r) => STATE[r.availability][0] },
    { key: "tag_number", title: "Tag", dataIndex: "tag_number", sorter: true },
    { key: "name", title: "Item", dataIndex: "name", sorter: true },
    { key: "category", title: "Category", dataIndex: "category", sorter: true },
    { key: "subcategory", title: "Subcategory", dataIndex: "subcategory", sorter: true },
    { key: "purity", title: "Purity", dataIndex: "purity" },
    { key: "pcs", title: "Pieces", dataIndex: "pcs", align: "right", sorter: true },
    { key: "gross_wt", title: "Gross Wt", align: "right", sorter: true, render: (r) => g(r.gross_wt), exportValue: (r) => r.gross_wt },
    { key: "net_wt", title: "Net Wt", align: "right", sorter: true, render: (r) => g(r.net_wt), exportValue: (r) => r.net_wt },
  ];
  return (
    <DataTable<OtherPiece>
      rowKey="id" columns={columns} data={found?.items ?? []} loading={isFetching} total={found?.total ?? 0}
      query={query} onQueryChange={setQuery} search={search} onSearchChange={(v) => { setSearch(v); setQuery((q) => ({ ...q, page: 1 })); }}
      searchPlaceholder="Tag or item"
      emptyText={term.length < 2 ? "Type a tag or an item, at least 2 letters, and press Enter." : "No branch has it."} exportName="other-branches-stock" pageSizes={PAGE_SIZES}
      hiddenColumns={hidden} onHiddenColumnsChange={setHidden} />
  );
}
