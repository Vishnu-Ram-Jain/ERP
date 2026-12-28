import { type ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Card, Col, Row, Segmented, Select, Tabs, Typography } from "antd";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { SummaryStrip } from "@/components/SummaryStrip";
import type { ModeRow, PurchaseGroup } from "@/features/dashboard/api";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { InfoTip } from "@/features/gst/points";
import { useEmployeeOptions } from "@/features/employees/api";
import { useCategories, useSubcategories } from "@/features/expenses/api";
import { useCategoryOptions, useProductTypeOptions, useSections, useSubcategoryOptions } from "@/features/products/api";
import { useDealerOptions } from "@/features/purchases/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import {
  type DealerBranchRow, type DealerLedgerReport, type DealerLedgerRow, type DealerPurchaseRow, type DealerReturnRow, type EmployeeRow,
  type ExpenseGroupRow, type ExpenseReport, type IncompleteBill, type IncompleteItem, type GstCostRow, type PLCategory, type PLMonth,
  type ProfitLoss, type PurchaseItemGroup, type PurchaseReport, type PurchaseRow, type PurchaseRows, type ReportParams,
  type ReturnRow, type ReturnRows, type RevenueRow, type SaleBillRow, type SaleBillRows, type SaleGroupRow,
  type SalesReport, fetchReport, useReport,
} from "./api";
import {
  Bars, PagedTable, PeriodBar, ReportCard, Section, dateCol, g, intCol, moneyCol, textCol, usePaged, useRange, weightCol,
} from "./reportKit";

const pct = (v: string | null | undefined) => (v == null ? "—" : `${v} %`);
const opt = (rows: { id: number; name?: string; label?: string }[] | undefined) =>
  (rows ?? []).map((r) => ({ value: r.id, label: r.name ?? r.label ?? "" }));
const monthLabel = (m: string) => dayjs(`${m.slice(0, 7)}-01`).format("MMM YYYY");

/** A filter select: empty = all. */
export function Pick({ placeholder, value, onChange, options, width = 170 }: {
  placeholder: string; value: string | number | undefined; onChange: (v: string | number | undefined) => void;
  options: { value: string | number; label: string }[]; width?: number;
}) {
  return <Select allowClear showSearch optionFilterProp="label" placeholder={placeholder} style={{ width }} value={value}
    options={options} onChange={(v) => onChange(v ?? undefined)} size="middle" />;
}

const groupCols = (unit = "Items") => [
  { title: "Name", dataIndex: "label" },
  { title: "Bills", align: "right" as const, dataIndex: "bills" },
  { title: unit, align: "right" as const, dataIndex: "items" },
  { title: "Net Wt", align: "right" as const, render: (_: unknown, x: SaleGroupRow) => g(x.net_wt) },
  { title: "Value", align: "right" as const, render: (_: unknown, x: SaleGroupRow) => fmtMoney(x.value) },
];
const groupExport = [
  { key: "l", title: "Name", kind: "text" as const, value: (x: SaleGroupRow) => x.label },
  { key: "b", title: "Bills", kind: "int" as const, value: (x: SaleGroupRow) => x.bills },
  { key: "i", title: "Items", kind: "int" as const, value: (x: SaleGroupRow) => x.items },
  { key: "w", title: "Net Wt (g)", kind: "weight" as const, value: (x: SaleGroupRow) => x.net_wt },
  { key: "v", title: "Value", kind: "money" as const, value: (x: SaleGroupRow) => x.value },
];

// ------------------------------------------------------------------ Sales report
type SaleFilters = Record<string, string | number | undefined>;

export function SaleFilterFields({ f, set, withStatus = true }: { f: SaleFilters; set: (f: SaleFilters) => void; withStatus?: boolean }) {
  const { data: emps } = useEmployeeOptions();
  const { data: cats } = useCategoryOptions();
  const { data: subs } = useSubcategoryOptions();
  const { data: types } = useProductTypeOptions();
  const { data: sections } = useSections();
  const { data: dealers } = useDealerOptions();
  const up = (k: string) => (v: string | number | undefined) => set({ ...f, [k]: v, ...(k === "category_id" ? { subcategory_id: undefined } : {}) });
  return (
    <>
      <Pick placeholder="Customer / dealer" value={f.party_type} onChange={up("party_type")} width={150}
        options={[{ value: "customer", label: "Customer sales" }, { value: "dealer", label: "Dealer sales" }]} />
      {f.party_type === "dealer" && <Pick placeholder="All dealers" value={f.dealer_id} onChange={up("dealer_id")} options={opt(dealers)} />}
      <Pick placeholder="All employees" value={f.employee_id} onChange={up("employee_id")}
        options={opt((emps ?? []).map((e) => ({ id: e.id, name: e.name })))} />
      <Pick placeholder="All product types" value={f.product_type_id} onChange={up("product_type_id")} options={opt(types)} />
      <Pick placeholder="All categories" value={f.category_id} onChange={up("category_id")} options={opt(cats)} />
      <Pick placeholder="All subcategories" value={f.subcategory_id} onChange={up("subcategory_id")}
        options={opt((subs ?? []).filter((x) => !f.category_id || x.category?.id === f.category_id))} />
      <Pick placeholder="All sections" value={f.section_id} onChange={up("section_id")} options={opt(sections)} />
      <Pick placeholder="Payment status" value={f.payment_status} onChange={up("payment_status")} width={140}
        options={[{ value: "paid", label: "Paid" }, { value: "partly_paid", label: "Partly paid" }, { value: "unpaid", label: "Unpaid" }]} />
      <Pick placeholder="Delivery status" value={f.delivery_status} onChange={up("delivery_status")} width={150}
        options={[{ value: "delivered", label: "Delivered" }, { value: "partly_delivered", label: "Partly delivered" },
          { value: "not_delivered", label: "Not delivered" }]} />
      {withStatus && <Pick placeholder="Active bills" value={f.status} onChange={up("status")} width={130}
        options={[{ value: "active", label: "Active bills" }, { value: "cancelled", label: "Cancelled bills" }]} />}
    </>
  );
}

