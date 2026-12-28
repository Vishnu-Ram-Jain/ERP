import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { App, Segmented, Select, Space, Typography } from "antd";
import { ArrowRightOutlined, CloseCircleOutlined, EditOutlined, EyeOutlined, PlusOutlined, PrinterOutlined, WalletOutlined } from "@ant-design/icons";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid } from "@/components/FilterFields";
import { GoldButton } from "@/components/GoldButton";
import { RowActions } from "@/components/RowActions";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useHere, useSeveralBranches } from "@/components/BranchSelect";
import { useShopBranding } from "@/components/receiptBranding";
import { reportTitle } from "@/features/reports/reportRules";
import { useAuth } from "@/core/auth";
import { dateRangeError } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { EMPTY_ORDER_FILTERS, fetchOrdersPage, useOrders, type OrderFilters, type OrderRow } from "./api";
import { OrderAmount, OrderStatusTag, OrderTypeTag, useOrderWorkflow } from "./OrderParts";
import { bookedElsewhere, dueText, ORDER_STATUS, ORDER_TYPE } from "./orderRules";

const DUE_OPTS = [{ value: "", label: "Any" }, { value: "overdue", label: "Overdue" }, { value: "today", label: "Due today" }, { value: "soon", label: "Due in 3 days" }];
const TYPE_OPTS = [{ value: "", label: "New and Repair" }, { value: "new", label: "New" }, { value: "repair", label: "Repair" }];
const STATUS_OPTS = [{ value: "open", label: "Open (not delivered)" }, ...Object.entries(ORDER_STATUS).map(([value, s]) => ({ value, label: s.label })), { value: "", label: "All" }];

