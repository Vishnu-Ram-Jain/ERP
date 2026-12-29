import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Segmented, Select, Space, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import { EyeOutlined, WalletOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useSeveralBranches } from "@/components/BranchSelect";
import { useAuth } from "@/core/auth";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { EMPTY_PENDING_FILTERS, fetchPendingPage, usePendingPayments, type PendingFilters, type SaleRow } from "./api";
import { CollectPaymentModal } from "./CollectPaymentModal";
import { FindOpenBills } from "./OpenBills";
import { DELIVERY_STATUS_LABEL, PAYMENT_STATUS_LABEL, isOverdue } from "./saleRules";
import { DeliveryTag, fmtDate, fmtMoney, PaymentTag } from "./SalesListPage";

const SORT_OPTS = [
  { value: "bill_date", label: "Bill Date" },
  { value: "due_date", label: "Due Date" },
  { value: "bill_no", label: "Bill No" },
  { value: "party_name", label: "Customer" },
  { value: "amount_due", label: "Outstanding" },
];

/** Sales -> Pending Payments (ERP-DEV-041): active customer bills with an amount outstanding.
 * Dealer bills are settled through Dealer Transactions and are not listed here. */
export function PendingPaymentsPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const today = dayjs().format("YYYY-MM-DD");
  const list = useListState<PendingFilters>("pending-payments", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "due_date", sortDir: "asc" },
    search: "",
    filters: EMPTY_PENDING_FILTERS,
    hidden: [],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = usePendingPayments(listQuery);
  const [draft, setDraft] = useState<PendingFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof PendingFilters>(k: K, v: PendingFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to) ?? dateRangeError(draft.due_from, draft.due_to);
  const canCollect = can("sale:collect");
  const [collectId, setCollectId] = useState<number | null>(null);
  const [finding, setFinding] = useState(false);
  const several = useSeveralBranches();

  function applyDraft() {
    if (rangeError) { app.message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }

  const overdue = (r: SaleRow) => isOverdue(r.due_date, r.amount_due, today);
  const columns: DataColumn<SaleRow>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Bill", onClick: () => navigate(`/sales/${row.id}`) },
          ...(canCollect ? [{ key: "collect", icon: <WalletOutlined />, label: "Collect Payment", onClick: () => setCollectId(row.id) }] : []),
        ];
        return <RowActions items={items} />;
      },
    },
    { key: "bill_date", title: "Bill Date", sorter: true, render: (r) => fmtDate(r.bill_date), exportValue: (r) => fmtDate(r.bill_date), excel: { kind: "date", value: (r) => r.bill_date } },
    { key: "bill_no", title: "Bill No", sorter: true, render: (r) => <Link to={`/sales/${r.id}`}>{r.bill_no}</Link>, exportValue: (r) => r.bill_no },
    { key: "party_name", title: "Customer", sorter: true, render: (r) => r.party_name, exportValue: (r) => r.party_name },
    { key: "party_mobile", title: "Mobile", render: (r) => r.party_mobile || "—", exportValue: (r) => r.party_mobile },
    {
      key: "due_date", title: "Due Date", sorter: true,
      render: (r) => (overdue(r) ? <Tag color="red">{fmtDate(r.due_date)} · Overdue</Tag> : fmtDate(r.due_date)),
      exportValue: (r) => fmtDate(r.due_date), excel: { kind: "date", value: (r) => r.due_date ?? "" },
    },
    { key: "bill_total", title: "Bill Total", align: "right", sorter: true, render: (r) => fmtMoney(r.bill_total), exportValue: (r) => r.bill_total, excel: { kind: "money" } },
    { key: "exchange_value", title: "Exchange", align: "right", render: (r) => fmtMoney(r.exchange_value), exportValue: (r) => r.exchange_value, excel: { kind: "money" } },
    { key: "net_payable", title: "Net Payable", align: "right", sorter: true, render: (r) => fmtMoney(r.net_payable), exportValue: (r) => r.net_payable, excel: { kind: "money" } },
    { key: "order_advance", title: "Order Advance", align: "right", render: (r) => fmtMoney(r.order_advance ?? 0), exportValue: (r) => r.order_advance ?? "0.00", excel: { kind: "money" } },
    { key: "amount_paid", title: "Paid (money)", align: "right", render: (r) => fmtMoney(r.amount_paid), exportValue: (r) => r.amount_paid, excel: { kind: "money" } },
    { key: "credit_used", title: "Customer Balance Used", align: "right", render: (r) => fmtMoney(r.credit_used), exportValue: (r) => r.credit_used, excel: { kind: "money" } },
    { key: "amount_due", title: "Outstanding", align: "right", sorter: true, render: (r) => <b style={overdue(r) ? { color: "#dc2626" } : undefined}>{fmtMoney(r.amount_due)}</b>, exportValue: (r) => r.amount_due, excel: { kind: "money" } },
    { key: "payment_status", title: "Payment", render: (r) => <PaymentTag status={r.payment_status} />, exportValue: (r) => PAYMENT_STATUS_LABEL[r.payment_status] ?? r.payment_status },
    { key: "delivery_status", title: "Delivery", render: (r) => <DeliveryTag status={r.delivery_status} />, exportValue: (r) => DELIVERY_STATUS_LABEL[r.delivery_status] ?? r.delivery_status },
  ];

  const s = data?.summary;
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Sales / Pending Payments</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Pending Payments</Typography.Title>
        <Typography.Text type="secondary">Customer bills with an amount outstanding. Dealer bills are settled in Dealer Transactions.</Typography.Text>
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
        searchPlaceholder="Search Bill No, customer, mobile…"
        exportName="pending-payments"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Pending Payments",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchPendingPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_PENDING_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} /></FilterField>
              <FilterField label="Bill No"><TextFilter value={draft.bill_no} onChange={(v) => set("bill_no", v)} /></FilterField>
              <FilterField label="Customer Name"><TextFilter value={draft.party_name} onChange={(v) => set("party_name", v)} /></FilterField>
              <FilterField label="Mobile"><TextFilter value={draft.party_mobile} onChange={(v) => set("party_mobile", v)} /></FilterField>
              <FilterField label="Due From"><DateFilter value={draft.due_from} onChange={(v) => set("due_from", v)} /></FilterField>
              <FilterField label="Due To"><DateFilter value={draft.due_to} onChange={(v) => set("due_to", v)} /></FilterField>
              <FilterField label="Overdue">
                <Select style={{ width: "100%" }} value={draft.overdue} onChange={(v) => set("overdue", v)}
                  options={[{ value: "", label: "All" }, { value: "true", label: "Overdue only" }]} />
              </FilterField>
              <FilterField label="Payment">
                <Select style={{ width: "100%" }} value={draft.payment_status} onChange={(v) => set("payment_status", v)}
                  options={[{ value: "", label: "All" }, { value: "unpaid", label: "Unpaid" }, { value: "partly_paid", label: "Partly Paid" }]} />
              </FilterField>
              <FilterField label="Delivery">
                <Select style={{ width: "100%" }} value={draft.delivery_status} onChange={(v) => set("delivery_status", v)}
                  options={[{ value: "", label: "All" }, ...Object.entries(DELIVERY_STATUS_LABEL).map(([value, label]) => ({ value, label }))]} />
              </FilterField>
              {rangeError && <div style={{ width: "100%", color: "#dc2626", fontSize: 12, padding: "0 6px" }}>{rangeError}</div>}
            </FilterGrid>
          ),
        }}
        rightToolbar={canCollect && several ? <Button icon={<WalletOutlined />} onClick={() => setFinding(true)}>Collect a bill of any branch</Button> : undefined}
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select size="small" style={{ width: 150 }} value={query.sortBy} options={SORT_OPTS} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortBy: v }))} />
            <Segmented size="small" value={query.sortDir === "asc" ? "Asc" : "Desc"} options={["Desc", "Asc"]} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortDir: v === "Asc" ? "asc" : "desc" }))} />
          </Space>
        }
      />
      {s && (
        <SummaryStrip
          title="Summary — all matching bills"
          items={[
            { label: "Bills", value: String(s.count) },
            { label: "Bill Total", value: `₹${fmtMoney(s.bill_total)}` },
            { label: "Exchange", value: `₹${fmtMoney(s.exchange_value)}` },
            { label: "Net Payable", value: `₹${fmtMoney(s.net_payable)}` },
            { label: "Paid (money)", value: `₹${fmtMoney(s.amount_paid)}`, tone: "emerald" },
            { label: "Customer Balance Used", value: `₹${fmtMoney(s.credit_used)}` },
            { label: "Outstanding", value: `₹${fmtMoney(s.amount_due)}`, tone: "gold" },
            { label: "Overdue", value: `${s.overdue_count} · ₹${fmtMoney(s.overdue_amount)}` },
          ]}
        />
      )}
      {finding && <FindOpenBills onClose={() => setFinding(false)} />}
      {collectId != null && <CollectPaymentModal saleId={collectId} open onClose={() => setCollectId(null)} />}
    </div>
  );
}
