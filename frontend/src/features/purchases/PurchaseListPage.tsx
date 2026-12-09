import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Dropdown, Segmented, Select, Space, Tag, Typography } from "antd";
import {
  CloseCircleOutlined, DeleteOutlined, EditOutlined, EyeOutlined, HistoryOutlined, LockOutlined,
  MoreOutlined, PlusOutlined, SendOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { suggestDealerContacts } from "@/features/dealers/api";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { useProductTypeOptions } from "@/features/products/api";
import {
  EMPTY_PURCHASE_FILTERS, fetchPurchasesPage, suggestPurchaseIds, useCancelPurchase, useDeletePurchase, usePostPurchase, usePurchases,
  type Purchase, type PurchaseFilters,
} from "./api";
import { confirmCancelPurchase } from "./cancelPurchase";
import { PurchaseHistoryDrawer } from "./PurchaseHistoryDrawer";

const wt = (v: string) => Number(v).toFixed(3);
const money = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const dt = (v: string) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");
// A purchase recorded before the settlement rules keeps its original calculation.
const legacy = (r: Purchase) => r.calc_version == null;
const NA = <Typography.Text type="secondary">—</Typography.Text>;

const STATUS_LABEL: Record<string, string> = { draft: "Draft", posted: "Posted", cancelled: "Cancelled" };
const STATUS_OPTS = [
  { value: "", label: "All" },
  { value: "draft", label: "Draft" },
  { value: "posted", label: "Posted" },
  { value: "cancelled", label: "Cancelled" },
];

const SORT_OPTS = [
  { value: "transaction_date", label: "Txn Date" },
  { value: "receipt_no", label: "Purchase ID" },
  { value: "invoice_no", label: "Invoice No" },
];

export function PurchaseListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  // Filters, search, sort, page, page size and hidden columns survive opening a purchase
  // and coming back (ERP-DEV-012/013).
  const list = useListState<PurchaseFilters>("purchases", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "transaction_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_PURCHASE_FILTERS,
    hidden: ["original_receipt_no"],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = usePurchases(listQuery);
  const productTypes = useProductTypeOptions();
  const [draft, setDraft] = useState<PurchaseFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof PurchaseFilters>(k: K, v: PurchaseFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);

  function applyDraft() {
    if (rangeError) { message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }
  const del = useDeletePurchase();
  const post = usePostPurchase();
  const cancel = useCancelPurchase();
  const [history, setHistory] = useState<Purchase | null>(null);
  const label = (r: Purchase) => r.receipt_no ?? `Draft #${r.id}`;

  // Only drafts are deleted; a posted purchase is cancelled (see confirmCancelPurchase).
  function confirmDelete(row: Purchase) {
    modal.confirm({
      title: `Delete draft ${label(row)}?`,
      content: "This draft has not been posted and will be removed.",
      okText: "Delete", okButtonProps: { danger: true },
      onOk: async () => {
        try { await del.mutateAsync(row.id); message.success("Draft deleted"); }
        catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  function confirmPost(row: Purchase) {
    modal.confirm({
      title: "Post this purchase?",
      content: "A Purchase ID will be issued and the purchase will be locked. After posting only an authorised user can amend it.",
      okText: "Post", icon: <SendOutlined />,
      onOk: async () => {
        try { const p = await post.mutateAsync(row.id); message.success(`Posted — Purchase ID ${p.receipt_no}`); }
        catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  const two = (a: string, b: string) => (
    <div><div>{a || "—"}</div>{b && <div style={{ color: "#94a3b8", fontSize: 12 }}>{b}</div>}</div>
  );

  const columns: DataColumn<Purchase>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const open = () => navigate(`/dealers-purchase/${row.id}/edit`);
        const posted = row.status === "posted";
        const draft = row.status === "draft";
        const items = [
          ...(draft && can("purchase:update") ? [{ key: "edit", icon: <EditOutlined />, label: "Edit Draft", onClick: open }] : []),
          ...(draft && can("purchase:post") ? [{ key: "post", icon: <SendOutlined />, label: "Post", onClick: () => confirmPost(row) }] : []),
          ...(posted && can("purchase:amend") ? [{ key: "amend", icon: <EditOutlined />, label: "Amend (authorised)", onClick: open }] : []),
          { key: "view", icon: <EyeOutlined />, label: "View", onClick: open },
          ...(!draft ? [{ key: "hist", icon: <HistoryOutlined />, label: "Change History", onClick: () => setHistory(row) }] : []),
          ...(posted && can("purchase:cancel") ? [{ type: "divider" as const }, { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Purchase", danger: true, onClick: () => confirmCancelPurchase({ modal, message }, cancel, row) }] : []),
          ...(draft && can("purchase:delete") ? [{ type: "divider" as const }, { key: "del", icon: <DeleteOutlined />, label: "Delete Draft", danger: true, onClick: () => confirmDelete(row) }] : []),
        ];
        return <Dropdown menu={{ items }} trigger={["click"]}><Button size="small" type="primary" ghost icon={<MoreOutlined />} /></Dropdown>;
      },
    },
    {
      key: "status", title: "Status", width: 100,
      render: (r) => (r.status === "posted"
        ? <Tag color="green" icon={<LockOutlined />}>Posted</Tag>
        : r.status === "cancelled"
          ? <Tag color="red" icon={<CloseCircleOutlined />}>Cancelled</Tag>
          : <Tag color="gold">Draft</Tag>),
      exportValue: (r) => STATUS_LABEL[r.status] ?? r.status,
    },
    { key: "transaction_date", title: "Transaction Date", sorter: true, render: (r) => d(r.transaction_date), exportValue: (r) => d(r.transaction_date), excel: { kind: "date", value: (r) => r.transaction_date } },
    { key: "invoice_no", title: "Invoice No", sorter: true, render: (r) => <Link to={`/dealers-purchase/${r.id}/edit`}>{r.invoice_no || label(r)}</Link>, exportValue: (r) => r.invoice_no },
    { key: "dealer", title: "Dealer / S.Code", width: 160, render: (r) => two(r.dealer?.name ?? "—", r.dealer?.short_code ?? ""), exportValue: (r) => `${r.dealer?.name ?? ""} ${r.dealer?.short_code ?? ""}` },
    { key: "contact", title: "Contact", render: (r) => r.dealer?.contact_number ?? "—", exportValue: (r) => r.dealer?.contact_number ?? "" },
    // An earlier number (before the ERP-DEV-006 format) is shown under the current one.
    { key: "receipt_no", title: "Purchase ID", render: (r) => (r.receipt_no
      ? (r.original_receipt_no ? two(r.receipt_no, `was ${r.original_receipt_no}`) : r.receipt_no)
      : <Typography.Text type="secondary">— on posting</Typography.Text>), exportValue: (r) => r.receipt_no ?? "" },
    { key: "original_receipt_no", title: "Earlier Purchase ID", defaultHidden: true, render: (r) => r.original_receipt_no ?? "—", exportValue: (r) => r.original_receipt_no ?? "" },
    { key: "product_type", title: "Product Type", render: (r) => r.product_type?.label ?? "—", exportValue: (r) => r.product_type?.label ?? "" },
    // Right after Product Type (ERP-DEV-010): the Rate/Grm every weight line shares, or a
    // historical purchase's Current Rate; N/A when the purchase has none (Piece lines only).
    { key: "metal_rate", title: "Metal Rate", align: "right", render: (r) => (r.metal_rate != null ? money(r.metal_rate) : NA), exportValue: (r) => r.metal_rate ?? "", excel: { kind: "money", value: (r) => r.metal_rate } },
    { key: "cat_sub", title: "Category / Sub Category", width: 200, render: (r) => two(r.category_display, r.subcategory_display), exportValue: (r) => `${r.category_display} / ${r.subcategory_display}` },
    { key: "floor_sec", title: "Floor / Section", width: 180, render: (r) => two(r.floor_display, r.section_display), exportValue: (r) => `${r.floor_display} / ${r.section_display}` },
    { key: "received_type", title: "Received Type", dataIndex: "received_type" },
    { key: "gross_wt", title: "Gross Wt", align: "right", render: (r) => wt(r.gross_wt), exportValue: (r) => r.gross_wt, excel: { kind: "weight" } },
    { key: "net_wt", title: "Net Wt", align: "right", render: (r) => wt(r.net_wt), exportValue: (r) => r.net_wt, excel: { kind: "weight" } },
    { key: "tot_piece_rate", title: "Tot Piece Rate", align: "right", render: (r) => money(r.tot_piece_rate), exportValue: (r) => r.tot_piece_rate, excel: { kind: "money" } },
    { key: "pure_wt", title: "Pure Wt", align: "right", render: (r) => wt(r.pure_wt), exportValue: (r) => r.pure_wt, excel: { kind: "weight" } },
    // Bill Value belongs to the historical calculation only (calc_version null).
    { key: "bill_value", title: "Bill Value", align: "right", render: (r) => (legacy(r) ? money(r.bill_value) : NA), exportValue: (r) => (legacy(r) ? r.bill_value : ""), excel: { kind: "money" } },
    { key: "settle_pure_wt", title: "Settlement Pure Wt", align: "right", render: (r) => (legacy(r) ? NA : wt(r.settle_pure_wt)), exportValue: (r) => (legacy(r) ? "" : r.settle_pure_wt), excel: { kind: "weight" } },
    { key: "total_cost_value", title: "Total Cost (Value)", align: "right", render: (r) => (legacy(r) ? NA : money(r.total_cost_value)), exportValue: (r) => (legacy(r) ? "" : r.total_cost_value), excel: { kind: "money" } },
    { key: "tax_amount", title: "Tax", align: "right", render: (r) => money(r.tax_amount), exportValue: (r) => r.tax_amount, excel: { kind: "money" } },
    { key: "total_with_tax", title: "Total With Tax", align: "right", render: (r) => money(r.total_with_tax), exportValue: (r) => r.total_with_tax, excel: { kind: "money" } },
    { key: "pay_amount", title: "Net Payable", align: "right", render: (r) => money(r.pay_amount), exportValue: (r) => r.pay_amount, excel: { kind: "money" } },
    // Credit: the chosen mode; Cash and Carry: its one payment mode, or "Split" for several.
    { key: "payment_mode", title: "Payment Mode", render: (r) => r.payment_mode || "—", exportValue: (r) => r.payment_mode },
    { key: "updated_at", title: "Updated At", render: (r) => dt(r.updated_at), exportValue: (r) => dt(r.updated_at), excel: { kind: "datetime", value: (r) => r.updated_at } },
  ];

  const s = data?.summary;

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Dealer / Purchase</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Purchase List</Typography.Title>
      </div>

      <DataTable<Purchase>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search Purchase ID, Invoice No…"
        exportName="purchase-list"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Purchases",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchPurchasesPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_PURCHASE_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Purchase ID"><TypeAheadInput value={draft.receipt_no} onChange={(v) => set("receipt_no", v)} placeholder="Current or earlier Purchase ID" queryKey={["purchase-id"]} fetchSuggestions={suggestPurchaseIds} /></FilterField>
              <FilterField label="Dealer Name"><TextFilter value={draft.dealer_name} onChange={(v) => set("dealer_name", v)} /></FilterField>
              <FilterField label="Short Code"><TextFilter value={draft.short_code} onChange={(v) => set("short_code", v)} /></FilterField>
              <FilterField label="Contact Number"><TypeAheadInput value={draft.contact_number} onChange={(v) => set("contact_number", v)} queryKey={["dealer-contact"]} fetchSuggestions={suggestDealerContacts} /></FilterField>
              <FilterField label="Product Type">
                <Select allowClear style={{ width: "100%" }} placeholder="All" value={draft.product_type_id ?? undefined}
                  loading={productTypes.isLoading} showSearch optionFilterProp="label"
                  options={(productTypes.data ?? []).map((t) => ({ value: t.id, label: t.label }))}
                  onChange={(v) => set("product_type_id", v ?? null)} />
              </FilterField>
              <FilterField label="Invoice No"><TextFilter value={draft.invoice_no} onChange={(v) => set("invoice_no", v)} /></FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} options={STATUS_OPTS} onChange={(v) => set("status", v)} />
              </FilterField>
              {rangeError && <div style={{ width: "100%", color: "#dc2626", fontSize: 12, padding: "0 6px" }}>{rangeError}</div>}
            </FilterGrid>
          ),
        }}
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select size="small" style={{ width: 140 }} value={query.sortBy} options={SORT_OPTS} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortBy: v }))} />
            <Segmented size="small" value={query.sortDir === "asc" ? "Asc" : "Desc"} options={["Desc", "Asc"]} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortDir: v === "Asc" ? "asc" : "desc" }))} />
          </Space>
        }
        rightToolbar={
          can("purchase:create") && (
            <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/dealers-purchase/add")}>
              Add Purchase
            </GoldButton>
          )
        }
      />

      {s && (
        <SummaryStrip
          title="Purchase Summary — all matching purchases (cancelled excluded)"
          items={[
            { label: "G.Wt", value: wt(s.gross_wt) },
            { label: "N.Wt", value: wt(s.net_wt) },
            { label: "Pure.Wt", value: wt(s.pure_wt), tone: "emerald" },
            { label: "Bill Value (historical)", value: `₹${money(s.bill_value)}` },
            { label: "Total Cost (Value)", value: `₹${money(s.total_cost_value)}` },
            { label: "Total With Tax", value: `₹${money(s.total_with_tax)}`, tone: "gold" },
          ]}
        />
      )}

      <PurchaseHistoryDrawer purchaseId={history?.id} receiptNo={history?.receipt_no} open={Boolean(history)} onClose={() => setHistory(null)} />
    </div>
  );
}
