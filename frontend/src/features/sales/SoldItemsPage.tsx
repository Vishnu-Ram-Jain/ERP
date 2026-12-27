import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Checkbox, Modal, Segmented, Select, Space, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import { CarOutlined, EyeOutlined } from "@ant-design/icons";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useCategoryOptions, useSubcategoryOptions } from "@/features/products/api";
import { EMPTY_SOLD_ITEM_FILTERS, fetchSoldItemsPage, useDeliver, useSoldItems, type SoldItemFilters, type SoldItemRow } from "./api";
import { PAYMENT_STATUS_LABEL } from "./saleRules";
import { fmtDate, fmtMoney, PaymentTag } from "./SalesListPage";
import { PartyFilterSelect } from "@/components/EntityFilterSelect";

const SORT_OPTS = [
  { value: "bill_date", label: "Bill Date" },
  { value: "bill_no", label: "Bill No" },
  { value: "tag_number", label: "Tag Number" },
  { value: "party_name", label: "Party" },
  { value: "net_wt", label: "Net Wt" },
  { value: "sale_value", label: "Sale Value" },
];
const wt = (v: string) => Number(v).toFixed(3);

/** Sales -> Sold Items (ERP-DEV-040): one row per active sold piece, from the bill's saved
 * snapshot. Cancelled bills and pieces taken off by a bill edit are not listed. */