export function SalesReportPage() {
  const [range, setRange, ok] = useRange();
  const [group, setGroup] = useState<"day" | "month">("day");
  const [f, setF] = useState<SaleFilters>({});
  const { can } = useAuth();
  const cost = can("sale:view_cost");
  const { data, isFetching, error } = useReport<SalesReport>("sales", { ...range, group, ...f }, ok);
  const paged = usePaged();
  const billParams: ReportParams = { ...range, ...f, ...paged.params };
  const bills = useReport<SaleBillRows>("sales/bills", billParams, ok);
  const r = data?.revenue;
  const x = data?.extra;
  const t = bills.data?.totals;
  const billCols = [
    dateCol<SaleBillRow>("date", "Bill Date", (b) => b.bill_date, fmtDate, { alwaysVisible: true }),
    { ...textCol<SaleBillRow>("no", "Bill No", (b) => b.bill_no), render: (b: SaleBillRow) => <Link to={`/sales/${b.id}`}>{b.bill_no}</Link>, alwaysVisible: true },
    textCol<SaleBillRow>("party", "Customer / dealer", (b) => b.party_name),
    textCol<SaleBillRow>("ptype", "Type", (b) => (b.party_type === "dealer" ? "Dealer" : "Customer"), { defaultHidden: true }),
    textCol<SaleBillRow>("emp", "Employee", (b) => b.employee || "Unassigned"),
    textCol<SaleBillRow>("by", "Billed by", (b) => b.billed_by, { defaultHidden: true }),
    intCol<SaleBillRow>("items", "Items", (b) => b.items),
    weightCol<SaleBillRow>("gw", "Gross Wt", (b) => b.gross_wt, { defaultHidden: true }),
    weightCol<SaleBillRow>("nw", "Net Wt", (b) => b.net_wt),
    weightCol<SaleBillRow>("pw", "Pure Wt", (b) => b.pure_wt, { defaultHidden: true }),
    moneyCol<SaleBillRow>("sub", "Gross sales", (b) => b.subtotal, fmtMoney, { defaultHidden: true }),
    moneyCol<SaleBillRow>("disc", "Discount", (b) => b.discount, fmtMoney),
    moneyCol<SaleBillRow>("tax", "Net sales (excl. GST)", (b) => b.taxable, fmtMoney),
    moneyCol<SaleBillRow>("gst", "GST", (b) => b.gst, fmtMoney),
    moneyCol<SaleBillRow>("bt", "Bill total", (b) => b.bill_total, fmtMoney),
    moneyCol<SaleBillRow>("ex", "Exchange", (b) => b.exchange_applied, fmtMoney, { defaultHidden: true }),
    moneyCol<SaleBillRow>("np", "Net payable", (b) => b.net_payable, fmtMoney),
    moneyCol<SaleBillRow>("paid", "Paid", (b) => b.paid, fmtMoney),
    moneyCol<SaleBillRow>("adv", "Order advance", (b) => b.order_advance, fmtMoney, { defaultHidden: true }),
    moneyCol<SaleBillRow>("rep", "Repair charge", (b) => b.repair_charge, fmtMoney),
    moneyCol<SaleBillRow>("cu", "Customer Balance used", (b) => b.credit_used, fmtMoney, { defaultHidden: true }),
    moneyCol<SaleBillRow>("due", "Due", (b) => b.due, fmtMoney),
    textCol<SaleBillRow>("pay", "Payment", (b) => b.payment_status.replace("_", " ")),
    textCol<SaleBillRow>("del", "Delivery", (b) => b.delivery_status.replace("_", " "), { defaultHidden: true }),
    ...(cost ? [moneyCol<SaleBillRow>("pv", "Purchase value", (b) => b.purchase_value, fmtMoney),
      moneyCol<SaleBillRow>("gc", "GST in cost", (b) => b.gst_cost, fmtMoney, { defaultHidden: true }), moneyCol<SaleBillRow>("mk", "Markup", (b) => b.markup, fmtMoney)] : []),
  ];
  return (
    <ReportCard title="Sales Report" of="branch" error={error}>
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Segmented value={group} onChange={(v) => setGroup(v as "day" | "month")} options={[{ value: "day", label: "Daily" }, { value: "month", label: "Monthly" }]} />
      </PeriodBar>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}><SaleFilterFields f={f} set={setF} /></div>
      <SummaryStrip title="Revenue (by bill date)" items={[
        { label: "Bills", value: r?.bills ?? 0 },
        { label: "Pieces sold", value: x?.pieces ?? 0 },
        { label: "Gross sales", value: fmtMoney(r?.subtotal ?? 0) },
        { label: "Discount", value: fmtMoney(r?.discount ?? 0) },
        { label: "Net sales (excl. GST)", value: fmtMoney(r?.taxable ?? 0), tone: "emerald" },
        { label: "GST", value: fmtMoney(r?.gst ?? 0) },
        { label: "Bill total", value: fmtMoney(r?.bill_total ?? 0) },
        { label: "Exchange applied", value: fmtMoney(r?.exchange_applied ?? 0) },
        { label: "Customer Balance used", value: fmtMoney(x?.credit_used ?? 0) },
        { label: "Net payable", value: fmtMoney(r?.net_payable ?? 0), tone: "gold" },
      ]} />
      <SummaryStrip title="Money and what is still open" items={[
        { label: "Payments received", value: fmtMoney(x?.received ?? 0), tone: "emerald" },
        { label: "Refunds", value: fmtMoney(x?.refunded ?? 0) },
        { label: "Net payments", value: fmtMoney(x?.net_received ?? 0) },
        { label: "Customer outstanding (these bills)", value: fmtMoney(x?.customer_outstanding ?? 0) },
        { label: "Dealer sales outstanding (these bills)", value: fmtMoney(x?.dealer_outstanding ?? 0) },
        { label: "Items pending delivery", value: x?.pending_delivery ?? 0 },
      ]} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>
        Payments are by the date the money moved, on any bill (period only, not the filters). Outstanding is what is due now on the bills above.
      </Typography.Paragraph>
      <Tabs items={[
        { key: "summary", label: "Summary", children: (
          <>
            <Row gutter={12}>
              <Col xs={24} lg={12}>
                <Bars<RevenueRow> title={group === "day" ? "Net sales by day" : "Net sales by month"} rows={data?.by_period ?? []}
                  label={(p) => (group === "day" ? fmtDate(p.period) : monthLabel(p.period))} value={(p) => p.taxable} format={(v) => fmtMoney(String(v))} />
              </Col>
              <Col xs={24} lg={12}>
                <Bars<SaleGroupRow> title="Sale value by category" rows={(data?.by_category ?? []).map((c) => ({ key: c.category, label: c.category, bills: 0, items: c.pieces, net_wt: c.net_wt, value: c.value }))}
                  label={(c) => c.label} value={(c) => c.value} format={(v) => fmtMoney(String(v))} />
              </Col>
            </Row>
            <Section<RevenueRow> title={group === "day" ? "By day" : "By month"} name="Sales by period" range={range} rowKey="period"
              rows={data?.by_period ?? []}
              columns={[
                { title: group === "day" ? "Date" : "Month", render: (_, p) => (group === "day" ? fmtDate(p.period) : monthLabel(p.period)) },
                { title: "Bills", align: "right", dataIndex: "bills" },
                { title: "Net sales (excl. GST)", align: "right", render: (_, p) => fmtMoney(p.taxable) },
                { title: "GST", align: "right", render: (_, p) => fmtMoney(p.gst) },
                { title: "Bill total", align: "right", render: (_, p) => fmtMoney(p.bill_total) },
                { title: "Exchange applied", align: "right", render: (_, p) => fmtMoney(p.exchange_applied) },
                { title: "Net payable", align: "right", render: (_, p) => fmtMoney(p.net_payable) },
              ]}
              exportColumns={[{ key: "p", title: group === "day" ? "Date" : "Month", kind: group === "day" ? "date" : "text", value: (p) => p.period },
                { key: "b", title: "Bills", kind: "int", value: (p) => p.bills },
                ...(["taxable", "gst", "bill_total", "exchange_applied", "net_payable"] as const).map((k) => ({
                  key: k, title: { taxable: "Net sales (excl. GST)", gst: "GST", bill_total: "Bill total", exchange_applied: "Exchange applied", net_payable: "Net payable" }[k],
                  kind: "money" as const, value: (p: RevenueRow) => p[k] }))]} />
            <Row gutter={12}>
              {([["Customer vs dealer sales", data?.by_party_type], ["By product type", data?.by_product_type], ["By category", (data?.by_category ?? []).map((c) => ({ key: c.category, label: c.category, bills: 0, items: c.pieces, net_wt: c.net_wt, value: c.value }))],
                ["By subcategory", data?.by_subcategory], ["By section", data?.by_section]] as [string, SaleGroupRow[] | undefined][]).map(([title, rows]) => (
                <Col xs={24} lg={12} key={title}>
                  <Section<SaleGroupRow> title={title} name={`Sales ${title}`} range={range} rowKey="key" rows={rows ?? []}
                    note={title === "By category" ? undefined : "From the bills' items (line value after line discounts, before bill discounts, excluding GST)."}
                    columns={title === "By category" ? groupCols("Pieces").filter((c) => c.title !== "Bills") : groupCols()} exportColumns={groupExport} />
                </Col>
              ))}
              <Col xs={24} lg={12}>
                <Section<EmployeeRow> title="By employee" name="Sales by employee" range={range} rowKey="employee" rows={data?.by_employee ?? []}
                  extra={<Link to="/reports/employee-sales">Employee Sales report</Link>}
                  columns={[{ title: "Employee", dataIndex: "employee" }, { title: "Bills", align: "right", dataIndex: "bills" },
                    { title: "Net sales", align: "right", render: (_, e) => fmtMoney(e.taxable) }, { title: "Bill total", align: "right", render: (_, e) => fmtMoney(e.bill_total) }]}
                  exportColumns={[{ key: "e", title: "Employee", kind: "text", value: (e) => e.employee }, { key: "b", title: "Bills", kind: "int", value: (e) => e.bills },
                    { key: "t", title: "Net sales", kind: "money", value: (e) => e.taxable }, { key: "bt", title: "Bill total", kind: "money", value: (e) => e.bill_total }]} />
              </Col>
            </Row>
            <Section<ModeRow> title="Payments by mode" name="Sales payments" range={range} rowKey="mode" rows={data?.collections ?? []}
              note="Money received and refunded in the period, by the date it moved, on any bill. Customer Balance and exchange are not money and are not counted."
              columns={[{ title: "Mode", dataIndex: "mode" }, { title: "Received", align: "right", render: (_, m) => fmtMoney(m.received) },
                { title: "Refunded", align: "right", render: (_, m) => fmtMoney(m.paid) }, { title: "Net", align: "right", render: (_, m) => <b>{fmtMoney(m.net)}</b> }]}
              exportColumns={[{ key: "m", title: "Mode", kind: "text", value: (m) => m.mode }, { key: "r", title: "Received", kind: "money", value: (m) => m.received },
                { key: "p", title: "Refunded", kind: "money", value: (m) => m.paid }, { key: "n", title: "Net", kind: "money", value: (m) => m.net }]} />
          </>
        ) },
        { key: "bills", label: `Bills (${bills.data?.total ?? 0})`, children: (
          <>
            {t && <SummaryStrip title="All matching bills" items={[
              { label: "Bills", value: t.bills }, { label: "Items", value: t.items }, { label: "Net Wt", value: g(t.net_wt) },
              { label: "Net sales", value: fmtMoney(t.taxable), tone: "emerald" }, { label: "GST", value: fmtMoney(t.gst) },
              { label: "Net payable", value: fmtMoney(t.net_payable) }, { label: "Paid", value: fmtMoney(t.paid) },
              { label: "Due", value: fmtMoney(t.due), tone: "gold" },
              ...(cost && t.markup != null ? [{ label: "Markup", value: fmtMoney(t.markup) }] : []),
            ]} />}
            <PagedTable<SaleBillRow> name="Sales bills" rowKey="id" columns={billCols} rows={bills.data?.items ?? []} total={bills.data?.total ?? 0}
              loading={bills.isFetching} paged={paged} idOf={(b) => b.id} searchPlaceholder="Search bill no, customer, mobile, tag…"
              fetchPage={async (page, size) => fetchReport<SaleBillRows>("sales/bills", { ...billParams, page, page_size: size })} />
          </>
        ) },
      ]} />
      {isFetching && !data && <Typography.Text type="secondary">Loading…</Typography.Text>}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Purchase report
const itemGroupCols = [
  { title: "Name", dataIndex: "label" }, { title: "Purchases", align: "right" as const, dataIndex: "purchases" },
  { title: "Pcs", align: "right" as const, dataIndex: "pcs" },
  { title: "Gross Wt", align: "right" as const, render: (_: unknown, x: PurchaseItemGroup) => g(x.gross_wt) },
  { title: "Pure Wt", align: "right" as const, render: (_: unknown, x: PurchaseItemGroup) => g(x.pure_wt) },
  { title: "MC", align: "right" as const, render: (_: unknown, x: PurchaseItemGroup) => fmtMoney(x.mc) },
  { title: "Line value", align: "right" as const, render: (_: unknown, x: PurchaseItemGroup) => fmtMoney(x.sub_total) },
];
const itemGroupExport = [
  { key: "l", title: "Name", kind: "text" as const, value: (x: PurchaseItemGroup) => x.label },
  { key: "n", title: "Purchases", kind: "int" as const, value: (x: PurchaseItemGroup) => x.purchases },
  { key: "p", title: "Pcs", kind: "int" as const, value: (x: PurchaseItemGroup) => x.pcs },
  { key: "gw", title: "Gross Wt (g)", kind: "weight" as const, value: (x: PurchaseItemGroup) => x.gross_wt },
  { key: "pw", title: "Pure Wt (g)", kind: "weight" as const, value: (x: PurchaseItemGroup) => x.pure_wt },
  { key: "mc", title: "MC", kind: "money" as const, value: (x: PurchaseItemGroup) => x.mc },
  { key: "st", title: "Line value", kind: "money" as const, value: (x: PurchaseItemGroup) => x.sub_total },
];
const dealerCols = (first: string, link: boolean) => [
  { title: first, render: (_: unknown, x: DealerPurchaseRow) => (link && x.dealer_id ? <Link to={`/dealers/${x.dealer_id}`}>{x.dealer}</Link> : x.dealer) },
  { title: "Purchases", align: "right" as const, dataIndex: "purchases" },
  { title: "Gross Wt", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => g(x.gross_wt) },
  { title: "Net Wt", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => g(x.net_wt) },
  { title: "Pure Wt", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => g(x.pure_wt) },
  { title: "Purchase Value with MC", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => fmtMoney(x.gross_value) },
  { title: "MC", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => fmtMoney(x.mc) },
  { title: "Tax", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => fmtMoney(x.tax) },
  { title: "Net payable", align: "right" as const, render: (_: unknown, x: DealerPurchaseRow) => <b>{fmtMoney(x.net_payable)}</b> },
];
const dealerExport = (first: string) => [
  { key: "d", title: first, kind: "text" as const, value: (x: DealerPurchaseRow) => x.dealer },
  { key: "n", title: "Purchases", kind: "int" as const, value: (x: DealerPurchaseRow) => x.purchases },
  { key: "gw", title: "Gross Wt (g)", kind: "weight" as const, value: (x: DealerPurchaseRow) => x.gross_wt },
  { key: "nw", title: "Net Wt (g)", kind: "weight" as const, value: (x: DealerPurchaseRow) => x.net_wt },
  { key: "pw", title: "Pure Wt (g)", kind: "weight" as const, value: (x: DealerPurchaseRow) => x.pure_wt },
  { key: "gv", title: "Purchase Value with MC", kind: "money" as const, value: (x: DealerPurchaseRow) => x.gross_value },
  { key: "mc", title: "MC", kind: "money" as const, value: (x: DealerPurchaseRow) => x.mc },
  { key: "tx", title: "Tax", kind: "money" as const, value: (x: DealerPurchaseRow) => x.tax },
  { key: "np", title: "Net payable", kind: "money" as const, value: (x: DealerPurchaseRow) => x.net_payable },
];

export function PurchaseReportPage() {
  const [range, setRange, ok] = useRange();
  const [f, setF] = useState<Record<string, string | number | undefined>>({});
  const { can } = useAuth();
  const { data: dealers } = useDealerOptions();
  const { data: types } = useProductTypeOptions();
  const { data: cats } = useCategoryOptions();
  const { data, error } = useReport<PurchaseReport>("purchases", { ...range, dealer_id: f.dealer_id }, ok);
  const paged = usePaged();
  const rowParams: ReportParams = { ...range, ...f, ...paged.params };
  const rows = useReport<PurchaseRows>("purchases/rows", rowParams, ok);
  const retPaged = usePaged();
  const retParams: ReportParams = { ...range, dealer_id: f.dealer_id, ...retPaged.params };
  const rets = useReport<ReturnRows>("purchases/returns", retParams, ok && can("purchase_return:read"));
  const t = data?.totals;
  const fig = data?.figures;
  const ret = data?.returns;
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  const purchaseCols = [
    dateCol<PurchaseRow>("date", "Date", (p) => p.date, fmtDate, { alwaysVisible: true }),
    { ...textCol<PurchaseRow>("no", "Purchase ID", (p) => p.receipt_no), render: (p: PurchaseRow) => <Link to={`/dealers-purchase/${p.id}/edit`}>{p.receipt_no}</Link>, alwaysVisible: true },
    textCol<PurchaseRow>("dealer", "Dealer", (p) => p.dealer),
    textCol<PurchaseRow>("inv", "Invoice No", (p) => p.invoice_no),
    textCol<PurchaseRow>("bm", "Business model", (p) => p.business_model),
    textCol<PurchaseRow>("pt", "Product type", (p) => p.product_type, { defaultHidden: true }),
    intCol<PurchaseRow>("pcs", "Pcs", (p) => p.pcs),
    weightCol<PurchaseRow>("gw", "Gross Wt", (p) => p.gross_wt),
    weightCol<PurchaseRow>("pw", "Pure Wt", (p) => p.pure_wt),
    { key: "rate", title: "Rate (min-max)", align: "right" as const, render: (p: PurchaseRow) => (p.rate_from ? (p.rate_from === p.rate_to ? fmtMoney(p.rate_from) : `${fmtMoney(p.rate_from)} – ${fmtMoney(p.rate_to ?? "0")}`) : "—"),
      exportValue: (p: PurchaseRow) => (p.rate_from ? `${p.rate_from}-${p.rate_to}` : ""), defaultHidden: true },
    moneyCol<PurchaseRow>("mc", "MC", (p) => p.mc, fmtMoney),
    moneyCol<PurchaseRow>("pv", "Purchase Value with MC", (p) => p.purchase_value, fmtMoney),
    moneyCol<PurchaseRow>("gst", "GST", (p) => p.gst, fmtMoney),
    moneyCol<PurchaseRow>("np", "Net payable", (p) => p.net_payable, fmtMoney),
    moneyCol<PurchaseRow>("paid", "Paid at purchase", (p) => p.paid_at_purchase, fmtMoney),
    moneyCol<PurchaseRow>("ov", "Outstanding value", (p) => p.outstanding_value, fmtMoney),
    weightCol<PurchaseRow>("om", "Outstanding metal", (p) => p.outstanding_metal),
    textCol<PurchaseRow>("st", "Status", (p) => (p.historical ? `${p.status} (earlier calculation)` : p.status)),
  ];
  const returnCols = [
    dateCol<ReturnRow>("date", "Date", (x) => x.date, fmtDate, { alwaysVisible: true }),
    { ...textCol<ReturnRow>("no", "Return No", (x) => x.return_no), render: (x: ReturnRow) => <Link to={`/purchase-returns/${x.id}`}>{x.return_no}</Link>, alwaysVisible: true },
    textCol<ReturnRow>("dealer", "Dealer", (x) => x.dealer),
    textCol<ReturnRow>("ref", "Purchase IDs", (x) => x.purchases),
    textCol<ReturnRow>("tags", "Products / tags", (x) => x.products, { defaultHidden: true }),
    intCol<ReturnRow>("pcs", "Pcs", (x) => x.pcs),
    weightCol<ReturnRow>("gw", "Gross Wt", (x) => x.gross_wt),
    weightCol<ReturnRow>("pw", "Pure Wt", (x) => x.pure_wt),
    moneyCol<ReturnRow>("pv", "Purchase value", (x) => x.purchase_value, fmtMoney),
    textCol<ReturnRow>("m", "Method", (x) => x.method),
    textCol<ReturnRow>("mb", "Metal basis", (x) => x.metal_basis, { defaultHidden: true }),
    weightCol<ReturnRow>("ma", "Metal adjustment", (x) => x.metal_adjustment),
    moneyCol<ReturnRow>("va", "Value adjustment", (x) => x.value_adjustment, fmtMoney),
    textCol<ReturnRow>("st", "Status", (x) => x.status),
  ];
  return (
    <ReportCard title="Purchase Report" of="branch" error={error}>
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Pick placeholder="All dealers" value={f.dealer_id} onChange={up("dealer_id")} options={opt(dealers)} />
        <Pick placeholder="All product types" value={f.product_type_id} onChange={up("product_type_id")} options={opt(types)} />
        <Pick placeholder="All categories" value={f.category_id} onChange={up("category_id")} options={opt(cats)} />
        <Pick placeholder="Business model" value={f.business_model} onChange={up("business_model")} width={150}
          options={[{ value: "Cash and Carry", label: "Cash and Carry" }, { value: "Credit", label: "Credit" }]} />
      </PeriodBar>
      <SummaryStrip title="Posted purchases (by transaction date)" items={[
        { label: "Purchases", value: t?.count ?? 0 },
        { label: "Pcs", value: fig?.pcs ?? 0 },
        { label: "Gross Wt", value: g(t?.gross_wt) },
        { label: "Pure Wt", value: g(t?.pure_wt), tone: "gold" },
        { label: "Purchase Value with MC", value: fmtMoney(t?.gross_value ?? 0) },
        { label: "MC", value: fmtMoney(fig?.mc ?? 0) },
        { label: "GST", value: fmtMoney(fig?.gst ?? 0) },
        { label: "Net payable", value: fmtMoney(t?.net_payable ?? 0), tone: "emerald" },
        { label: "Cash and Carry", value: fmtMoney(fig?.cash_and_carry ?? 0) },
        { label: "Credit", value: fmtMoney(fig?.credit ?? 0) },
      ]} />
      {!!t?.earlier_calculation && <Alert style={{ marginTop: 8 }} type="info" showIcon
        message={`${t.earlier_calculation} purchase(s) use the earlier calculation: counted and weighed, but not in Purchase Value with MC.`} />}
      <Tabs items={[
        { key: "summary", label: "Summary", children: (
          <>
            <Row gutter={12}>
              <Col xs={24} lg={12}><Bars<DealerPurchaseRow> title="Net payable by dealer" rows={data?.by_dealer ?? []} label={(x) => x.dealer} value={(x) => x.net_payable} format={(v) => fmtMoney(String(v))} /></Col>
              <Col xs={24} lg={12}><Bars<{ date: string; net_payable: string }> title="Net payable by month" rows={data?.by_month ?? []} label={(x) => monthLabel(x.date)} value={(x) => x.net_payable} format={(v) => fmtMoney(String(v))} /></Col>
            </Row>
            <Section<DealerPurchaseRow> title="By dealer" name="Purchases by dealer" range={range} rowKey={(x) => x.dealer_id ?? 0} rows={data?.by_dealer ?? []}
              columns={dealerCols("Dealer", true)} exportColumns={dealerExport("Dealer")} />
            <Row gutter={12}>
              <Col xs={24} lg={12}>
                <Section<PurchaseGroup> title="Cash and Carry vs Credit" name="Purchases by model" range={range} rowKey="business_model" rows={data?.by_business_model ?? []}
                  columns={[{ title: "Business model", dataIndex: "business_model" }, { title: "Purchases", align: "right", dataIndex: "count" },
                    { title: "Purchase Value with MC", align: "right", render: (_, x) => fmtMoney(x.gross_value) }, { title: "Net payable", align: "right", render: (_, x) => fmtMoney(x.net_payable) },
                    { title: "Pure Wt", align: "right", render: (_, x) => g(x.pure_wt) }]}
                  exportColumns={[{ key: "m", title: "Business model", kind: "text", value: (x) => x.business_model }, { key: "c", title: "Purchases", kind: "int", value: (x) => x.count },
                    { key: "gv", title: "Purchase Value with MC", kind: "money", value: (x) => x.gross_value }, { key: "np", title: "Net payable", kind: "money", value: (x) => x.net_payable },
                    { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (x) => x.pure_wt }]} />
              </Col>
              <Col xs={24} lg={12}>
                <Section<{ date: string; count: number; gross_value: string; net_payable: string }> title="By month" name="Purchases by month" range={range} rowKey="date" rows={data?.by_month ?? []}
                  columns={[{ title: "Month", render: (_, x) => monthLabel(x.date) }, { title: "Purchases", align: "right", dataIndex: "count" },
                    { title: "Purchase Value with MC", align: "right", render: (_, x) => fmtMoney(x.gross_value) }, { title: "Net payable", align: "right", render: (_, x) => fmtMoney(x.net_payable) }]}
                  exportColumns={[{ key: "m", title: "Month", kind: "text", value: (x) => x.date.slice(0, 7) }, { key: "c", title: "Purchases", kind: "int", value: (x) => x.count },
                    { key: "gv", title: "Purchase Value with MC", kind: "money", value: (x) => x.gross_value }, { key: "np", title: "Net payable", kind: "money", value: (x) => x.net_payable }]} />
              </Col>
            </Row>
            <Section<DealerPurchaseRow> title="By product type" name="Purchases by product type" range={range} rowKey={(x) => x.dealer_id ?? 0} rows={data?.by_product_type ?? []}
              columns={dealerCols("Product type", false)} exportColumns={dealerExport("Product type")} />
            <Row gutter={12}>
              <Col xs={24} lg={12}>
                <Section<PurchaseItemGroup> title="By category" name="Purchases by category" range={range} rowKey="key" rows={data?.by_category ?? []}
                  note="From the purchases' lines; Line value only for purchases with the current calculation." columns={itemGroupCols} exportColumns={itemGroupExport} />
              </Col>
              <Col xs={24} lg={12}>
                <Section<PurchaseItemGroup> title="By subcategory" name="Purchases by subcategory" range={range} rowKey="key" rows={data?.by_subcategory ?? []}
                  columns={itemGroupCols} exportColumns={itemGroupExport} />
              </Col>
            </Row>
          </>
        ) },
        { key: "rows", label: `Purchases (${rows.data?.total ?? 0})`, children: (
          <PagedTable<PurchaseRow> name="Purchases" rowKey="id" columns={purchaseCols} rows={rows.data?.items ?? []} total={rows.data?.total ?? 0}
            loading={rows.isFetching} paged={paged} idOf={(p) => p.id} searchPlaceholder="Search Purchase ID, invoice, dealer…"
            fetchPage={(page, size) => fetchReport<PurchaseRows>("purchases/rows", { ...rowParams, page, page_size: size })} />
        ) },
        ...(ret ? [{ key: "returns", label: `Purchase Returns (${rets.data?.total ?? 0})`, children: (
          <>
            <Typography.Paragraph type="secondary">Active return notes dated in the period, shown separately: they are not subtracted from the purchases. What the dealer owes for them is in the dealer ledger.</Typography.Paragraph>
            <SummaryStrip items={[{ label: "Notes", value: rets.data?.count ?? 0 }, { label: "Pcs", value: rets.data?.pcs ?? 0 },
              { label: "Gross Wt", value: g(rets.data?.gross_wt) }, { label: "Purchase value", value: fmtMoney(rets.data?.purchase_value ?? 0) },
              { label: "Metal adjustment", value: g(rets.data?.metal_adjustment) }, { label: "Value adjustment", value: fmtMoney(rets.data?.value_adjustment ?? 0) }]} />
            <PagedTable<ReturnRow> name="Purchase returns" rowKey="id" columns={returnCols} rows={rets.data?.items ?? []} total={rets.data?.total ?? 0}
              loading={rets.isFetching} paged={retPaged} idOf={(x) => x.id} searchPlaceholder="Search return no, Purchase ID, tag…"
              fetchPage={(page, size) => fetchReport<ReturnRows>("purchases/returns", { ...retParams, page, page_size: size })} />
            <Section<DealerReturnRow> title="Returns by dealer" name="Purchase returns by dealer" range={range} rowKey="dealer_id" rows={ret.by_dealer}
              columns={[
                { title: "Dealer", dataIndex: "dealer" }, { title: "Notes", align: "right", dataIndex: "notes" }, { title: "Pcs", align: "right", dataIndex: "pcs" },
                { title: "Gross Wt", align: "right", render: (_, x) => g(x.gross_wt) }, { title: "Pure Wt", align: "right", render: (_, x) => g(x.pure_wt) },
                { title: "Purchase value", align: "right", render: (_, x) => fmtMoney(x.purchase_value) },
                { title: "Value returned", align: "right", render: (_, x) => fmtMoney(x.value_returned) },
                { title: "Metal returned", align: "right", render: (_, x) => g(x.metal_returned) },
              ]}
              exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (x) => x.dealer }, { key: "n", title: "Notes", kind: "int", value: (x) => x.notes },
                { key: "p", title: "Pcs", kind: "int", value: (x) => x.pcs }, { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (x) => x.gross_wt },
                { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (x) => x.pure_wt }, { key: "pv", title: "Purchase value", kind: "money", value: (x) => x.purchase_value },
                { key: "vr", title: "Value returned", kind: "money", value: (x) => x.value_returned }, { key: "mr", title: "Metal returned (g)", kind: "weight", value: (x) => x.metal_returned }]} />
          </>
        ) }] : []),
      ]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Dealer ledger
export function DealerLedgerReportPage() {
  const [range, setRange, ok] = useRange();
  const [dealer, setDealer] = useState<number | undefined>();
  const { data: dealers } = useDealerOptions();
  const { data, error } = useReport<DealerLedgerReport>("dealer-ledger", { ...range, dealer_id: dealer }, ok);
  const bal = (v: string, kind: "value" | "metal") => <span style={{ color: balanceColor(v) }}>{balanceText(v, kind)}</span>;
  const t = data?.totals;
  return (
    <ReportCard title="Dealer Ledger" of="shop" error={error}>
      <PeriodBar range={range} onChange={setRange} onReset={() => setDealer(undefined)}>
        <Pick placeholder="All dealers" value={dealer} onChange={(v) => setDealer(v as number | undefined)} options={opt(dealers)} width={220} />
      </PeriodBar>
      <Typography.Paragraph type="secondary">
        Every dealer with a balance or entries, from the same ledger as Dealer Details → Transactions (posting date).
        Cr = the shop owes the dealer; Dr = the dealer owes the shop. Open a dealer for its entries with running balances.
        Current balance is today's (the whole ledger), whatever the period.
      </Typography.Paragraph>
      {t && <SummaryStrip title="All dealers" items={[
        { label: "Brought forward", value: <>{bal(t.brought_forward_value, "value")} · {bal(t.brought_forward_metal, "metal")}</> },
        { label: "Debit", value: <>{fmtMoney(t.debit_value)} · {g(t.debit_metal)}</> },
        { label: "Credit", value: <>{fmtMoney(t.credit_value)} · {g(t.credit_metal)}</> },
        { label: "Closing", value: <>{bal(t.closing_value, "value")} · {bal(t.closing_metal, "metal")}</>, tone: "emerald" },
        { label: "Current balance", value: <>{bal(t.current_value, "value")} · {bal(t.current_metal, "metal")}</>, tone: "gold" },
      ]} />}
      <Section<DealerLedgerRow> title="Dealers" name="Dealer ledger" range={range} rowKey="dealer_id" rows={data?.items ?? []}
        columns={[
          { title: "Dealer", render: (_, x) => <Link to={`/dealers/${x.dealer_id}?tab=transactions`}>{x.dealer}</Link> },
          { title: "Code", dataIndex: "code" },
          { title: "", render: (_, x) => <Link className="no-print" to={`/reports/dealer-ledger-account?dealer_id=${x.dealer_id}`}>Ledger Account</Link> },
          { title: "B/F value", align: "right", render: (_, x) => bal(x.brought_forward_value, "value") },
          { title: "Debit", align: "right", render: (_, x) => fmtMoney(x.debit_value) },
          { title: "Credit", align: "right", render: (_, x) => fmtMoney(x.credit_value) },
          { title: "Closing value", align: "right", render: (_, x) => <b>{bal(x.closing_value, "value")}</b> },
          { title: "B/F metal", align: "right", render: (_, x) => bal(x.brought_forward_metal, "metal") },
          { title: "Debit metal", align: "right", render: (_, x) => g(x.debit_metal) },
          { title: "Credit metal", align: "right", render: (_, x) => g(x.credit_metal) },
          { title: "Closing metal", align: "right", render: (_, x) => <b>{bal(x.closing_metal, "metal")}</b> },
          { title: "Entries", align: "right", dataIndex: "entries" },
          { title: "Current value", align: "right", render: (_, x) => bal(x.current_value, "value") },
          { title: "Current metal", align: "right", render: (_, x) => bal(x.current_metal, "metal") },
        ]}
        exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (x) => x.dealer }, { key: "c", title: "Code", kind: "text", value: (x) => x.code },
          { key: "bfv", title: "B/F value (+Cr / -Dr)", kind: "money", value: (x) => x.brought_forward_value },
          { key: "dv", title: "Debit", kind: "money", value: (x) => x.debit_value }, { key: "cv", title: "Credit", kind: "money", value: (x) => x.credit_value },
          { key: "clv", title: "Closing value (+Cr / -Dr)", kind: "money", value: (x) => x.closing_value },
          { key: "bfm", title: "B/F metal g (+Cr / -Dr)", kind: "weight", value: (x) => x.brought_forward_metal },
          { key: "dm", title: "Debit metal (g)", kind: "weight", value: (x) => x.debit_metal }, { key: "cm", title: "Credit metal (g)", kind: "weight", value: (x) => x.credit_metal },
          { key: "clm", title: "Closing metal g (+Cr / -Dr)", kind: "weight", value: (x) => x.closing_metal },
          { key: "e", title: "Entries", kind: "int", value: (x) => x.entries },
          { key: "cuv", title: "Current value (+Cr / -Dr)", kind: "money", value: (x) => x.current_value },
          { key: "cum", title: "Current metal g (+Cr / -Dr)", kind: "weight", value: (x) => x.current_metal }]} />
      {!!data?.by_branch.length && <Section<DealerBranchRow> title={<>Entries by branch <InfoTip text="Parts of the one balance with each dealer, by the branch where the entry was made. Pay the balance above, never the total of one branch." /></>}
        name="Dealer ledger by branch" range={range} rowKey="branch" rows={data.by_branch}
        columns={[{ title: "Branch", dataIndex: "branch" }, { title: "Entries", align: "right", dataIndex: "entries" },
          { title: "Debit", align: "right", render: (_, x) => fmtMoney(x.debit_value) }, { title: "Credit", align: "right", render: (_, x) => fmtMoney(x.credit_value) },
          { title: "Debit metal", align: "right", render: (_, x) => g(x.debit_metal) }, { title: "Credit metal", align: "right", render: (_, x) => g(x.credit_metal) }]}
        exportColumns={[{ key: "b", title: "Branch", kind: "text", value: (x) => x.branch }, { key: "e", title: "Entries", kind: "int", value: (x) => x.entries },
          { key: "dv", title: "Debit", kind: "money", value: (x) => x.debit_value }, { key: "cv", title: "Credit", kind: "money", value: (x) => x.credit_value },
          { key: "dm", title: "Debit metal (g)", kind: "weight", value: (x) => x.debit_metal }, { key: "cm", title: "Credit metal (g)", kind: "weight", value: (x) => x.credit_metal }]} />}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Expense report
