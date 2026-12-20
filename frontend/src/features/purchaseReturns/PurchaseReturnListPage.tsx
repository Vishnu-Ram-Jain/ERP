import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Dropdown, Input, Segmented, Select, Space, Tag, Typography } from "antd";
import { CloseCircleOutlined, EditOutlined, EyeOutlined, MoreOutlined, PlusOutlined, PrinterOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { suggestDealerContacts } from "@/features/dealers/api";
import { useDealerPicker } from "@/features/dealerTransactions/api";
import { useCategoryOptions, useSubcategoryOptions } from "@/features/products/api";
import {
  EMPTY_RETURN_FILTERS, fetchReturnsPage, useCancelReturn, useReturns, type ReturnFilters, type ReturnRow,
} from "./api";
import { METHOD_LABELS } from "./returnRules";

const wt = (v: string) => Number(v).toFixed(3);
const money = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

const SORT_OPTS = [
  { value: "return_date", label: "Return Date" },
  { value: "return_no", label: "Return ID" },
  { value: "dealer", label: "Dealer" },
];

/** Settled by a Receive: only the remark can change and it cannot be cancelled. */
export const isSettled = (r: { dealer_settled_value: string; dealer_settled_metal: string }) =>
  Number(r.dealer_settled_value) > 0 || Number(r.dealer_settled_metal) > 0;

/** Confirm + reason dialog: a cancellation reverses the return's ledger entries and brings its pieces back. */
export function confirmCancelReturn(
  app: ReturnType<typeof App.useApp>, cancel: ReturnType<typeof useCancelReturn>,
  r: { id: number; return_no: string; version: number }, onDone?: () => void,
) {
  let reason = "";
  app.modal.confirm({
    title: `Cancel Purchase Return ${r.return_no}?`,
    width: 480,
    content: (
      <div>
        <p style={{ marginBottom: 6 }}>
          Its dealer-ledger entries are reversed, its tagged pieces go back into stock and its untagged goods become
          pending again. The note is kept, marked CANCELLED, for history. This cannot be undone.
        </p>
        <Input.TextArea rows={2} placeholder="Reason (required)" onChange={(e) => { reason = e.target.value; }} />
      </div>
    ),
    okText: "Cancel Return", okButtonProps: { danger: true }, cancelText: "Keep",
    onOk: async () => {
      if (reason.trim().length < 5) {
        app.message.error("Enter a reason (min 5 characters).");
        throw new Error("reason required");
      }
      try {
        const out = await cancel.mutateAsync({ id: r.id, version: r.version, reason: reason.trim() });
        app.message.success(`Purchase Return ${out.return_no} cancelled`);
        onDone?.();
      } catch (e) { app.message.error(errorMessage(e)); }
    },
  });
}

export function openPrint(path: string) {
  window.open(path, "_blank", "noopener");
}

export function PurchaseReturnListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const list = useListState<ReturnFilters>("purchase-returns", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "return_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_RETURN_FILTERS,
    hidden: ["contact_number", "ledger", "remark"],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useReturns(listQuery);
  const cancel = useCancelReturn();
  const dealers = useDealerPicker();
  const categories = useCategoryOptions();
  const subcategories = useSubcategoryOptions();
  const [draft, setDraft] = useState<ReturnFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof ReturnFilters>(k: K, v: ReturnFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);

  function applyDraft() {
    if (rangeError) { app.message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }

  const columns: DataColumn<ReturnRow>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const active = row.status === "active";
        const settled = isSettled(row);
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View", onClick: () => navigate(`/purchase-returns/${row.id}`) },
          { key: "print", icon: <PrinterOutlined />, label: "Print", onClick: () => openPrint(`/purchase-returns/${row.id}/print`) },
          ...(active && can("purchase_return:update")
            ? [{ key: "edit", icon: <EditOutlined />, label: settled ? "Edit Remark" : "Edit", onClick: () => navigate(`/purchase-returns/${row.id}/edit`) }] : []),
          ...(active && !settled && can("purchase_return:cancel")
            ? [{ type: "divider" as const }, { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Return", danger: true, onClick: () => confirmCancelReturn(app, cancel, row) }] : []),
        ];
        return <Dropdown menu={{ items }} trigger={["click"]}><Button size="small" type="primary" ghost icon={<MoreOutlined />} /></Dropdown>;
      },
    },
    {
      key: "status", title: "Status", width: 110,
      render: (r) => (r.status === "cancelled" ? <Tag color="red">Cancelled</Tag>
        : isSettled(r) ? <Tag color="blue">Settled</Tag> : <Tag color="green">Active</Tag>),
      exportValue: (r) => (r.status === "cancelled" ? "Cancelled" : isSettled(r) ? "Settled" : "Active"),
    },
    { key: "return_date", title: "Return Date", sorter: true, render: (r) => d(r.return_date), exportValue: (r) => d(r.return_date), excel: { kind: "date", value: (r) => r.return_date } },
    { key: "return_no", title: "Return ID", sorter: true, render: (r) => <Link to={`/purchase-returns/${r.id}`}>{r.return_no}</Link>, exportValue: (r) => r.return_no },
    { key: "dealer", title: "Dealer / S.Code", width: 170, sorter: true, render: (r) => <div><div>{r.dealer_name}</div><div style={{ color: "#94a3b8", fontSize: 12 }}>{r.short_code}</div></div>, exportValue: (r) => `${r.dealer_name} ${r.short_code}` },
    { key: "contact_number", title: "Contact", render: (r) => r.contact_number || "—", exportValue: (r) => r.contact_number },
    { key: "receipt_nos", title: "Purchase ID(s)", render: (r) => r.receipt_nos || "—", exportValue: (r) => r.receipt_nos },
    { key: "method", title: "Method", render: (r) => r.method_label, exportValue: (r) => r.method_label },
    { key: "total_pcs", title: "Pcs", align: "right", render: (r) => r.total_pcs, exportValue: (r) => String(r.total_pcs), excel: { kind: "int" } },
    { key: "gross_wt", title: "Gross Wt (g)", align: "right", render: (r) => wt(r.gross_wt), exportValue: (r) => r.gross_wt, excel: { kind: "weight" } },
    { key: "pure_wt", title: "Pure Wt (g)", align: "right", render: (r) => wt(r.pure_wt), exportValue: (r) => r.pure_wt, excel: { kind: "weight" } },
    { key: "purchase_value", title: "Purchase Value", align: "right", render: (r) => money(r.purchase_value), exportValue: (r) => r.purchase_value, excel: { kind: "money" } },
    { key: "settle_metal", title: "Metal Debited (g)", align: "right", render: (r) => wt(r.settle_metal), exportValue: (r) => r.settle_metal, excel: { kind: "weight" } },
    { key: "settle_amount", title: "Amount Debited", align: "right", render: (r) => money(r.settle_amount), exportValue: (r) => r.settle_amount, excel: { kind: "money" } },
    { key: "due", title: "Owed by Dealer", align: "right", render: (r) => <div>{Number(r.due_value) ? `₹${money(r.due_value)}` : ""}{Number(r.due_metal) ? <div>{wt(r.due_metal)} g</div> : null}{!Number(r.due_value) && !Number(r.due_metal) ? "—" : null}</div>, exportValue: (r) => `${r.due_value} / ${r.due_metal}` },
    { key: "ledger", title: "Ledger Effect", align: "right", render: (r) => <div>{money(r.ledger_value)}<div>{wt(r.ledger_metal)} g</div></div>, exportValue: (r) => `${r.ledger_value} / ${r.ledger_metal}` },
    { key: "version", title: "Version", align: "right", width: 80, render: (r) => r.version, exportValue: (r) => String(r.version), excel: { kind: "int" } },
    { key: "remark", title: "Remark", render: (r) => r.remark || "—", exportValue: (r) => r.remark },
    { key: "created_by_name", title: "Entered By", render: (r) => r.created_by_name || "—", exportValue: (r) => r.created_by_name },
  ];

  const s = data?.summary;
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Dealer / Purchase Return</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Purchase Returns</Typography.Title>
      </div>
      <DataTable<ReturnRow>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search Return ID, dealer, short code, contact…"
        exportName="purchase-returns"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Purchase Returns",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchReturnsPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_RETURN_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Dealer">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.dealer_id ?? undefined} loading={dealers.isLoading}
                  options={(dealers.data ?? []).map((x) => ({ value: x.id, label: `${x.name} (${x.short_code})` }))}
                  onChange={(v) => set("dealer_id", v ?? null)} />
              </FilterField>
              <FilterField label="Short Code"><TextFilter value={draft.short_code} onChange={(v) => set("short_code", v)} /></FilterField>
              <FilterField label="Contact Number"><TypeAheadInput value={draft.contact_number} onChange={(v) => set("contact_number", v)} queryKey={["dealer-contact"]} fetchSuggestions={suggestDealerContacts} /></FilterField>
              <FilterField label="Return ID"><TextFilter value={draft.return_no} onChange={(v) => set("return_no", v)} /></FilterField>
              <FilterField label="Purchase ID"><TextFilter value={draft.receipt_no} onChange={(v) => set("receipt_no", v)} /></FilterField>
              <FilterField label="Tag No"><TextFilter value={draft.tag_number} onChange={(v) => set("tag_number", v)} /></FilterField>
              <FilterField label="Category">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.category_id ?? undefined} loading={categories.isLoading}
                  options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(v) => setDraft((f) => ({ ...f, category_id: v ?? null, subcategory_id: null }))} />
              </FilterField>
              <FilterField label="Subcategory">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.subcategory_id ?? undefined} loading={subcategories.isLoading}
                  options={(subcategories.data ?? [])
                    .filter((c) => !draft.category_id || c.category?.id === draft.category_id)
                    .map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(v) => set("subcategory_id", v ?? null)} />
              </FilterField>
              <FilterField label="Method">
                <Select style={{ width: "100%" }} value={draft.method} onChange={(v) => set("method", v)}
                  options={[{ value: "", label: "All" }, ...Object.entries(METHOD_LABELS).map(([value, label]) => ({ value, label }))]} />
              </FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} onChange={(v) => set("status", v)}
                  options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "cancelled", label: "Cancelled" }]} />
              </FilterField>
              {rangeError && <div style={{ width: "100%", color: "#dc2626", fontSize: 12, padding: "0 6px" }}>{rangeError}</div>}
            </FilterGrid>
          ),
        }}
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select size="small" style={{ width: 150 }} value={query.sortBy} options={SORT_OPTS} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortBy: v }))} />
            <Segmented size="small" value={query.sortDir === "asc" ? "Asc" : "Desc"} options={["Desc", "Asc"]} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortDir: v === "Asc" ? "asc" : "desc" }))} />
          </Space>
        }
        rightToolbar={can("purchase_return:create") && (
          <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/purchase-returns/add")}>Add Return</GoldButton>
        )}
      />
      {s && (
        <SummaryStrip
          title="Summary — all matching returns (cancelled excluded)"
          items={[
            { label: "Returns", value: String(s.count) },
            { label: "Pieces", value: String(s.total_pcs) },
            { label: "Gross Wt", value: `${wt(s.gross_wt)} g` },
            { label: "Purchase Value", value: `₹${money(s.purchase_value)}` },
            { label: "Metal Debited", value: `${wt(s.settle_metal)} g`, tone: "emerald" },
            { label: "Amount Debited", value: `₹${money(s.settle_amount)}`, tone: "gold" },
            { label: "Still Owed by Dealers", value: `₹${money(s.outstanding_value)} · ${wt(s.outstanding_metal)} g` },
          ]}
        />
      )}
    </div>
  );
}
