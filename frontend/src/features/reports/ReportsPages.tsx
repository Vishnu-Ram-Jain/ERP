import { type ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, Col, DatePicker, Row, Segmented, Select, Space, Table, Typography } from "antd";
import { DownloadOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { SummaryStrip } from "@/components/SummaryStrip";
import { type ExportColumn, exportFileName, saveFile, workbookBytes } from "@/core/listExport";
import type { ModeRow, ProductRow, PurchaseGroup } from "@/features/dashboard/api";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { useCategories, useSubcategories } from "@/features/expenses/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import {
  type DealerLedgerReport, type DealerLedgerRow, type DealerPurchaseRow, type DealerReturnRow, type EmployeeRow,
  type ExpenseGroupRow, type ExpenseReport, type IncompleteBill, type IncompleteItem, type ProfitLoss, type PurchaseReport,
  type RevenueRow, type SalesReport, useReport,
} from "./api";
import { PRESETS, type Range, periodError } from "./reportRules";

const g = (v: string | null | undefined) => `${Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} g`;

// ------------------------------------------------------------------ shared pieces
function useRange(): [Range, (r: Range) => void] {
  return useState<Range>(PRESETS.thisMonth(dayjs().format("YYYY-MM-DD")));
}

function PeriodBar({ range, onChange, children }: { range: Range; onChange: (r: Range) => void; children?: ReactNode }) {
  const today = dayjs().format("YYYY-MM-DD");
  const err = periodError(range, today);
  return (
    <Space direction="vertical" style={{ width: "100%", marginBottom: 8 }}>
      <Space wrap>
        <DatePicker.RangePicker format="DD-MM-YYYY" allowClear={false} status={err ? "error" : undefined}
          value={[dayjs(range.date_from), dayjs(range.date_to)]} disabledDate={(d) => d.isAfter(dayjs(), "day")}
          onChange={(r) => r?.[0] && r?.[1] && onChange({ date_from: r[0].format("YYYY-MM-DD"), date_to: r[1].format("YYYY-MM-DD") })} />
        <Segmented
          options={[{ value: "today", label: "Today" }, { value: "thisMonth", label: "This month" },
            { value: "lastMonth", label: "Last month" }, { value: "thisFy", label: "This FY" }]}
          value={(Object.keys(PRESETS) as (keyof typeof PRESETS)[]).find((k) => {
            const p = PRESETS[k](today);
            return p.date_from === range.date_from && p.date_to === range.date_to;
          }) ?? ""}
          onChange={(k) => onChange(PRESETS[k as keyof typeof PRESETS](today))} />
        {children}
      </Space>
      {err && <Alert type="error" showIcon message={err} />}
    </Space>
  );
}

function ExcelButton<T>({ name, columns, rows, range }: { name: string; columns: ExportColumn<T>[]; rows: T[]; range: Range }) {
  const { message } = App.useApp();
  return (
    <Button size="small" icon={<DownloadOutlined />} disabled={!rows.length} onClick={() => {
      try {
        saveFile(workbookBytes(name.slice(0, 31), columns, rows), exportFileName(`${name} ${range.date_from} to ${range.date_to}`, "All"));
      } catch (e) {
        message.error(errorMessage(e, "Could not download."));
      }
    }}>Excel</Button>
  );
}

function Section<T extends object>({ title, note, name, rows, columns, exportColumns, range, rowKey, summary }: {
  title: string; note?: ReactNode; name: string; rows: T[]; columns: ColumnsType<T>; exportColumns: ExportColumn<T>[];
  range: Range; rowKey: string | ((r: T) => string | number); summary?: () => ReactNode;
}) {
  return (
    <Card size="small" title={title} extra={<ExcelButton name={name} columns={exportColumns} rows={rows} range={range} />} style={{ marginTop: 12 }}>
      {note && <Typography.Paragraph type="secondary" style={{ marginTop: -4 }}>{note}</Typography.Paragraph>}
      <Table<T> size="small" rowKey={rowKey} columns={columns} dataSource={rows} pagination={rows.length > 50 ? { pageSize: 50 } : false}
        summary={summary} scroll={{ x: true }} />
    </Card>
  );
}