export function ExpenseReportPage() {
  const [range, setRange, ok] = useRange();
  const [category, setCategory] = useState<number | undefined>();
  const [sub, setSub] = useState<number | undefined>();
  const { data: cats } = useCategories();
  const { data: subs } = useSubcategories();
  const drill = (x: ExpenseGroupRow) => `/expenses?${new URLSearchParams({ ...range, category_id: String(x.category_id),
    ...(x.subcategory_id ? { subcategory_id: String(x.subcategory_id) } : {}) })}`;
  const { data, error } = useReport<ExpenseReport>("expenses", { ...range, category_id: category, subcategory_id: sub }, ok);
  return (
    <ReportCard title="Expense Report" of="branch" error={error}>
      <PeriodBar range={range} onChange={setRange} onReset={() => { setCategory(undefined); setSub(undefined); }}>
        <Select allowClear placeholder="All categories" style={{ width: 200 }} value={category} showSearch optionFilterProp="label"
          options={(cats ?? []).map((c) => ({ value: c.id, label: c.name }))} onChange={(v) => { setCategory(v); setSub(undefined); }} />
        <Select allowClear placeholder="All subcategories" style={{ width: 200 }} value={sub} showSearch optionFilterProp="label" disabled={!category}
          options={(subs ?? []).filter((s) => s.category.id === category).map((s) => ({ value: s.id, label: s.name }))} onChange={setSub} />
      </PeriodBar>
      <SummaryStrip title="Active expenses (by expense date)" items={[
        { label: "Expenses", value: data?.count ?? 0 },
        { label: "Amount", value: fmtMoney(data?.amount ?? 0), tone: "emerald" },
        ...(data?.by_mode ?? []).map((m) => ({ label: m.mode, value: fmtMoney(m.amount) })),
      ]} />
      <Section<ExpenseGroupRow> title="By category and subcategory" name="Expenses by category" range={range}
        rowKey={(x) => `${x.category_id}-${x.subcategory_id ?? (x.subcategory ? "none" : "total")}`} rows={data?.by_category ?? []}
        columns={[
          { title: "Category", render: (_, x) => (x.subcategory ? <span style={{ paddingLeft: 20 }}>{x.subcategory}</span> : <b>{x.category}</b>) },
          { title: "Expenses", align: "right", dataIndex: "count" },
          { title: "Amount", align: "right", render: (_, x) => (x.subcategory ? fmtMoney(x.amount) : <b>{fmtMoney(x.amount)}</b>) },
          { title: "% of total", align: "right", render: (_, x) => `${x.pct} %` },
          { title: "", render: (_, x) => <Link to={drill(x)}>Expenses</Link> },
        ]}
        exportColumns={[{ key: "c", title: "Category", kind: "text", value: (x) => x.category },
          { key: "s", title: "Subcategory", kind: "text", value: (x) => x.subcategory || "(category total)" },
          { key: "n", title: "Expenses", kind: "int", value: (x) => x.count }, { key: "a", title: "Amount", kind: "money", value: (x) => x.amount },
          { key: "p", title: "% of total", kind: "number", value: (x) => x.pct }]} />
      <Row gutter={12}>
        <Col xs={24} lg={12}>
          <Bars<ExpenseGroupRow> title="By category" rows={(data?.by_category ?? []).filter((x) => !x.subcategory)} label={(x) => x.category}
            value={(x) => x.amount} format={(v) => fmtMoney(String(v))} />
        </Col>
        <Col xs={24} lg={12}>
          <Section<{ mode: string; amount: string }> title="By Paid To" name="Expenses by paid to" range={range} rowKey="mode" rows={data?.by_paid_to ?? []}
            columns={[{ title: "Paid To", dataIndex: "mode" }, { title: "Amount", align: "right", render: (_, x) => fmtMoney(x.amount) }]}
            exportColumns={[{ key: "p", title: "Paid To", kind: "text", value: (x) => x.mode }, { key: "a", title: "Amount", kind: "money", value: (x) => x.amount }]} />
        </Col>
      </Row>
      <Section<{ month: string; count: number; amount: string }> title="By month" name="Expenses by month" range={range} rowKey="month" rows={data?.by_month ?? []}
        columns={[{ title: "Month", render: (_, x) => dayjs(`${x.month}-01`).format("MMM YYYY") }, { title: "Expenses", align: "right", dataIndex: "count" },
          { title: "Amount", align: "right", render: (_, x) => fmtMoney(x.amount) }]}
        exportColumns={[{ key: "m", title: "Month", kind: "text", value: (x) => x.month }, { key: "n", title: "Expenses", kind: "int", value: (x) => x.count },
          { key: "a", title: "Amount", kind: "money", value: (x) => x.amount }]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Profit & Loss
const GST_LINES: Record<GstCostRow["line"], string> = {
  in_cost: "GST in cost of goods sold", not_recoverable: "GST not recoverable", gifts: "Gifts given", expenses: "Operating expenses",
  interest: "GST interest and late fee",
  transfer_loss: "Stock lost in transfer",
};

export function ProfitLossPage() {
  const [range, setRange, ok] = useRange();
  const { can } = useAuth();
  const { data: d, error } = useReport<ProfitLoss>("profit-loss", { ...range }, ok);
  const line = (label: ReactNode, value: ReactNode, opts: { bold?: boolean; indent?: boolean; muted?: boolean; key?: string } = {}) => (
    <Row key={opts.key} style={{ padding: "6px 0", borderBottom: "1px solid #EEE9DE" }}>
      <Col flex="auto" style={{ paddingLeft: opts.indent ? 20 : 0, fontWeight: opts.bold ? 700 : 400, color: opts.muted ? "#7C8A83" : undefined }}>{label}</Col>
      <Col style={{ fontWeight: opts.bold ? 700 : 400, color: opts.muted ? "#7C8A83" : undefined }}>{value}</Col>
    </Row>
  );
  const anyGst = (d?.by_month ?? []).some((m) => Number(m.gst_in_cost) || Number(m.gst_not_recoverable) || Number(m.gst_interest));
  const anyLoss = (d?.by_month ?? []).some((m) => Number(m.transfer_loss));
  const itemsOf = (b: IncompleteBill) => (d?.incomplete_items ?? []).filter((i) => i.sale_id === b.sale_id);
  return (
    <ReportCard title="Profit & Loss (management report)" of="branch" error={error}>
      <PeriodBar range={range} onChange={setRange} />
      {d && !d.is_complete && <Alert type="warning" showIcon message="Incomplete profit" description={d.warning} style={{ marginBottom: 12 }} />}
      {d && (
        <Row gutter={24}>
          <Col xs={24} lg={13}>
            <Card size="small" title={`${fmtDate(d.period.date_from)} to ${fmtDate(d.period.date_to)}`}>
              {line("Gross sales, excluding GST", fmtMoney(d.gross_sales))}
              {line("Less: discounts", `− ${fmtMoney(d.discount)}`, { indent: true })}
              {line(`Net sales, excluding GST (${d.bills} bills)`, fmtMoney(d.net_sales), { bold: true })}
              {line("GST collected (not income)", fmtMoney(d.gst), { indent: true, muted: true })}
              {d.incomplete_bills > 0 && line(`Less: bills with unknown / unreliable cost (${d.incomplete_bills})`, `− ${fmtMoney(d.incomplete_net_sales)}`, { indent: true })}
              {line(`Net sales with known cost (${d.known_bills} bills)`, fmtMoney(d.known_net_sales))}
              {line("Cost of items sold (recorded Purchase Value)", `− ${fmtMoney(d.known_cost)}`, { indent: true })}
              {Number(d.gst_in_cost) !== 0 && line("GST in cost of goods sold", `− ${fmtMoney(d.gst_in_cost)}`, { indent: true })}
              {line(<>Gross profit{d.gross_margin_pct !== null ? ` (${d.gross_margin_pct} %)` : ""}</>, fmtMoney(d.gross_profit), { bold: true })}
              {Number(d.gst_not_recoverable) !== 0 && line("GST not recoverable", `− ${fmtMoney(d.gst_not_recoverable)}`)}
              {Number(d.gst_interest) !== 0 && line("GST interest and late fee", `− ${fmtMoney(d.gst_interest)}`)}
              {Number(d.gst_interest_elsewhere) !== 0 && line("GST interest and late fee of the registration: only in All branches", fmtMoney(d.gst_interest_elsewhere), { muted: true })}
              {line("Operating expenses", `− ${fmtMoney(d.expenses)}`)}
              {d.expenses_by_category.map((e) => line(e.category, fmtMoney(e.amount), { indent: true, muted: true, key: e.category }))}
              {(Number(d.gifts_given) !== 0 || d.gifts_unknown.length > 0) && line("Gifts given (silver pieces from stock, at cost)", `− ${fmtMoney(d.gifts_given)}`)}
              {(Number(d.transfer_loss) !== 0 || d.transfer_loss_unknown.length > 0) && line("Stock lost in transfer (at cost)", `− ${fmtMoney(d.transfer_loss)}`)}
              {Number(d.scheme_costs) !== 0 && <>
                {line("Savings scheme costs", `− ${fmtMoney(d.scheme_costs)}`)}
                {line("Benefits (bonus and offer at closure)", fmtMoney(d.scheme_benefits), { indent: true, muted: true })}
                {line("Weight rate difference at use (a gain is negative)", fmtMoney(d.scheme_rate_difference), { indent: true, muted: true })}
                {line("Rounding of grams to rupees", fmtMoney(d.scheme_rounding), { indent: true, muted: true })}
              </>}
              {line(d.is_complete ? "Net operating profit" : "Net operating profit (known-cost bills only)",
                <span style={{ color: Number(d.net_profit) < 0 ? "#cf1322" : "#047857" }}>{fmtMoney(d.net_profit)}</span>, { bold: true })}
              {line("Operating margin", pct(d.operating_margin_pct), { indent: true, muted: true })}
              {!!d.own_product_takebacks && line(`Own products taken back in exchange (${d.own_product_takebacks}): stock, not income or loss`,
                fmtMoney(d.own_product_takeback_value), { muted: true })}
            </Card>
          </Col>
          <Col xs={24} lg={11}>
            <Card size="small" title="What this report includes">
              <ul style={{ paddingLeft: 18, margin: 0 }}>{d.notes.map((n) => <li key={n} style={{ marginBottom: 6 }}>{n}</li>)}</ul>
            </Card>
          </Col>
        </Row>
      )}
      {d && (
        <>
          <Bars<PLMonth> title="Gross profit by month (known-cost bills)" rows={d.by_month} label={(m) => monthLabel(m.month)}
            value={(m) => m.gross_profit} format={(v) => fmtMoney(String(v))} />
          <Section<PLMonth> title="Monthly trend" name="PL by month" range={range} rowKey="month" rows={d.by_month}
            columns={[{ title: "Month", render: (_, m) => monthLabel(m.month) },
              { title: "Net sales", align: "right", render: (_, m) => fmtMoney(m.net_sales) },
              { title: "Known-cost sales", align: "right", render: (_, m) => fmtMoney(m.known_net_sales) },
              { title: "Cost", align: "right", render: (_, m) => fmtMoney(m.known_cost) },
              ...(anyGst ? [{ title: "GST in cost", align: "right" as const, render: (_: unknown, m: PLMonth) => fmtMoney(m.gst_in_cost) }] : []),
              { title: "Gross profit", align: "right", render: (_, m) => fmtMoney(m.gross_profit) },
              { title: "GP %", align: "right", render: (_, m) => pct(m.gross_margin_pct) },
              ...(anyGst ? [{ title: "GST not recoverable", align: "right" as const, render: (_: unknown, m: PLMonth) => fmtMoney(m.gst_not_recoverable) },
                { title: "GST interest and late fee", align: "right" as const, render: (_: unknown, m: PLMonth) => fmtMoney(m.gst_interest) }] : []),
              { title: "Expenses", align: "right", render: (_, m) => fmtMoney(m.expenses) },
              { title: "Gifts given", align: "right", render: (_, m) => fmtMoney(m.gifts_given) },
              ...(anyLoss ? [{ title: "Stock lost in transfer", align: "right" as const, render: (_: unknown, m: PLMonth) => fmtMoney(m.transfer_loss) }] : []),
              { title: "Scheme costs", align: "right", render: (_, m) => fmtMoney(m.scheme_costs) },
              { title: "Net profit", align: "right", render: (_, m) => <b>{fmtMoney(m.net_profit)}</b> },
              { title: "Margin %", align: "right", render: (_, m) => pct(m.operating_margin_pct) },
              { title: "Bills left out", align: "right", dataIndex: "incomplete_bills" }]}
            exportColumns={[{ key: "m", title: "Month", kind: "text", value: (m) => m.month },
              { key: "ns", title: "Net sales", kind: "money", value: (m) => m.net_sales }, { key: "ks", title: "Known-cost sales", kind: "money", value: (m) => m.known_net_sales },
              { key: "c", title: "Cost", kind: "money", value: (m) => m.known_cost },
              { key: "gc", title: "GST in cost", kind: "money", value: (m) => m.gst_in_cost }, { key: "gl", title: "GST not recoverable", kind: "money", value: (m) => m.gst_not_recoverable },
              { key: "gi", title: "GST interest and late fee", kind: "money", value: (m) => m.gst_interest },
              { key: "gp", title: "Gross profit", kind: "money", value: (m) => m.gross_profit },
              { key: "gm", title: "GP %", kind: "number", value: (m) => m.gross_margin_pct }, { key: "e", title: "Expenses", kind: "money", value: (m) => m.expenses },
              { key: "g", title: "Gifts given", kind: "money", value: (m) => m.gifts_given },
              ...(anyLoss ? [{ key: "tl", title: "Stock lost in transfer", kind: "money" as const, value: (m: PLMonth) => m.transfer_loss }] : []),
              { key: "sc", title: "Scheme costs", kind: "money", value: (m) => m.scheme_costs },
              { key: "np", title: "Net profit", kind: "money", value: (m) => m.net_profit }, { key: "om", title: "Margin %", kind: "number", value: (m) => m.operating_margin_pct },
              { key: "ib", title: "Bills left out", kind: "int", value: (m) => m.incomplete_bills }]} />
          <Section<PLCategory> title="Gross profit by category (known-cost bills)" name="PL by category" range={range} rowKey="category" rows={d.by_category}
            note="Item line values less their recorded Purchase Value and GST in cost. Bill discounts are not spread over categories, so the total can differ from the gross profit above by those discounts."
            columns={[{ title: "Category", dataIndex: "category" }, { title: "Items", align: "right", dataIndex: "items" },
              { title: "Line value", align: "right", render: (_, c) => fmtMoney(c.value) }, { title: "Cost", align: "right", render: (_, c) => fmtMoney(c.cost) },
              { title: "Gross profit", align: "right", render: (_, c) => <b>{fmtMoney(c.gross_profit)}</b> }, { title: "GP %", align: "right", render: (_, c) => pct(c.margin_pct) }]}
            exportColumns={[{ key: "c", title: "Category", kind: "text", value: (c) => c.category }, { key: "i", title: "Items", kind: "int", value: (c) => c.items },
              { key: "v", title: "Line value", kind: "money", value: (c) => c.value }, { key: "co", title: "Cost", kind: "money", value: (c) => c.cost },
              { key: "gp", title: "Gross profit", kind: "money", value: (c) => c.gross_profit }, { key: "gm", title: "GP %", kind: "number", value: (c) => c.margin_pct }]} />
        </>
      )}
      {d && d.gst_costs.length > 0 && (
        <Section<GstCostRow> title="GST that became a cost" name="PL GST in cost" range={range} rowKey={(x) => `${x.line}-${x.day}-${x.document_id ?? x.sale_id}-${x.about}`} rows={d.gst_costs}
          note="Every amount of GST in the figures above that the shop can never claim back. A minus is GST that turned out to be claimable after all."
          columns={[{ title: "Date", render: (_, x) => fmtDate(x.day) }, { title: "Line of the report", render: (_, x) => GST_LINES[x.line] },
            { title: "About", render: (_, x) => (x.sale_id && can("sale:read") ? <Link to={`/sales/${x.sale_id}`}>{x.about}</Link> : x.about) },
            { title: "Supplier", render: (_, x) => [x.supplier, x.doc_no].filter(Boolean).join(" · ") },
            { title: "GST", align: "right", render: (_, x) => fmtMoney(x.amount) }]}
          exportColumns={[{ key: "d", title: "Date", kind: "date", value: (x) => x.day }, { key: "l", title: "Line of the report", kind: "text", value: (x) => GST_LINES[x.line] },
            { key: "a", title: "About", kind: "text", value: (x) => x.about }, { key: "s", title: "Supplier", kind: "text", value: (x) => x.supplier },
            { key: "n", title: "Invoice", kind: "text", value: (x) => x.doc_no }, { key: "g", title: "GST", kind: "money", value: (x) => x.amount }]} />
      )}
      {d && d.incomplete.length > 0 && (
        <Section<IncompleteBill> title="Bills left out of the profit" name="PL incomplete cost" range={range} rowKey="sale_id" rows={d.incomplete}
          note="These bills are in Net sales but not in the profit: an item's acquisition cost is unknown, or the item was taken back as our own product and its cost is still from its first purchase (ERP-DEV-077). Their cost is never taken as 0."
          columns={[
            { title: "Bill Date", render: (_, b) => fmtDate(b.bill_date) },
            { title: "Bill No", render: (_, b) => (can("sale:read") ? <Link to={`/sales/${b.sale_id}`}>{b.bill_no}</Link> : b.bill_no) },
            { title: "Customer", dataIndex: "party_name" },
            { title: "Net sales", align: "right", render: (_, b) => fmtMoney(b.taxable) },
            { title: "Items affected", render: (_, b) => itemsOf(b).map((i: IncompleteItem) => (
              <div key={`${i.tag_number}-${i.item_name}`}>{i.tag_number || i.item_name}: {i.reason}</div>)) },
          ]}
          exportColumns={[{ key: "d", title: "Bill Date", kind: "date", value: (b) => b.bill_date }, { key: "n", title: "Bill No", kind: "text", value: (b) => b.bill_no },
            { key: "c", title: "Customer", kind: "text", value: (b) => b.party_name }, { key: "t", title: "Net sales", kind: "money", value: (b) => b.taxable },
            { key: "i", title: "Items affected", kind: "text", value: (b) => itemsOf(b).map((i) => `${i.tag_number || i.item_name}: ${i.reason}`).join("; ") }]} />
      )}
    </ReportCard>
  );
}