/** The gear menu of an order row; its first entry is the next step (disabled with the reason when not allowed). */
export function OrderRowActions({ row }: { row: OrderRow }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  const next = useOrderWorkflow()(row);
  const booked = bookedElsewhere(row, useHere());
  const open = row.status !== "delivered" && row.status !== "cancelled";
  const go = (path: string) => () => navigate(`/products/orders/${row.id}${path}`);
  return <RowActions items={[
    ...(next.key === "view" ? [] : [{
      key: "next", icon: <ArrowRightOutlined />, disabled: Boolean(next.blocked), onClick: next.run,
      label: next.blocked ? <span title={next.blocked}>{next.label} <span style={{ fontSize: 11 }}>({next.blocked})</span></span> : <b>{next.label}</b>,
    }]),
    { key: "view", icon: <EyeOutlined />, label: "View Order", onClick: go("") },
    { key: "print", icon: <PrinterOutlined />, label: "Print Order Receipt", onClick: () => window.open(`/products/orders/${row.id}/print`, "_blank") },
    ...(open && can("order:update") ? [
      { key: "advance", icon: <WalletOutlined />, label: "Add Advance", onClick: go("?advance=1") },
      ...(booked ? [] : [{ key: "edit", icon: <EditOutlined />, label: "Edit Order", onClick: go("/edit") }])] : []),
    ...(open && can("order:cancel") ? [{ type: "divider" as const },
      { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Order", danger: true, onClick: go("?cancel=1") }] : []),
  ]} />;
}

const late = (r: OrderRow) => (r.days_left ?? 0) < 0;

export function DeliveryCell({ row }: { row: OrderRow }) {
  return (
    <div style={{ color: late(row) ? "#dc2626" : undefined, fontWeight: late(row) ? 600 : undefined }}>
      {fmtDate(row.delivery_date)}<div style={{ fontSize: 11 }}>{dueText(row.days_left)}</div>
    </div>
  );
}

export function OrdersListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message } = App.useApp();
  const list = useListState<OrderFilters>("product-orders", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "delivery_date", sortDir: "asc" },
    search: "", filters: { ...EMPTY_ORDER_FILTERS, status: "open" }, hidden: [], filtersOpen: false,
  });
  const { query, setQuery } = list;
  // The Dashboard cards open this list filtered (?due=overdue, ?status=ready ...).
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    const due = params.get("due"), status = params.get("status"), type = params.get("order_type");
    if (due === null && status === null && type === null) return;
    list.applyFilters({ ...EMPTY_ORDER_FILTERS, status: status ?? "open", due: due ?? "", order_type: type ?? "" });
    setParams({}, { replace: true });
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useOrders(listQuery);
  const several = useSeveralBranches();
  const fromOthers = list.filters.from_others === "true";
  // Under Reports the orders can be of all branches together: the title says whose they are, as in every report.
  const chosen = useShopBranding().shop?.scope;
  const scope = window.location.pathname.startsWith("/reports") ? chosen : undefined;
  const title = reportTitle(list.filters.order_type === "repair" ? "Product Orders — Repairs" : "Product Orders", scope);
  const [draft, setDraft] = useState(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof OrderFilters>(k: K, v: OrderFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);
  const money = (key: "estimate_total" | "advance_held" | "advance_received" | "balance", title: string, sorter = true): DataColumn<OrderRow> =>
    ({ key, title, align: "right", sorter, render: (r) => fmtMoney(r[key]), exportValue: (r) => r[key], excel: { kind: "money" } });

  const columns: DataColumn<OrderRow>[] = [
    { key: "action", title: "Action", alwaysVisible: true, width: 72, render: (r) => <OrderRowActions row={r} /> },
    { key: "order_no", title: "Order ID", sorter: true, render: (r) => <Link to={`/products/orders/${r.id}`}>{r.order_no}</Link>, exportValue: (r) => r.order_no },
    ...(fromOthers ? [{ key: "branch_name", title: "Booked at", render: (r: OrderRow) => r.branch_name, exportValue: (r: OrderRow) => r.branch_name }] : []),
    { key: "order_date", title: "Order Date", sorter: true, render: (r) => fmtDate(r.order_date), exportValue: (r) => fmtDate(r.order_date), excel: { kind: "date", value: (r) => r.order_date } },
    { key: "delivery_date", title: "Delivery Date", sorter: true, render: (r) => <DeliveryCell row={r} />, exportValue: (r) => fmtDate(r.delivery_date), excel: { kind: "date", value: (r) => r.delivery_date } },
    { key: "order_type", title: "Type", width: 80, render: (r) => <OrderTypeTag type={r.order_type} />, exportValue: (r) => ORDER_TYPE[r.order_type ?? "new"].label },
    { key: "status", title: "Status", sorter: true, render: (r) => <OrderStatusTag status={r.status} billStatus={r.bill_status} />, exportValue: (r) => (r.status === "delivered" && r.bill_status === "cancelled" ? "Bill cancelled" : ORDER_STATUS[r.status].label) },
    { key: "customer_name", title: "Customer", sorter: true, render: (r) => <div>{r.customer_name}<div style={{ color: "#94a3b8", fontSize: 12 }}>{r.customer_mobile}</div></div>, exportValue: (r) => `${r.customer_name} ${r.customer_mobile}` },
    { key: "summary", title: "Items", render: (r) => r.summary, exportValue: (r) => r.summary },
    { key: "tagged", title: "Tagged", align: "right", width: 90, render: (r) => (r.order_type === "repair" ? "—" : `${r.tagged}/${r.qty}`), exportValue: (r) => (r.order_type === "repair" ? "" : `${r.tagged}/${r.qty}`) },
    money("estimate_total", "Estimate"),
    { key: "bill_total", title: "Final bill", align: "right", sorter: true, render: (r) => (r.bill_total === null ? "—" : <OrderAmount row={r} />),
      exportValue: (r) => (r.bill_total === null ? "" : r.bill_status === "cancelled" ? `${r.bill_total} (cancelled)` : r.bill_total) },
    money("advance_held", "Advance held"),
    money("balance", "Balance"),
    { key: "employee_name", title: "Employee", sorter: true, render: (r) => r.employee_name || "—", exportValue: (r) => r.employee_name },
    { key: "bill_no", title: "Bill", render: (r) => (r.bill_no ? <span>{r.sale_id ? <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> : r.bill_no}{r.bill_status === "cancelled" && <span style={{ color: "#dc2626", fontSize: 11 }}> Bill cancelled</span>}</span> : "—"), exportValue: (r) => r.bill_no },
  ];

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">{window.location.pathname.startsWith("/reports") ? "Reports / Product Orders" : "Sales / Product Orders"}</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{title}</Typography.Title>
      </div>
      <DataTable<OrderRow>
        rowKey="id" columns={columns} data={data?.items ?? []} loading={isFetching} total={data?.total ?? 0}
        query={query} onQueryChange={setQuery} search={list.search} onSearchChange={list.setSearch}
        searchPlaceholder="Search Order ID, customer, mobile, item…" exportName={scope ? title : "product-orders"} pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden} onHiddenColumnsChange={list.setHidden}
        excel={{
          module: scope ? `Product Orders ${scope}` : "Product Orders",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchOrdersPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen, onOpenChange: list.setFiltersOpen, activeCount: activeFilterCount(list.filters),
          onSearch: () => (rangeError ? void message.error(rangeError) : list.applyFilters(draft)),
          onReset: () => { setDraft({ ...EMPTY_ORDER_FILTERS, status: "open" }); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="Order Type"><Select style={{ width: "100%" }} value={draft.order_type} onChange={(v) => set("order_type", v)} options={TYPE_OPTS} /></FilterField>
              <FilterField label="Status"><Select style={{ width: "100%" }} value={draft.status} onChange={(v) => set("status", v)} options={STATUS_OPTS} /></FilterField>
              <FilterField label="Due"><Select style={{ width: "100%" }} value={draft.due} onChange={(v) => set("due", v)} options={DUE_OPTS} /></FilterField>
              <FilterField label="Delivery from"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Delivery to"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
            </FilterGrid>
          ),
        }}
        leftToolbar={
          <Space wrap>
            <Segmented size="small" value={list.filters.status} onChange={(v) => list.applyFilters({ ...list.filters, status: String(v) })}
              options={[{ value: "open", label: "Open" }, { value: "ready", label: "Ready" }, { value: "delivered", label: "Delivered" }, { value: "cancelled", label: "Cancelled" }, { value: "", label: "All" }]} />
            {several && <Segmented size="small" value={fromOthers ? "others" : "own"} onChange={(v) => list.applyFilters({ ...list.filters, from_others: v === "others" ? "true" : "" })}
              options={[{ value: "own", label: "Booked here" }, { value: "others", label: "From other branches" }]} />}
          </Space>
        }
        rightToolbar={can("order:create") ? <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/products/orders/add")}>New Order</GoldButton> : undefined}
      />
      {data && <SummaryStrip title="Summary — all matching orders" items={[
        { label: "Orders", value: String(data.summary.count) },
        { label: "Estimate", value: `₹${fmtMoney(data.summary.estimate_total)}`, tone: "gold" },
        { label: "Advances held", value: `₹${fmtMoney(data.summary.advance_held)}`, tone: "emerald" },
      ]} />}
    </div>
  );
}