function ReportCard({ title, children, error }: { title: string; children: ReactNode; error?: unknown }) {
  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>{title}</Typography.Title>
      {children}
      {error ? <Alert style={{ marginTop: 12 }} type="error" showIcon message={errorMessage(error, "Could not load the report.")} /> : null}
    </Card>
  );
}

// ------------------------------------------------------------------ Sales report
export function SalesReportPage() {
  const [range, setRange] = useRange();
  const [group, setGroup] = useState<"day" | "month">("day");
  const ok = !periodError(range, dayjs().format("YYYY-MM-DD"));
  const { data, isFetching, error } = useReport<SalesReport>("sales", { ...range, group }, ok);
  const r = data?.revenue;
  const c = data?.collections_total;
  return (
    <ReportCard title="Sales Report" error={error}>
      <PeriodBar range={range} onChange={setRange}>
        <Segmented value={group} onChange={(v) => setGroup(v as "day" | "month")} options={[{ value: "day", label: "Daily" }, { value: "month", label: "Monthly" }]} />
      </PeriodBar>
      <SummaryStrip title="Revenue (by bill date)" items={[
        { label: "Bills", value: r?.bills ?? 0 },
        { label: "Net sales (excl. GST)", value: fmtMoney(r?.taxable ?? 0), tone: "emerald" },
        { label: "GST", value: fmtMoney(r?.gst ?? 0) },
        { label: "Bill total", value: fmtMoney(r?.bill_total ?? 0) },
        { label: "Discount", value: fmtMoney(r?.discount ?? 0) },
        { label: "Exchange applied", value: fmtMoney(r?.exchange_applied ?? 0) },
        { label: "Net payable", value: fmtMoney(r?.net_payable ?? 0), tone: "gold" },
      ]} />
      <SummaryStrip title="Collections (by payment date)" items={[
        { label: "Received", value: fmtMoney(c?.received ?? 0), tone: "emerald" },
        { label: "Refunded", value: fmtMoney(c?.paid ?? 0) },
        { label: "Net", value: fmtMoney(c?.net ?? 0) },
        { label: "Outstanding on these bills", value: fmtMoney(data?.summary.outstanding ?? 0) },
      ]} />
      <Section<RevenueRow> title={group === "day" ? "Revenue by day" : "Revenue by month"} name="Sales by period" range={range} rowKey="period"
        rows={data?.by_period ?? []}
        columns={[
          { title: group === "day" ? "Date" : "Month", render: (_, x) => (group === "day" ? fmtDate(x.period) : dayjs(`${x.period}-01`).format("MMM YYYY")) },
          { title: "Bills", align: "right", dataIndex: "bills" },
          { title: "Net sales (excl. GST)", align: "right", render: (_, x) => fmtMoney(x.taxable) },
          { title: "GST", align: "right", render: (_, x) => fmtMoney(x.gst) },
          { title: "Bill total", align: "right", render: (_, x) => fmtMoney(x.bill_total) },
          { title: "Exchange applied", align: "right", render: (_, x) => fmtMoney(x.exchange_applied) },
          { title: "Net payable", align: "right", render: (_, x) => fmtMoney(x.net_payable) },
        ]}
        exportColumns={[{ key: "p", title: group === "day" ? "Date" : "Month", kind: group === "day" ? "date" : "text", value: (x) => x.period },
          { key: "b", title: "Bills", kind: "int", value: (x) => x.bills },
          ...(["taxable", "gst", "bill_total", "exchange_applied", "net_payable"] as const).map((k) => ({
            key: k, title: { taxable: "Net sales (excl. GST)", gst: "GST", bill_total: "Bill total", exchange_applied: "Exchange applied", net_payable: "Net payable" }[k],
            kind: "money" as const, value: (x: RevenueRow) => x[k] }))]}
      />
      <Row gutter={12}>
        <Col xs={24} lg={12}>
          <Section<ProductRow> title="By category" name="Sales by category" range={range} rowKey="category" rows={data?.summary.by_product ?? []}
            columns={[{ title: "Category", dataIndex: "category" }, { title: "Pieces", align: "right", dataIndex: "pieces" },
              { title: "Net Wt", align: "right", render: (_, x) => g(x.net_wt) }, { title: "Sale value", align: "right", render: (_, x) => fmtMoney(x.value) }]}
            exportColumns={[{ key: "c", title: "Category", kind: "text", value: (x) => x.category }, { key: "p", title: "Pieces", kind: "int", value: (x) => x.pieces },
              { key: "w", title: "Net Wt (g)", kind: "weight", value: (x) => x.net_wt }, { key: "v", title: "Sale value", kind: "money", value: (x) => x.value }]} />
        </Col>
        <Col xs={24} lg={12}>
          <Section<EmployeeRow> title="By employee" name="Sales by employee" range={range} rowKey="employee" rows={data?.by_employee ?? []}
            columns={[{ title: "Employee", dataIndex: "employee" }, { title: "Bills", align: "right", dataIndex: "bills" },
              { title: "Net sales", align: "right", render: (_, x) => fmtMoney(x.taxable) }, { title: "Bill total", align: "right", render: (_, x) => fmtMoney(x.bill_total) }]}
            exportColumns={[{ key: "e", title: "Employee", kind: "text", value: (x) => x.employee }, { key: "b", title: "Bills", kind: "int", value: (x) => x.bills },
              { key: "t", title: "Net sales", kind: "money", value: (x) => x.taxable }, { key: "bt", title: "Bill total", kind: "money", value: (x) => x.bill_total }]} />
        </Col>
      </Row>
      <Section<ModeRow> title="Collections by payment mode" name="Sales collections" range={range} rowKey="mode" rows={data?.collections ?? []}
        note="Money received and refunded in the period, by the date it moved, on any bill (also bills dated earlier). Customer Balance and exchange are not money and are not counted."
        columns={[{ title: "Mode", dataIndex: "mode" }, { title: "Received", align: "right", render: (_, x) => fmtMoney(x.received) },
          { title: "Refunded", align: "right", render: (_, x) => fmtMoney(x.paid) }, { title: "Net", align: "right", render: (_, x) => <b>{fmtMoney(x.net)}</b> }]}
        exportColumns={[{ key: "m", title: "Mode", kind: "text", value: (x) => x.mode }, { key: "r", title: "Received", kind: "money", value: (x) => x.received },
          { key: "p", title: "Refunded", kind: "money", value: (x) => x.paid }, { key: "n", title: "Net", kind: "money", value: (x) => x.net }]} />
      {isFetching && !data && <Typography.Text type="secondary">Loading…</Typography.Text>}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Purchase report
export function PurchaseReportPage() {
  const [range, setRange] = useRange();
  const ok = !periodError(range, dayjs().format("YYYY-MM-DD"));
  const { data, error } = useReport<PurchaseReport>("purchases", { ...range }, ok);
  const t = data?.totals;
  const ret = data?.returns;
  return (
    <ReportCard title="Purchase Report" error={error}>
      <PeriodBar range={range} onChange={setRange} />
      <SummaryStrip title="Posted purchases (by transaction date)" items={[
        { label: "Purchases", value: t?.count ?? 0 },
        { label: "Gross value", value: fmtMoney(t?.gross_value ?? 0) },
        { label: "Net payable", value: fmtMoney(t?.net_payable ?? 0), tone: "emerald" },
        { label: "Gross Wt", value: g(t?.gross_wt) },
        { label: "Pure Wt", value: g(t?.pure_wt), tone: "gold" },
      ]} />
      {!!t?.earlier_calculation && <Alert style={{ marginTop: 8 }} type="info" showIcon
        message={`${t.earlier_calculation} purchase(s) use the earlier calculation: counted and weighed, but not in Gross value.`} />}
      <Section<DealerPurchaseRow> title="By dealer" name="Purchases by dealer" range={range} rowKey={(x) => x.dealer_id ?? 0} rows={data?.by_dealer ?? []}
        columns={[
          { title: "Dealer", render: (_, x) => (x.dealer_id ? <Link to={`/dealers/${x.dealer_id}`}>{x.dealer}</Link> : x.dealer) },
          { title: "Purchases", align: "right", dataIndex: "purchases" },
          { title: "Gross Wt", align: "right", render: (_, x) => g(x.gross_wt) },
          { title: "Net Wt", align: "right", render: (_, x) => g(x.net_wt) },
          { title: "Pure Wt", align: "right", render: (_, x) => g(x.pure_wt) },
          { title: "Gross value", align: "right", render: (_, x) => fmtMoney(x.gross_value) },
          { title: "MC", align: "right", render: (_, x) => fmtMoney(x.mc) },
          { title: "Tax", align: "right", render: (_, x) => fmtMoney(x.tax) },
          { title: "Net payable", align: "right", render: (_, x) => <b>{fmtMoney(x.net_payable)}</b> },
        ]}
        exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (x) => x.dealer }, { key: "n", title: "Purchases", kind: "int", value: (x) => x.purchases },
          { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (x) => x.gross_wt }, { key: "nw", title: "Net Wt (g)", kind: "weight", value: (x) => x.net_wt },
          { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (x) => x.pure_wt }, { key: "gv", title: "Gross value", kind: "money", value: (x) => x.gross_value },
          { key: "mc", title: "MC", kind: "money", value: (x) => x.mc }, { key: "tx", title: "Tax", kind: "money", value: (x) => x.tax },
          { key: "np", title: "Net payable", kind: "money", value: (x) => x.net_payable }]} />
      <Section<PurchaseGroup> title="By business model" name="Purchases by model" range={range} rowKey="business_model" rows={data?.by_business_model ?? []}
        columns={[{ title: "Business model", dataIndex: "business_model" }, { title: "Purchases", align: "right", dataIndex: "count" },
          { title: "Gross value", align: "right", render: (_, x) => fmtMoney(x.gross_value) }, { title: "Net payable", align: "right", render: (_, x) => fmtMoney(x.net_payable) },
          { title: "Gross Wt", align: "right", render: (_, x) => g(x.gross_wt) }, { title: "Pure Wt", align: "right", render: (_, x) => g(x.pure_wt) }]}
        exportColumns={[{ key: "m", title: "Business model", kind: "text", value: (x) => x.business_model }, { key: "c", title: "Purchases", kind: "int", value: (x) => x.count },
          { key: "gv", title: "Gross value", kind: "money", value: (x) => x.gross_value }, { key: "np", title: "Net payable", kind: "money", value: (x) => x.net_payable },
          { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (x) => x.gross_wt }, { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (x) => x.pure_wt }]} />
      {ret && (
        <Section<DealerReturnRow> title="Purchase Returns (shown separately)" name="Purchase returns" range={range} rowKey="dealer_id" rows={ret.by_dealer}
          note="Active return notes dated in the period. They are not subtracted from the purchases above; what the dealer owes for them is in the dealer ledger."
          columns={[
            { title: "Dealer", dataIndex: "dealer" }, { title: "Notes", align: "right", dataIndex: "notes" }, { title: "Pcs", align: "right", dataIndex: "pcs" },
            { title: "Gross Wt", align: "right", render: (_, x) => g(x.gross_wt) }, { title: "Pure Wt", align: "right", render: (_, x) => g(x.pure_wt) },
            { title: "Purchase value", align: "right", render: (_, x) => fmtMoney(x.purchase_value) },
            { title: "Value returned", align: "right", render: (_, x) => fmtMoney(x.value_returned) },
            { title: "Metal returned", align: "right", render: (_, x) => g(x.metal_returned) },
          ]}
          summary={() => (
            <Table.Summary.Row>
              <Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell>
              <Table.Summary.Cell index={1} align="right"><b>{ret.totals.notes}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={2} align="right"><b>{ret.totals.pcs}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={3} align="right"><b>{g(ret.totals.gross_wt)}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={4} align="right"><b>{g(ret.totals.pure_wt)}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={5} align="right"><b>{fmtMoney(ret.totals.purchase_value)}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={6} align="right"><b>{fmtMoney(ret.totals.value_returned)}</b></Table.Summary.Cell>
              <Table.Summary.Cell index={7} align="right"><b>{g(ret.totals.metal_returned)}</b></Table.Summary.Cell>
            </Table.Summary.Row>
          )}
          exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (x) => x.dealer }, { key: "n", title: "Notes", kind: "int", value: (x) => x.notes },
            { key: "p", title: "Pcs", kind: "int", value: (x) => x.pcs }, { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (x) => x.gross_wt },
            { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (x) => x.pure_wt }, { key: "pv", title: "Purchase value", kind: "money", value: (x) => x.purchase_value },
            { key: "vr", title: "Value returned", kind: "money", value: (x) => x.value_returned }, { key: "mr", title: "Metal returned (g)", kind: "weight", value: (x) => x.metal_returned }]} />
      )}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Dealer ledger
