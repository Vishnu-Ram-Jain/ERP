import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Segmented, Select, Space, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import { CloseCircleOutlined, EditOutlined, EyeOutlined, PlusOutlined, PrinterOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { EMPTY_SALE_FILTERS, fetchSalesPage, useSales, type SaleFilters, type SaleRow } from "./api";
import { DELIVERY_STATUS_LABEL, PAYMENT_STATUS_LABEL } from "./saleRules";

export const fmtMoney = (v: string | number | null | undefined) =>
  v == null || v === "" ? "—" : Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
export const fmtDate = (v: string | null | undefined) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

const PAY_COLOR: Record<string, string> = { paid: "green", partly_paid: "gold", unpaid: "red" };
const DELIVERY_COLOR: Record<string, string> = { delivered: "green", partly_delivered: "gold", not_delivered: "default" };

export function PaymentTag({ status }: { status: string }) {
  return <Tag color={PAY_COLOR[status]}>{PAYMENT_STATUS_LABEL[status] ?? status}</Tag>;
}
export function DeliveryTag({ status }: { status: string }) {
  return <Tag color={DELIVERY_COLOR[status]}>{DELIVERY_STATUS_LABEL[status] ?? status}</Tag>;
}
export function StatusTag({ status }: { status: string }) {
  return status === "active" ? <Tag color="green">Active</Tag> : <Tag color="red">Cancelled</Tag>;
}

const SORT_OPTS = [
  { value: "bill_date", label: "Bill Date" },
  { value: "bill_no", label: "Bill No" },
  { value: "party_name", label: "Party" },
  { value: "bill_total", label: "Bill Total" },
  { value: "amount_due", label: "Due" },
  { value: "due_date", label: "Due Date" },
];

export function SalesListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const list = useListState<SaleFilters>("sales", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "bill_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_SALE_FILTERS,
    hidden: [],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useSales(listQuery);
  const [draft, setDraft] = useState<SaleFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof SaleFilters>(k: K, v: SaleFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);
  const cost = Boolean(data?.cost_visible);

  function applyDraft() {
    if (rangeError) { app.message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }

  const columns: DataColumn<SaleRow>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View", onClick: () => navigate(`/sales/${row.id}`) },
          { key: "print", icon: <PrinterOutlined />, label: "Print", onClick: () => window.open(`/sales/${row.id}/print`, "_blank") },
          ...(row.status === "active" && can("sale:edit")
            ? [{ key: "edit", icon: <EditOutlined />, label: "Edit Bill", onClick: () => navigate(`/sales/${row.id}?edit=1`) }] : []),
          ...(row.status === "active" && can("sale:cancel")
            ? [{ type: "divider" as const }, { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Bill", danger: true, onClick: () => navigate(`/sales/${row.id}?cancel=1`) }] : []),
        ];
        return <RowActions items={items} />;
      },
    },
    { key: "status", title: "Status", width: 100, sorter: true, render: (r) => <StatusTag status={r.status} />, exportValue: (r) => (r.status === "active" ? "Active" : "Cancelled") },
    { key: "bill_date", title: "Bill Date", sorter: true, render: (r) => fmtDate(r.bill_date), exportValue: (r) => fmtDate(r.bill_date), excel: { kind: "date", value: (r) => r.bill_date } },
    { key: "bill_no", title: "Bill No", sorter: true, render: (r) => <Link to={`/sales/${r.id}`}>{r.bill_no}</Link>, exportValue: (r) => r.bill_no },
    { key: "party_type", title: "Party Type", sorter: true, render: (r) => (r.party_type === "dealer" ? "Dealer" : "Customer"), exportValue: (r) => (r.party_type === "dealer" ? "Dealer" : "Customer") },
    { key: "party_name", title: "Party", sorter: true, render: (r) => <div><div>{r.party_name}</div><div style={{ color: "#94a3b8", fontSize: 12 }}>{r.party_mobile}</div></div>, exportValue: (r) => `${r.party_name} ${r.party_mobile}` },
    { key: "items", title: "Items", align: "right", width: 70, render: (r) => r.items, exportValue: (r) => String(r.items), excel: { kind: "int" } },
    { key: "bill_total", title: "Bill Total", align: "right", sorter: true, render: (r) => fmtMoney(r.bill_total), exportValue: (r) => r.bill_total, excel: { kind: "money" } },
    { key: "exchange_value", title: "Exchange", align: "right", render: (r) => fmtMoney(r.exchange_value), exportValue: (r) => r.exchange_value, excel: { kind: "money" } },
    { key: "net_payable", title: "Net Payable", align: "right", sorter: true, render: (r) => fmtMoney(r.net_payable), exportValue: (r) => r.net_payable, excel: { kind: "money" } },
    { key: "order_no", title: "Order ID", defaultHidden: true, render: (r) => (r.order_id ? <Link to={`/products/orders/${r.order_id}`}>{r.order_no}</Link> : "—"), exportValue: (r) => r.order_no ?? "" },
    { key: "order_advance", title: "Order Advance", align: "right", render: (r) => fmtMoney(r.order_advance ?? 0), exportValue: (r) => r.order_advance ?? "0.00", excel: { kind: "money" } },
    { key: "amount_paid", title: "Paid", align: "right", render: (r) => fmtMoney(r.amount_paid), exportValue: (r) => r.amount_paid, excel: { kind: "money" } },
    { key: "credit_used", title: "Credit Used", align: "right", render: (r) => fmtMoney(r.credit_used), exportValue: (r) => r.credit_used, excel: { kind: "money" } },
    { key: "amount_due", title: "Due", align: "right", sorter: true, render: (r) => fmtMoney(r.amount_due), exportValue: (r) => r.amount_due, excel: { kind: "money" } },
    { key: "due_date", title: "Due Date", sorter: true, render: (r) => fmtDate(r.due_date), exportValue: (r) => fmtDate(r.due_date), excel: { kind: "date", value: (r) => r.due_date ?? "" } },
    { key: "payment_status", title: "Payment", sorter: true, render: (r) => <PaymentTag status={r.payment_status} />, exportValue: (r) => PAYMENT_STATUS_LABEL[r.payment_status] ?? r.payment_status },
    { key: "delivery_status", title: "Delivery", sorter: true, render: (r) => <DeliveryTag status={r.delivery_status} />, exportValue: (r) => DELIVERY_STATUS_LABEL[r.delivery_status] ?? r.delivery_status },
    ...(cost ? [
      { key: "purchase_value", title: "Purchase Value", align: "right" as const, render: (r: SaleRow) => (r.purchase_value == null ? "Not Available" : fmtMoney(r.purchase_value)), exportValue: (r: SaleRow) => r.purchase_value ?? "", excel: { kind: "money" as const, value: (r: SaleRow) => r.purchase_value } },
      { key: "gst_cost", title: "GST in cost", align: "right" as const, defaultHidden: true, render: (r: SaleRow) => fmtMoney(r.gst_cost ?? 0), exportValue: (r: SaleRow) => r.gst_cost ?? "", excel: { kind: "money" as const, value: (r: SaleRow) => r.gst_cost } },
      { key: "markup", title: "Markup", align: "right" as const, render: (r: SaleRow) => (r.markup == null ? "Not Available" : fmtMoney(r.markup)), exportValue: (r: SaleRow) => r.markup ?? "", excel: { kind: "money" as const, value: (r: SaleRow) => r.markup } },
    ] : []),
    { key: "employee_name", title: "Employee", render: (r) => r.employee_name || "—", exportValue: (r) => r.employee_name ?? "" },
    { key: "created_by_name", title: "Billed By", render: (r) => r.created_by_name || "—", exportValue: (r) => r.created_by_name },
  ];

  const s = data?.summary;
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Sales / Sales</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Sales</Typography.Title>
      </div>
      <DataTable<SaleRow>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search Bill No, party, mobile…"
        exportName="sales"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Sales",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchSalesPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_SALE_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Bill No"><TextFilter value={draft.bill_no} onChange={(v) => set("bill_no", v)} /></FilterField>
              <FilterField label="Party Type">
                <Select style={{ width: "100%" }} value={draft.party_type} onChange={(v) => set("party_type", v)}
                  options={[{ value: "", label: "All" }, { value: "customer", label: "Customer" }, { value: "dealer", label: "Dealer" }]} />
              </FilterField>
              <FilterField label="Party Name"><TextFilter value={draft.party_name} onChange={(v) => set("party_name", v)} /></FilterField>
              <FilterField label="Mobile"><TextFilter value={draft.party_mobile} onChange={(v) => set("party_mobile", v)} /></FilterField>
              <FilterField label="Payment">
                <Select style={{ width: "100%" }} value={draft.payment_status} onChange={(v) => set("payment_status", v)}
                  options={[{ value: "", label: "All" }, ...Object.entries(PAYMENT_STATUS_LABEL).map(([value, label]) => ({ value, label }))]} />
              </FilterField>
              <FilterField label="Delivery">
                <Select style={{ width: "100%" }} value={draft.delivery_status} onChange={(v) => set("delivery_status", v)}
                  options={[{ value: "", label: "All" }, ...Object.entries(DELIVERY_STATUS_LABEL).map(([value, label]) => ({ value, label }))]} />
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
        rightToolbar={
          can("sale:create") ? <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/sales/add")}>Add Sale</GoldButton> : undefined
        }
      />
      {s && (
        <SummaryStrip
          title="Summary — all matching bills (cancelled excluded)"
          items={[
            { label: "Bills", value: String(s.count) },
            { label: "Bill Total", value: `₹${fmtMoney(s.bill_total)}`, tone: "gold" },
            { label: "Exchange", value: `₹${fmtMoney(s.exchange_value)}` },
            { label: "Net Payable", value: `₹${fmtMoney(s.net_payable)}` },
            { label: "Paid", value: `₹${fmtMoney(s.amount_paid)}`, tone: "emerald" },
            { label: "Due", value: `₹${fmtMoney(s.amount_due)}` },
            ...(cost ? [{ label: "Markup", value: s.markup == null ? "Not Available" : `₹${fmtMoney(s.markup)}` }] : []),
          ]}
        />
      )}
    </div>
  );
}