export function SoldItemsPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const list = useListState<SoldItemFilters>("sold-items", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "bill_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_SOLD_ITEM_FILTERS,
    hidden: ["item_name", "discount_amount", "delivered_at"],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useSoldItems(listQuery);
  const [draft, setDraft] = useState<SoldItemFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof SoldItemFilters>(k: K, v: SoldItemFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);
  const cost = Boolean(data?.cost_visible);
  const categories = useCategoryOptions().data ?? [];
  const subcategories = (useSubcategoryOptions().data ?? []).filter((s) => !draft.category_id || String(s.category?.id) === draft.category_id);
  const canDeliver = can("sale:collect");
  const [selected, setSelected] = useState<number[]>([]);
  const deliver = useDeliver();
  const keyRef = useRef(newIdempotencyKey());
  useEffect(() => { setSelected([]); }, [list.filters, query.page, query.pageSize, list.search]);

  function applyDraft() {
    if (rangeError) { app.message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }

  function markDelivered(ids: number[]) {
    Modal.confirm({
      title: `Mark ${ids.length} item(s) delivered?`,
      content: "Delivery does not change any amount or balance. It is recorded with your name and the time.",
      okText: "Mark Delivered",
      onOk: async () => {
        try {
          await deliver.mutateAsync({ ids, key: keyRef.current });
          keyRef.current = newIdempotencyKey();
          setSelected([]);
          app.message.success(`${ids.length} item(s) marked delivered.`);
        } catch (e) {
          app.message.error(errorMessage(e));
        }
      },
    });
  }

  const columns: DataColumn<SoldItemRow>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 96,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Bill", onClick: () => navigate(`/sales/${row.sale_id}`) },
          ...(canDeliver && !row.delivered ? [{ key: "deliver", icon: <CarOutlined />, label: "Mark Delivered", onClick: () => markDelivered([row.sale_item_id]) }] : []),
        ];
        return (
          <Space size={4}>
            {canDeliver && <Checkbox disabled={row.delivered} checked={selected.includes(row.sale_item_id)}
              onChange={(e) => setSelected((s) => (e.target.checked ? [...s, row.sale_item_id] : s.filter((x) => x !== row.sale_item_id)))} />}
            <RowActions items={items} />
          </Space>
        );
      },
    },
    { key: "bill_date", title: "Bill Date", sorter: true, render: (r) => fmtDate(r.bill_date), exportValue: (r) => fmtDate(r.bill_date), excel: { kind: "date", value: (r) => r.bill_date } },
    { key: "bill_no", title: "Bill No", sorter: true, render: (r) => <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link>, exportValue: (r) => r.bill_no },
    { key: "party_type", title: "Party Type", sorter: true, render: (r) => (r.party_type === "dealer" ? "Dealer" : "Customer"), exportValue: (r) => (r.party_type === "dealer" ? "Dealer" : "Customer") },
    { key: "party_name", title: "Customer / Dealer", sorter: true, render: (r) => <div><div>{r.party_name}</div><div style={{ color: "#94a3b8", fontSize: 12 }}>{r.party_mobile}</div></div>, exportValue: (r) => r.party_name },
    { key: "tag_number", title: "Tag Number", sorter: true, render: (r) => <span><Link to={`/products/products/inventory/${r.product_id}/view`}>{r.tag_number}</Link>{r.exchanged && <Tag color="blue" style={{ marginLeft: 6 }}>Taken back</Tag>}</span>, exportValue: (r) => (r.exchanged ? `${r.tag_number} (taken back)` : r.tag_number) },
    { key: "item_name", title: "Item", defaultHidden: true, render: (r) => r.item_name || "—", exportValue: (r) => r.item_name },
    { key: "category_name", title: "Category", sorter: true, render: (r) => r.category_name || "—", exportValue: (r) => r.category_name },
    { key: "subcategory_name", title: "Subcategory", sorter: true, render: (r) => r.subcategory_name || "—", exportValue: (r) => r.subcategory_name },
    { key: "purity", title: "Purity", render: (r) => r.purity ?? "—", exportValue: (r) => r.purity ?? "", excel: { kind: "number", value: (r) => r.purity } },
    { key: "net_wt", title: "Net Wt", align: "right", sorter: true, render: (r) => wt(r.net_wt), exportValue: (r) => wt(r.net_wt), excel: { kind: "weight", value: (r) => r.net_wt } },
    { key: "sale_value", title: "Sale Value", align: "right", sorter: true, render: (r) => fmtMoney(r.sale_value), exportValue: (r) => r.sale_value, excel: { kind: "money" } },
    { key: "discount_amount", title: "Discount", align: "right", defaultHidden: true, render: (r) => fmtMoney(r.discount_amount), exportValue: (r) => r.discount_amount, excel: { kind: "money" } },
    // ERP-DEV-074: a line discount, or the line's share of a Bill % / Final Amount discount.
    { key: "discount_type", title: "Discount Type", defaultHidden: true, render: (r) => discountTypeLabel(r.discount_type), exportValue: (r) => discountTypeLabel(r.discount_type) },
    { key: "employee_name", title: "Employee", render: (r) => r.employee_name || "—", exportValue: (r) => r.employee_name ?? "" },
    ...(cost ? [
      { key: "purchase_value", title: "Purchase Value", align: "right" as const, render: (r: SoldItemRow) => (r.purchase_value == null ? "Not Available" : fmtMoney(r.purchase_value)), exportValue: (r: SoldItemRow) => r.purchase_value ?? "", excel: { kind: "money" as const, value: (r: SoldItemRow) => r.purchase_value } },
      { key: "gst_cost", title: "GST in cost", align: "right" as const, defaultHidden: true, render: (r: SoldItemRow) => fmtMoney(r.gst_cost ?? 0), exportValue: (r: SoldItemRow) => r.gst_cost ?? "", excel: { kind: "money" as const, value: (r: SoldItemRow) => r.gst_cost } },
      { key: "markup", title: "Markup", align: "right" as const, render: (r: SoldItemRow) => (r.markup == null ? "Not Available" : fmtMoney(r.markup)), exportValue: (r: SoldItemRow) => r.markup ?? "", excel: { kind: "money" as const, value: (r: SoldItemRow) => r.markup } },
    ] : []),
    { key: "payment_status", title: "Payment", sorter: true, render: (r) => <PaymentTag status={r.payment_status} />, exportValue: (r) => PAYMENT_STATUS_LABEL[r.payment_status] ?? r.payment_status },
    { key: "delivered", title: "Delivery", sorter: true, render: (r) => (r.delivered ? <Tag color="green">Delivered</Tag> : <Tag>Not Delivered</Tag>), exportValue: (r) => (r.delivered ? "Delivered" : "Not Delivered") },
    { key: "delivered_at", title: "Delivered On", defaultHidden: true, render: (r) => (r.delivered_at ? `${fmtDate(r.delivered_at)} ${r.delivered_by_name}` : "—"), exportValue: (r) => (r.delivered_at ? fmtDate(r.delivered_at) : "") },
  ];

  const s = data?.summary;
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Sales / Sold Items</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Sold Items</Typography.Title>
      </div>
      <DataTable<SoldItemRow>
        rowKey="sale_item_id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search Bill No, party, tag…"
        exportName="sold-items"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Sold Items",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchSoldItemsPage({ ...listQuery, page, pageSize }), (r) => r.sale_item_id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_SOLD_ITEM_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Bill No"><TextFilter value={draft.bill_no} onChange={(v) => set("bill_no", v)} /></FilterField>
              <FilterField label="Party Type">
                <Select style={{ width: "100%" }} value={draft.party_type} onChange={(v) => set("party_type", v)}
                  options={[{ value: "", label: "All" }, { value: "customer", label: "Customer" }, { value: "dealer", label: "Dealer" }]} />
              </FilterField>
              <FilterField label="Customer / Dealer"><PartyFilterSelect value={draft.party} onChange={(v) => set("party", v)}
                kinds={draft.party_type === "customer" ? ["customer"] : draft.party_type === "dealer" ? ["dealer"] : ["customer", "dealer"]} /></FilterField>
              <FilterField label="Tag Number"><TextFilter value={draft.tag_number} onChange={(v) => set("tag_number", v)} /></FilterField>
              <FilterField label="Category">
                <Select style={{ width: "100%" }} showSearch optionFilterProp="label" value={draft.category_id}
                  onChange={(v) => setDraft((f) => ({ ...f, category_id: v, subcategory_id: "" }))}
                  options={[{ value: "", label: "All" }, ...categories.map((c) => ({ value: String(c.id), label: c.name }))]} />
              </FilterField>
              <FilterField label="Subcategory">
                <Select style={{ width: "100%" }} showSearch optionFilterProp="label" value={draft.subcategory_id} onChange={(v) => set("subcategory_id", v)}
                  options={[{ value: "", label: "All" }, ...subcategories.map((c) => ({ value: String(c.id), label: c.name }))]} />
              </FilterField>
              <FilterField label="Payment">
                <Select style={{ width: "100%" }} value={draft.payment_status} onChange={(v) => set("payment_status", v)}
                  options={[{ value: "", label: "All" }, ...Object.entries(PAYMENT_STATUS_LABEL).map(([value, label]) => ({ value, label }))]} />
              </FilterField>
              <FilterField label="Delivery">
                <Select style={{ width: "100%" }} value={draft.delivery} onChange={(v) => set("delivery", v)}
                  options={[{ value: "", label: "All" }, { value: "delivered", label: "Delivered" }, { value: "not_delivered", label: "Not Delivered" }]} />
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
        rightToolbar={canDeliver ? (
          <Button icon={<CarOutlined />} disabled={selected.length === 0} loading={deliver.isPending} onClick={() => markDelivered(selected)}>
            Mark Delivered{selected.length ? ` (${selected.length})` : ""}
          </Button>
        ) : undefined}
      />
      {s && (
        <SummaryStrip
          title="Summary — all matching sold items (cancelled bills and removed items excluded)"
          items={[
            { label: "Items", value: String(s.count) },
            { label: "Net Wt", value: `${wt(s.net_wt)} g` },
            { label: "Sale Value", value: `₹${fmtMoney(s.sale_value)}`, tone: "gold" },
            { label: "Delivered", value: String(s.delivered), tone: "emerald" },
            { label: "Pending Delivery", value: String(s.pending_delivery) },
            ...(cost ? [
              { label: "Purchase Value", value: s.purchase_value == null ? "Not Available" : `₹${fmtMoney(s.purchase_value)}` },
              ...(Number(s.gst_cost ?? 0) ? [{ label: "GST in cost", value: `₹${fmtMoney(s.gst_cost)}` }] : []),
              { label: "Markup", value: s.markup == null ? "Not Available" : `₹${fmtMoney(s.markup)}` },
            ] : []),
          ]}
        />
      )}
    </div>
  );
}

function discountTypeLabel(t: string | null | undefined): string {
  return t === "bill" ? "Bill discount share" : t === "pct" || t === "amount" ? "Line discount" : "—";
}