export function DealerLedgerReportPage() {
  const [range, setRange] = useRange();
  const ok = !periodError(range, dayjs().format("YYYY-MM-DD"));
  const { data, error } = useReport<DealerLedgerReport>("dealer-ledger", { ...range }, ok);
  const bal = (v: string, kind: "value" | "metal") => <span style={{ color: balanceColor(v) }}>{balanceText(v, kind)}</span>;
  const t = data?.totals;
  return (
    <ReportCard title="Dealer Ledger" error={error}>
      <PeriodBar range={range} onChange={setRange} />
      <Typography.Paragraph type="secondary">
        Every dealer with a balance or entries, from the same ledger as Dealer Details → Transactions (posting date).
        Cr = the shop owes the dealer; Dr = the dealer owes the shop. Open a dealer for the entries.
      </Typography.Paragraph>
      {t && <SummaryStrip title="All dealers" items={[
        { label: "Brought forward", value: <>{bal(t.brought_forward_value, "value")} · {bal(t.brought_forward_metal, "metal")}</> },
        { label: "Debit", value: <>{fmtMoney(t.debit_value)} · {g(t.debit_metal)}</> },
        { label: "Credit", value: <>{fmtMoney(t.credit_value)} · {g(t.credit_metal)}</> },
        { label: "Closing", value: <>{bal(t.closing_value, "value")} · {bal(t.closing_metal, "metal")}</>, tone: "emerald" },
      ]} />}
      <Section<DealerLedgerRow> title="Dealers" name="Dealer ledger" range={range} rowKey="dealer_id" rows={data?.items ?? []}
        columns={[
          { title: "Dealer", render: (_, x) => <Link to={`/dealers/${x.dealer_id}?tab=transactions`}>{x.dealer}</Link> },
          { title: "Code", dataIndex: "code" },
          { title: "B/F value", align: "right", render: (_, x) => bal(x.brought_forward_value, "value") },
          { title: "Debit", align: "right", render: (_, x) => fmtMoney(x.debit_value) },
          { title: "Credit", align: "right", render: (_, x) => fmtMoney(x.credit_value) },
          { title: "Closing value", align: "right", render: (_, x) => <b>{bal(x.closing_value, "value")}</b> },
          { title: "B/F metal", align: "right", render: (_, x) => bal(x.brought_forward_metal, "metal") },
          { title: "Debit metal", align: "right", render: (_, x) => g(x.debit_metal) },
          { title: "Credit metal", align: "right", render: (_, x) => g(x.credit_metal) },
          { title: "Closing metal", align: "right", render: (_, x) => <b>{bal(x.closing_metal, "metal")}</b> },
          { title: "Entries", align: "right", dataIndex: "entries" },
        ]}
        exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (x) => x.dealer }, { key: "c", title: "Code", kind: "text", value: (x) => x.code },
          { key: "bfv", title: "B/F value (+Cr / -Dr)", kind: "money", value: (x) => x.brought_forward_value },
          { key: "dv", title: "Debit", kind: "money", value: (x) => x.debit_value }, { key: "cv", title: "Credit", kind: "money", value: (x) => x.credit_value },
          { key: "clv", title: "Closing value (+Cr / -Dr)", kind: "money", value: (x) => x.closing_value },
          { key: "bfm", title: "B/F metal g (+Cr / -Dr)", kind: "weight", value: (x) => x.brought_forward_metal },
          { key: "dm", title: "Debit metal (g)", kind: "weight", value: (x) => x.debit_metal }, { key: "cm", title: "Credit metal (g)", kind: "weight", value: (x) => x.credit_metal },
          { key: "clm", title: "Closing metal g (+Cr / -Dr)", kind: "weight", value: (x) => x.closing_metal },
          { key: "e", title: "Entries", kind: "int", value: (x) => x.entries }]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Expense report
export function ExpenseReportPage() {
  const [range, setRange] = useRange();
  const [category, setCategory] = useState<number | undefined>();
  const [sub, setSub] = useState<number | undefined>();
  const { data: cats } = useCategories();
  const { data: subs } = useSubcategories();
  const ok = !periodError(range, dayjs().format("YYYY-MM-DD"));
  const { data, error } = useReport<ExpenseReport>("expenses", { ...range, category_id: category, subcategory_id: sub }, ok);
  return (
    <ReportCard title="Expense Report" error={error}>
      <PeriodBar range={range} onChange={setRange}>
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
        ]}
        exportColumns={[{ key: "c", title: "Category", kind: "text", value: (x) => x.category },
          { key: "s", title: "Subcategory", kind: "text", value: (x) => x.subcategory || "(category total)" },
          { key: "n", title: "Expenses", kind: "int", value: (x) => x.count }, { key: "a", title: "Amount", kind: "money", value: (x) => x.amount }]} />
      <Section<{ month: string; count: number; amount: string }> title="By month" name="Expenses by month" range={range} rowKey="month" rows={data?.by_month ?? []}
        columns={[{ title: "Month", render: (_, x) => dayjs(`${x.month}-01`).format("MMM YYYY") }, { title: "Expenses", align: "right", dataIndex: "count" },
          { title: "Amount", align: "right", render: (_, x) => fmtMoney(x.amount) }]}
        exportColumns={[{ key: "m", title: "Month", kind: "text", value: (x) => x.month }, { key: "n", title: "Expenses", kind: "int", value: (x) => x.count },
          { key: "a", title: "Amount", kind: "money", value: (x) => x.amount }]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Profit & Loss
export function ProfitLossPage() {
  const [range, setRange] = useRange();
  const { can } = useAuth();
  const ok = !periodError(range, dayjs().format("YYYY-MM-DD"));
  const { data: d, error } = useReport<ProfitLoss>("profit-loss", { ...range }, ok);
  const line = (label: ReactNode, value: ReactNode, opts: { bold?: boolean; indent?: boolean; muted?: boolean; key?: string } = {}) => (
    <Row key={opts.key} style={{ padding: "6px 0", borderBottom: "1px solid #EEE9DE" }}>
      <Col flex="auto" style={{ paddingLeft: opts.indent ? 20 : 0, fontWeight: opts.bold ? 700 : 400, color: opts.muted ? "#7C8A83" : undefined }}>{label}</Col>
      <Col style={{ fontWeight: opts.bold ? 700 : 400, color: opts.muted ? "#7C8A83" : undefined }}>{value}</Col>
    </Row>
  );
  const itemsOf = (b: IncompleteBill) => (d?.incomplete_items ?? []).filter((i) => i.sale_id === b.sale_id);
  return (
    <ReportCard title="Profit & Loss (management report)" error={error}>
      <PeriodBar range={range} onChange={setRange} />
      {d && !d.is_complete && <Alert type="warning" showIcon message="Incomplete profit" description={d.warning} style={{ marginBottom: 12 }} />}
      {d && (
        <Row gutter={24}>
          <Col xs={24} lg={13}>
            <Card size="small" title={`${fmtDate(d.period.date_from)} to ${fmtDate(d.period.date_to)}`}>
              {line(`Net sales, excluding GST (${d.bills} bills)`, fmtMoney(d.net_sales), { bold: true })}
              {line("GST collected (not income)", fmtMoney(d.gst), { indent: true, muted: true })}
              {!d.is_complete && line(`Less: bills with unknown / unreliable cost (${d.incomplete_bills})`, `− ${fmtMoney(d.incomplete_net_sales)}`, { indent: true })}
              {line(`Net sales with known cost (${d.known_bills} bills)`, fmtMoney(d.known_net_sales))}
              {line("Cost of items sold (recorded Purchase Value)", `− ${fmtMoney(d.known_cost)}`, { indent: true })}
              {line(<>Gross profit{d.gross_margin_pct !== null ? ` (${d.gross_margin_pct} %)` : ""}</>, fmtMoney(d.gross_profit), { bold: true })}
              {line("Operating expenses", `− ${fmtMoney(d.expenses)}`)}
              {d.expenses_by_category.map((e) => line(e.category, fmtMoney(e.amount), { indent: true, muted: true, key: e.category }))}
              {line(d.is_complete ? "Net profit" : "Net profit (known-cost bills only)",
                <span style={{ color: Number(d.net_profit) < 0 ? "#cf1322" : "#047857" }}>{fmtMoney(d.net_profit)}</span>, { bold: true })}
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
