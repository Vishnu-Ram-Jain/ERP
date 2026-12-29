/**
 * Reports Phase 2 (owner 2026-12-19): Day Book, Customer and Dealer Outstanding, Stock and Stock
 * Ageing, Old Silver Register, Shop Metal Stock Report and Employee Sales. Every figure comes from
 * the backend (`/api/reports/...`); totals cover every matching row, never only the page shown.
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Col, Row, Segmented, Tabs, Tag, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { useAuth } from "@/core/auth";
import { useSeveralBranches } from "@/components/BranchSelect";
import { SummaryStrip } from "@/components/SummaryStrip";
import { InfoTip } from "@/features/gst/points";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { useCategoryOptions, useProductTypeOptions, usePurities, useSections, useSubcategoryOptions } from "@/features/products/api";
import { EXPENSE_MODES } from "@/features/expenses/expenseRules";
import { useDealerOptions } from "@/features/purchases/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import {
  type AcrossPair, type AcrossReport, type AcrossRow, type CustomerOutstanding, type CustomerOutstandingRow, type DayBook, type DayBookRow, type DealerOutstandingItem,
  type DealerOutstandingReport, type DealerOutstandingRow, type EmployeeSalesReport, type EmployeeSalesRow,
  type ExchangeRegisterRow, type MetalMovementRow, type MetalReport, type OldSilverRegister, type BatchRow,
  type CreditMovement, type CreditMovements, type OutstandingBill, type ReportParams, type StockAgeRow, type StockGroupRow, type StockPiece, type StockReport,
  fetchReport, useReport,
} from "./api";
import {
  Bars, PageActions, PagedTable, PeriodBar, ReportCard, Section, dateCol, g, intCol, moneyCol, textCol, usePaged, useRange,
  weightCol,
} from "./reportKit";
import { DOC_LINK } from "./docLinks";
import { Pick, SaleFilterFields } from "./ReportsPages";

const opt = (rows: { id: number; name?: string; label?: string; value?: string }[] | undefined) =>
  (rows ?? []).map((r) => ({ value: r.id, label: r.name ?? r.label ?? r.value ?? "" }));
const MODES = EXPENSE_MODES.map((m) => ({ value: m, label: m }));          // the money modes (sales.MONEY_MODES)
const signed = (v: string, kind: "value" | "metal") => <span style={{ color: balanceColor(v) }}>{balanceText(v, kind)}</span>;

// ------------------------------------------------------------------ Day Book
export function DayBookPage() {
  const [range, setRange, ok] = useRange("today");
  const [f, setF] = useState<Record<string, string | undefined>>({});
  const paged = usePaged();
  const params: ReportParams = { ...range, ...f, ...paged.params };
  const { data, isFetching, error } = useReport<DayBook>("day-book", params, ok);
  const cols = [
    dateCol<DayBookRow>("day", "Date", (r) => r.day, fmtDate, { alwaysVisible: true }),
    ...(data?.rows.some((r) => r.branch) ? [textCol<DayBookRow>("branch", "Branch", (r) => r.branch)] : []),
    textCol<DayBookRow>("src", "Source", (r) => r.source_label),
    textCol<DayBookRow>("type", "Transaction", (r) => r.txn_type),
    { ...textCol<DayBookRow>("doc", "Document", (r) => r.doc_no), alwaysVisible: true,
      render: (r: DayBookRow) => (r.source === "expense" || !r.can_open ? r.doc_no : <Link to={DOC_LINK[r.source](r.doc_id)}>{r.doc_no}</Link>) },
    textCol<DayBookRow>("party", "Party / paid to", (r) => r.party),
    textCol<DayBookRow>("mode", "Mode", (r) => r.mode),
    textCol<DayBookRow>("ref", "Reference", (r) => r.reference, { defaultHidden: true }),
    moneyCol<DayBookRow>("in", "Money in", (r) => r.money_in, (v) => (Number(v) ? <span style={{ color: "#047857" }}>{fmtMoney(v)}</span> : "")),
    moneyCol<DayBookRow>("out", "Money out", (r) => r.money_out, (v) => (Number(v) ? <span style={{ color: "#cf1322" }}>{fmtMoney(v)}</span> : "")),
    textCol<DayBookRow>("user", "Entered by", (r) => r.user),
    textCol<DayBookRow>("status", "Status", (r) => r.status, { defaultHidden: true }),
  ];
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v as string | undefined });
  return (
    <ReportCard title="Day Book" of="branch" error={error}
      note="Every movement of money in the period, by the date it moved: sale payments and collections, refunds and payouts, Dealer Transactions, Cash and Carry purchase payments, expenses, advances of Product Orders (received and refunded), what was paid for pieces bought directly for an order, and GST paid to the government. An advance is not a sale. Customer Balance, exchange and metal are not money and are not listed.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Pick placeholder="All sources" value={f.source} onChange={up("source")} width={190}
          options={(data?.sources ?? []).map((x) => ({ value: x.key, label: x.label }))} />
        <Pick placeholder="All modes" value={f.mode} onChange={up("mode")} width={150} options={MODES} />
        <Pick placeholder="In and out" value={f.direction} onChange={up("direction")} width={130}
          options={[{ value: "in", label: "Money in" }, { value: "out", label: "Money out" }]} />
      </PeriodBar>
      {!!data?.hidden_sources.length && <Alert type="info" showIcon style={{ marginBottom: 8 }}
        message={`Not shown (no permission to read them): ${data.hidden_sources.join(", ")}. The totals cover only what is shown.`} />}
      <SummaryStrip title={data?.cash_only ? "Cash" : "All money"} items={[
        { label: "Money in", value: fmtMoney(data?.money_in ?? 0), tone: "emerald" },
        { label: "Money out", value: fmtMoney(data?.money_out ?? 0) },
        { label: data?.cash_only ? "Net cash movement" : "Net", value: fmtMoney(data?.net ?? 0), tone: "gold" },
        { label: "Entries", value: data?.count ?? 0 },
      ]} />
      <Row gutter={12}>
        <Col xs={24} lg={12}>
          <Section title="By payment mode" name="Day book by mode" range={range} rowKey="mode" rows={data?.by_mode ?? []}
            columns={[{ title: "Mode", dataIndex: "mode" }, { title: "In", align: "right", render: (_, m) => fmtMoney(m.money_in) },
              { title: "Out", align: "right", render: (_, m) => fmtMoney(m.money_out) }, { title: "Net", align: "right", render: (_, m) => <b>{fmtMoney(m.net)}</b> }]}
            exportColumns={[{ key: "m", title: "Mode", kind: "text", value: (m) => m.mode }, { key: "i", title: "In", kind: "money", value: (m) => m.money_in },
              { key: "o", title: "Out", kind: "money", value: (m) => m.money_out }, { key: "n", title: "Net", kind: "money", value: (m) => m.net }]} />
        </Col>
        <Col xs={24} lg={12}>
          <Section title="By source" name="Day book by source" range={range} rowKey="source" rows={data?.by_source ?? []}
            columns={[{ title: "Source", dataIndex: "label" }, { title: "Entries", align: "right", dataIndex: "count" },
              { title: "In", align: "right", render: (_, m) => fmtMoney(m.money_in) }, { title: "Out", align: "right", render: (_, m) => fmtMoney(m.money_out) }]}
            exportColumns={[{ key: "s", title: "Source", kind: "text", value: (m) => m.label }, { key: "c", title: "Entries", kind: "int", value: (m) => m.count },
              { key: "i", title: "In", kind: "money", value: (m) => m.money_in }, { key: "o", title: "Out", kind: "money", value: (m) => m.money_out }]} />
        </Col>
      </Row>
      <div style={{ marginTop: 12 }}>
        <PagedTable<DayBookRow> name="Day book" rowKey="key" columns={cols} rows={data?.rows ?? []} total={data?.total ?? 0}
          loading={isFetching} paged={paged} idOf={(r) => r.key} searchPlaceholder="Search document, party, reference…"
          fetchPage={async (page, size) => {
            const r = await fetchReport<DayBook>("day-book", { ...params, page, page_size: size });
            return { items: r.rows, total: r.total };
          }} />
      </div>
      {!!data?.notes.length && <ul style={{ marginTop: 12, color: "#7C8A83" }}>{data.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Customer Outstanding
const BUCKETS = ["Not yet due", "1-30 days overdue", "31-60 days overdue", "61-90 days overdue", "Over 90 days overdue", "No due date"];

export function CustomerOutstandingPage() {
  const [only, setOnly] = useState<string | undefined>("receivable");
  const paged = usePaged();
  const params: ReportParams = { only, ...paged.params };
  const { data, isFetching, error } = useReport<CustomerOutstanding>("customer-outstanding", params);
  const [bucket, setBucket] = useState<string | undefined>();
  const billsPaged = usePaged();
  const billParams: ReportParams = { bucket, ...billsPaged.params };
  const bills = useReport<{ total: number; items: OutstandingBill[] }>("customer-outstanding/bills", billParams, only !== "credit");
  // Customers with credit owe nothing: the second tab shows where their credit came from (owner 2026-12-20).
  const creditsPaged = usePaged();
  const creditParams: ReportParams = { ...creditsPaged.params };
  const credits = useReport<CreditMovements>("customer-outstanding/credits", creditParams, only === "credit");
  const creditCols = [
    dateCol<CreditMovement>("date", "Date", (m) => m.date, fmtDate, { alwaysVisible: true }),
    { ...textCol<CreditMovement>("cust", "Customer", (m) => m.customer),
      render: (m: CreditMovement) => <Link to={`/customers/${m.customer_id}`}>{m.customer}</Link> },
    textCol<CreditMovement>("mob", "Mobile", (m) => m.mobile, { defaultHidden: true }),
    { ...textCol<CreditMovement>("no", "Bill No", (m) => m.bill_no),
      render: (m: CreditMovement) => (m.sale_id ? <Link to={`/sales/${m.sale_id}`}>{m.bill_no}</Link>
        : m.order_id ? <Link to={`/products/orders/${m.order_id}`}>{m.bill_no}</Link> : m.bill_no || "—") },
    textCol<CreditMovement>("src", "Source", (m) => m.source),
    ...(credits.data?.items.some((m) => m.branch) ? [textCol<CreditMovement>("branch", "Branch", (m) => m.branch)] : []),
    moneyCol<CreditMovement>("cr", "Credit added", (m) => m.credit, fmtMoney),
    moneyCol<CreditMovement>("used", "Credit used", (m) => m.used, fmtMoney),
  ];
  const cols = [
    { ...textCol<CustomerOutstandingRow>("name", "Customer", (r) => r.name), alwaysVisible: true,
      render: (r: CustomerOutstandingRow) => <Link to={`/customers/${r.customer_id}`}>{r.name}</Link> },
    textCol<CustomerOutstandingRow>("code", "Code", (r) => r.code, { defaultHidden: true }),
    textCol<CustomerOutstandingRow>("mobile", "Mobile", (r) => r.mobile),
    intCol<CustomerOutstandingRow>("bills", "Bills due", (r) => r.bills),
    moneyCol<CustomerOutstandingRow>("rec", "Receivable", (r) => r.receivable, (v) => <b>{fmtMoney(v)}</b>),
    moneyCol<CustomerOutstandingRow>("cr", "Customer Balance (credit)", (r) => r.credit, fmtMoney),
    moneyCol<CustomerOutstandingRow>("net", "Net ledger balance", (r) => r.net_balance, fmtMoney, { defaultHidden: true }),
    dateCol<CustomerOutstandingRow>("oldest", "Oldest bill", (r) => r.oldest_bill_date, fmtDate),
    dateCol<CustomerOutstandingRow>("due", "Earliest due", (r) => r.earliest_due_date, fmtDate),
    moneyCol<CustomerOutstandingRow>("od", "Overdue", (r) => r.overdue, fmtMoney),
    intCol<CustomerOutstandingRow>("days", "Days overdue", (r) => r.days_overdue),
    dateCol<CustomerOutstandingRow>("last", "Last payment", (r) => r.last_payment_date, fmtDate),
    { key: "mm", title: "Check", render: (r: CustomerOutstandingRow) => (r.mismatch ? <Tag color="red">Ledger mismatch</Tag> : null),
      exportValue: (r: CustomerOutstandingRow) => (r.mismatch ? "Ledger mismatch" : "") },
  ];
  const billCols = [
    dateCol<OutstandingBill>("date", "Bill Date", (b) => b.bill_date, fmtDate, { alwaysVisible: true }),
    { ...textCol<OutstandingBill>("no", "Bill No", (b) => b.bill_no), render: (b: OutstandingBill) => <Link to={`/sales/${b.sale_id}`}>{b.bill_no}</Link> },
    textCol<OutstandingBill>("cust", "Customer", (b) => b.customer),
    textCol<OutstandingBill>("mob", "Mobile", (b) => b.mobile, { defaultHidden: true }),
    moneyCol<OutstandingBill>("np", "Net payable", (b) => b.net_payable, fmtMoney),
    moneyCol<OutstandingBill>("paid", "Paid", (b) => b.paid, fmtMoney),
    moneyCol<OutstandingBill>("adv", "Order advance", (b) => b.order_advance, fmtMoney, { defaultHidden: true }),
    moneyCol<OutstandingBill>("cu", "Customer Balance used", (b) => b.credit_used, fmtMoney, { defaultHidden: true }),
    moneyCol<OutstandingBill>("due", "Due", (b) => b.due, (v) => <b>{fmtMoney(v)}</b>),
    dateCol<OutstandingBill>("dd", "Due date", (b) => b.due_date, fmtDate),
    textCol<OutstandingBill>("bucket", "Ageing", (b) => b.bucket),
    intCol<OutstandingBill>("days", "Days overdue", (b) => b.days_overdue),
  ];
  return (
    <ReportCard title="Customer Outstanding" of="branch" error={error}
      note="The current position (today), from the customer ledger and the bills with an amount due. What a customer owes and the Customer Balance the shop holds for them are shown apart, never netted.">
      <Segmented value={only ?? "all"} onChange={(v) => { setOnly(v === "all" ? undefined : String(v)); paged.reset(); }}
        options={[{ value: "receivable", label: "Customers who owe" }, { value: "credit", label: "Customers with credit" }, { value: "all", label: "All" }]} />
      <span style={{ marginLeft: 8 }}><PageActions /></span>
      {!!data?.mismatches && <Alert style={{ marginTop: 8 }} type="warning" showIcon
        message={`${data.mismatches} customer(s): the ledger balance does not match the bills due. Check them before relying on the figures.`} />}
      <SummaryStrip title={`As of ${data ? fmtDate(data.as_of) : ""}`} items={[
        { label: "Customers owing", value: data?.customers_owing ?? 0 },
        { label: "Receivable", value: fmtMoney(data?.receivable ?? 0), tone: "emerald" },
        { label: "Bills due", value: data?.bills ?? 0 },
        { label: "Overdue", value: fmtMoney(data?.overdue ?? 0), tone: "gold" },
        { label: "Customer Balance held (credit)", extra: data?.one_branch && <InfoTip text="Of all branches: a customer has one balance and can use it at any branch. The bills are those of this branch." />,
          value: fmtMoney(data?.credit ?? 0) },
      ]} />
      <Bars title="Ageing of the amount due" rows={data?.ageing ?? []} label={(a) => `${a.bucket} (${a.count})`} value={(a) => a.value} format={(v) => fmtMoney(String(v))} />
      <Tabs style={{ marginTop: 8 }} items={[
        { key: "customers", label: `Customers (${data?.total ?? 0})`, children: (
          <PagedTable<CustomerOutstandingRow> name="Customer outstanding" rowKey="customer_id" columns={cols} rows={data?.rows ?? []} total={data?.total ?? 0}
            loading={isFetching} paged={paged} idOf={(r) => r.customer_id} searchPlaceholder="Search name, mobile, code…"
            fetchPage={async (page, size) => {
              const r = await fetchReport<CustomerOutstanding>("customer-outstanding", { ...params, page, page_size: size });
              return { items: r.rows, total: r.total };
            }} />
        ) },
        only === "credit" ? { key: "credits", label: `Credit details (${credits.data?.total ?? 0})`, children: (
          <>
            <SummaryStrip items={[{ label: "Credit added", value: fmtMoney(credits.data?.credit ?? 0), tone: "emerald" },
              { label: "Credit used", value: fmtMoney(credits.data?.used ?? 0) }]} />
            <PagedTable<CreditMovement> name="Customer credit details" rowKey="entry_id" columns={creditCols} rows={credits.data?.items ?? []}
              total={credits.data?.total ?? 0} loading={credits.isFetching} paged={creditsPaged} idOf={(m) => m.entry_id}
              searchPlaceholder="Search customer, mobile…"
              fetchPage={(page, size) => fetchReport("customer-outstanding/credits", { ...creditParams, page, page_size: size })} />
          </>
        ) } : { key: "bills", label: `Bills due (${bills.data?.total ?? 0})`, children: (
          <PagedTable<OutstandingBill> name="Outstanding bills" rowKey="sale_id" columns={billCols} rows={bills.data?.items ?? []} total={bills.data?.total ?? 0}
            loading={bills.isFetching} paged={billsPaged} idOf={(b) => b.sale_id} searchPlaceholder="Search bill no, customer, mobile…"
            toolbar={<Pick placeholder="All ageing" value={bucket} onChange={(v) => { setBucket(v as string | undefined); billsPaged.reset(); }}
              options={BUCKETS.map((b) => ({ value: b, label: b }))} width={190} />}
            fetchPage={(page, size) => fetchReport("customer-outstanding/bills", { ...billParams, page, page_size: size })} />
        ) },
      ]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Dealer Outstanding
const TARGET_LABEL: Record<string, string> = {
  opening: "Opening balance", purchase: "Credit purchase", sale: "Dealer sale bill",
  sale_credit: "Credit from sale bill", purchase_return: "Purchase Return",
};

export function DealerOutstandingPage() {
  const [dealer, setDealer] = useState<number | undefined>();
  const { data: dealers } = useDealerOptions();
  const { data, error, isFetching } = useReport<DealerOutstandingReport>("dealer-outstanding", { dealer_id: dealer });
  const itemCols = [
    { title: "Item", render: (_: unknown, i: DealerOutstandingItem) => TARGET_LABEL[i.target] ?? i.target },
    { title: "Reference", render: (_: unknown, i: DealerOutstandingItem) => (!i.can_open ? i.ref : i.purchase_id ? <Link to={`/dealers-purchase/${i.purchase_id}/edit`}>{i.ref}</Link>
      : i.sale_id ? <Link to={`/sales/${i.sale_id}`}>{i.ref}</Link> : i.ref) },
    ...(data?.rows.some((r) => r.items.some((i) => i.branch)) ? [{ title: "Branch", dataIndex: "branch" }] : []),
    { title: "Date", render: (_: unknown, i: DealerOutstandingItem) => (i.date ? fmtDate(i.date) : "—") },
    { title: "Due", render: (_: unknown, i: DealerOutstandingItem) => (i.due_date ? fmtDate(i.due_date) : "—") },
    { title: "Original", align: "right" as const, render: (_: unknown, i: DealerOutstandingItem) => <>{signed(i.original_value, "value")}<br />{signed(i.original_metal, "metal")}</> },
    { title: "Settled", align: "right" as const, render: (_: unknown, i: DealerOutstandingItem) => <>{fmtMoney(i.settled_value)}<br />{g(i.settled_metal)}</> },
    { title: "Returned", align: "right" as const, render: (_: unknown, i: DealerOutstandingItem) => <>{fmtMoney(i.returned_value)}<br />{g(i.returned_metal)}</> },
    { title: "Remaining", align: "right" as const, render: (_: unknown, i: DealerOutstandingItem) => <b>{signed(i.remaining_value, "value")}<br />{signed(i.remaining_metal, "metal")}</b> },
    { title: "Ageing", dataIndex: "bucket" },
  ];
  return (
    <ReportCard title="Dealer Outstanding" of="shop" error={error}
      note="The current position, from the same dealer ledger and open items as Dealer Transactions. Cr = the shop owes the dealer; Dr = the dealer owes the shop. Money and metal are kept apart.">
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Pick placeholder="All dealers" value={dealer} onChange={(v) => setDealer(v as number | undefined)} options={opt(dealers)} width={240} />
        <PageActions />
      </div>
      <SummaryStrip title={`As of ${data ? fmtDate(data.as_of) : ""}`} items={[
        { label: "Dealers", value: data?.dealers ?? 0 },
        { label: "Money payable (Cr)", value: fmtMoney(data?.money_payable ?? 0), tone: "gold" },
        { label: "Money receivable (Dr)", value: fmtMoney(data?.money_receivable ?? 0), tone: "emerald" },
        { label: "Metal payable (Cr)", value: g(data?.metal_payable) },
        { label: "Metal receivable (Dr)", value: g(data?.metal_receivable) },
        { label: "Net money", value: data ? signed(data.net_money, "value") : "" },
        { label: "Net metal", value: data ? signed(data.net_metal, "metal") : "" },
      ]} />
      {data?.rows.some((r) => Number(r.unexplained_value) || Number(r.unexplained_metal)) && <Alert type="warning" showIcon style={{ marginTop: 8 }}
        message="For some dealers the open items do not add up to the ledger balance (see Unexplained). Check them in Dealer Details → Transactions." />}
      <Section<DealerOutstandingRow> title="Dealers" name="Dealer outstanding" rowKey="dealer_id" rows={data?.rows ?? []}
        columns={[
          { title: "Dealer", render: (_, r) => <Link to={`/dealers/${r.dealer_id}?tab=transactions`}>{r.dealer}</Link> },
          { title: "Contact", dataIndex: "contact" },
          { title: "Balance value", align: "right", render: (_, r) => <b>{signed(r.balance_value, "value")}</b> },
          { title: "Balance metal", align: "right", render: (_, r) => <b>{signed(r.balance_metal, "metal")}</b> },
          { title: "Opening remaining", align: "right", render: (_, r) => <>{signed(r.opening_remaining_value, "value")}<br />{signed(r.opening_remaining_metal, "metal")}</> },
          { title: "Credit purchases", align: "right", render: (_, r) => <>{signed(r.purchases_value, "value")}<br />{signed(r.purchases_metal, "metal")}</> },
          { title: "Dealer sales due", align: "right", render: (_, r) => signed(r.sales_receivable, "value") },
          { title: "Bill credit", align: "right", render: (_, r) => signed(r.bill_credit_value, "value") },
          { title: "Overdue", align: "right", render: (_, r) => <>{signed(r.overdue_value, "value")}<br />{signed(r.overdue_metal, "metal")}</> },
          { title: "Last transaction", render: (_, r) => (r.last_transaction_date ? fmtDate(r.last_transaction_date) : "—") },
          { title: "Unexplained", align: "right", render: (_, r) => (Number(r.unexplained_value) || Number(r.unexplained_metal)
            ? <Tag color="red">{fmtMoney(r.unexplained_value)} · {g(r.unexplained_metal)}</Tag> : "—") },
        ]}
        exportColumns={[{ key: "d", title: "Dealer", kind: "text", value: (r) => r.dealer }, { key: "c", title: "Code", kind: "text", value: (r) => r.code },
          { key: "bv", title: "Balance value (+Cr / -Dr)", kind: "money", value: (r) => r.balance_value },
          { key: "bm", title: "Balance metal g (+Cr / -Dr)", kind: "weight", value: (r) => r.balance_metal },
          { key: "ov", title: "Opening remaining value", kind: "money", value: (r) => r.opening_remaining_value },
          { key: "om", title: "Opening remaining metal (g)", kind: "weight", value: (r) => r.opening_remaining_metal },
          { key: "pv", title: "Credit purchases value", kind: "money", value: (r) => r.purchases_value },
          { key: "pm", title: "Credit purchases metal (g)", kind: "weight", value: (r) => r.purchases_metal },
          { key: "sr", title: "Dealer sales due", kind: "money", value: (r) => r.sales_receivable },
          { key: "bc", title: "Credit from sale bills", kind: "money", value: (r) => r.bill_credit_value },
          { key: "odv", title: "Overdue value", kind: "money", value: (r) => r.overdue_value },
          { key: "odm", title: "Overdue metal (g)", kind: "weight", value: (r) => r.overdue_metal },
          { key: "lt", title: "Last transaction", kind: "date", value: (r) => r.last_transaction_date },
          { key: "uv", title: "Unexplained value", kind: "money", value: (r) => r.unexplained_value },
          { key: "um", title: "Unexplained metal (g)", kind: "weight", value: (r) => r.unexplained_metal }]} />
      {isFetching && !data && <Typography.Text type="secondary">Loading…</Typography.Text>}
      {(data?.rows ?? []).filter((r) => r.items.length).map((r) => (
        <Section<DealerOutstandingItem> key={r.dealer_id} title={`${r.dealer}: open items`} name={`Open items ${r.dealer}`} rowKey={(i) => `${i.target}-${i.ref}`}
          rows={r.items} columns={itemCols}
          exportColumns={[{ key: "t", title: "Item", kind: "text", value: (i) => TARGET_LABEL[i.target] ?? i.target }, { key: "r", title: "Reference", kind: "text", value: (i) => i.ref },
            { key: "d", title: "Date", kind: "date", value: (i) => i.date }, { key: "du", title: "Due", kind: "date", value: (i) => i.due_date },
            { key: "rv", title: "Remaining value (+Cr / -Dr)", kind: "money", value: (i) => i.remaining_value },
            { key: "rm", title: "Remaining metal g (+Cr / -Dr)", kind: "weight", value: (i) => i.remaining_metal }, { key: "b", title: "Ageing", kind: "text", value: (i) => i.bucket }]} />
      ))}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Stock and Stock Ageing
const GROUP_LABELS: Record<string, string> = { product_type: "Product type", category: "Category", subcategory: "Subcategory",
  section: "Section", purity: "Purity", dealer: "Dealer", source: "Source" };
const AGE = ["0-30 days", "31-60 days", "61-90 days", "91-180 days", "181-365 days", "Over 365 days", "Unknown age"];

export function StockReportPage({ ageing = false }: { ageing?: boolean }) {
  const [f, setF] = useState<Record<string, string | number | undefined>>({});
  const [group, setGroup] = useState("category");
  const { data: types } = useProductTypeOptions();
  const { data: cats } = useCategoryOptions();
  const { data: subs } = useSubcategoryOptions();
  const { data: sections } = useSections();
  const { data: purities } = usePurities();
  const { data: dealers } = useDealerOptions();
  const paged = usePaged();
  const params: ReportParams = { ...f, ...paged.params };
  const { data, isFetching, error } = useReport<StockReport>("stock", params);
  const cost = !!data?.can_view_cost;
  const sm = data?.summary;
  const up = (k: string) => (v: string | number | undefined) => { setF({ ...f, [k]: v }); paged.reset(); };
  const cols = [
    { ...textCol<StockPiece>("tag", "Tag Number", (p) => p.tag_number), alwaysVisible: true },
    textCol<StockPiece>("name", "Item", (p) => p.name),
    textCol<StockPiece>("src", "Source", (p) => p.source_label),
    { ...textCol<StockPiece>("ref", "Purchase / batch", (p) => p.receipt_no || p.batch_no),
      render: (p: StockPiece) => (p.purchase_id ? <Link to={`/dealers-purchase/${p.purchase_id}/edit`}>{p.receipt_no}</Link>
        : p.batch_id ? <Link to={`/sales/old-silver-process/receipts/${p.batch_id}`}>{p.batch_no}</Link>
        : p.order_id ? <Link to={`/products/orders/${p.order_id}`}>{p.receipt_no}</Link> : "—") },
    textCol<StockPiece>("dealer", "Dealer", (p) => p.dealer),
    dateCol<StockPiece>("in", "Inward date", (p) => p.inward_date, fmtDate),
    dateCol<StockPiece>("back", "Back in stock", (p) => p.returned_to_stock, fmtDate, { defaultHidden: true }),
    textCol<StockPiece>("pt", "Product type", (p) => p.product_type, { defaultHidden: true }),
    textCol<StockPiece>("cat", "Category", (p) => p.category),
    textCol<StockPiece>("sub", "Subcategory", (p) => p.subcategory, { defaultHidden: true }),
    textCol<StockPiece>("sec", "Section", (p) => p.section, { defaultHidden: true }),
    textCol<StockPiece>("pur", "Purity", (p) => p.purity),
    weightCol<StockPiece>("gw", "Gross Wt", (p) => p.gross_wt),
    weightCol<StockPiece>("nw", "Net Wt", (p) => p.net_wt),
    weightCol<StockPiece>("pw", "Pure Wt", (p) => p.pure_wt),
    ...(cost ? [moneyCol<StockPiece>("pmc", "Purchase MC", (p) => p.purchase_mc, fmtMoney, { defaultHidden: true }),
      moneyCol<StockPiece>("pv", "Purchase value", (p) => (p.cost_known ? p.purchase_value : null), fmtMoney)] : []),
    moneyCol<StockPiece>("smc", "Sale MC", (p) => p.sale_mc, fmtMoney, { defaultHidden: true }),
    intCol<StockPiece>("age", "Age (days)", (p) => p.age_days),
    textCol<StockPiece>("bucket", "Age bucket", (p) => p.age_bucket),
  ];
  const ageCols = [
    { title: "Age", dataIndex: "bucket" }, { title: "Pieces", align: "right" as const, dataIndex: "pieces" },
    { title: "Gross Wt", align: "right" as const, render: (_: unknown, a: StockAgeRow) => g(a.gross_wt) },
    { title: "Pure Wt", align: "right" as const, render: (_: unknown, a: StockAgeRow) => g(a.pure_wt) },
    ...(cost ? [{ title: "Purchase value", align: "right" as const, render: (_: unknown, a: StockAgeRow) => fmtMoney(a.known_value ?? "0") }] : []),
    { title: "% of pieces", align: "right" as const, render: (_: unknown, a: StockAgeRow) => `${a.pct} %` },
  ];
  const ageExport = [{ key: "b", title: "Age", kind: "text" as const, value: (a: StockAgeRow) => a.bucket },
    { key: "c", title: "Category", kind: "text" as const, value: (a: StockAgeRow) => a.category },
    { key: "p", title: "Pieces", kind: "int" as const, value: (a: StockAgeRow) => a.pieces },
    { key: "gw", title: "Gross Wt (g)", kind: "weight" as const, value: (a: StockAgeRow) => a.gross_wt },
    { key: "pw", title: "Pure Wt (g)", kind: "weight" as const, value: (a: StockAgeRow) => a.pure_wt },
    ...(cost ? [{ key: "v", title: "Purchase value", kind: "money" as const, value: (a: StockAgeRow) => a.known_value }] : []),
    { key: "pc", title: "% of pieces", kind: "number" as const, value: (a: StockAgeRow) => a.pct }];
  const pieces = (
    <PagedTable<StockPiece> name="Stock pieces" rowKey="id" columns={cols} rows={data?.rows ?? []} total={data?.total ?? 0}
      loading={isFetching} paged={paged} idOf={(p) => p.id} searchPlaceholder="Search tag, item, Purchase ID…"
      fetchPage={async (page, size) => {
        const r = await fetchReport<StockReport>("stock", { ...params, page, page_size: size });
        return { items: r.rows, total: r.total };
      }} />
  );
  return (
    <ReportCard title={ageing ? "Stock Ageing" : "Stock Report"} of="branch" error={error}
      note="Saleable tagged pieces in stock now. Age is from the inward date (purchase date, old-silver receipt date, or the date a piece came back into stock). Purchase values are recorded costs: a piece without one is counted apart, never valued at 0.">
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
        <Pick placeholder="All product types" value={f.product_type_id} onChange={up("product_type_id")} options={opt(types)} />
        <Pick placeholder="All categories" value={f.category_id} onChange={up("category_id")} options={opt(cats)} />
        <Pick placeholder="All subcategories" value={f.subcategory_id} onChange={up("subcategory_id")}
          options={opt((subs ?? []).filter((x) => !f.category_id || x.category?.id === f.category_id))} />
        <Pick placeholder="All sections" value={f.section_id} onChange={up("section_id")} options={opt(sections)} />
        <Pick placeholder="All purities" value={f.purity_id} onChange={up("purity_id")} width={130}
          options={(purities ?? []).map((p) => ({ value: p.id, label: p.label || p.value }))} />
        <Pick placeholder="All dealers" value={f.dealer_id} onChange={up("dealer_id")} options={opt(dealers)} />
        <Pick placeholder="All sources" value={f.source} onChange={up("source")} width={170}
          options={[{ value: "purchase", label: "Dealer purchase" }, { value: "non_tag", label: "Non-tag" },
            { value: "old_silver", label: "Old silver retagged" }, { value: "reacquired", label: "Own product taken back" }, { value: "order", label: "Product Order" }]} />
        <Pick placeholder="Any age" value={f.age_bucket} onChange={up("age_bucket")} width={150} options={AGE.map((a) => ({ value: a, label: a }))} />
        <PageActions />
      </div>
      <SummaryStrip title={`In stock, ${data ? fmtDate(data.as_of) : ""}`} items={[
        { label: "Pieces", value: sm?.pieces ?? 0 },
        { label: "Gross Wt", value: g(sm?.gross_wt) }, { label: "Net Wt", value: g(sm?.net_wt) },
        { label: "Pure Wt", value: g(sm?.pure_wt), tone: "gold" },
        ...(cost ? [
          { label: `Purchase value (${sm?.known_value_pieces ?? 0} pcs)`, value: fmtMoney(sm?.known_value ?? "0"), tone: "emerald" as const },
          { label: "Cost unknown", value: `${sm?.unknown_cost_pieces ?? 0} pcs` },
          { label: "Expected markup", value: fmtMoney(sm?.expected_markup ?? "0") },
          { label: `Metal value at ${sm ? fmtDate(sm.rate_date) : ""} rate`, value: sm?.metal_value == null ? "No rate entered" : fmtMoney(sm.metal_value) },
        ] : []),
      ]} />
      {!ageing && (
        <Section title="Other stock (not saleable pieces)" name="Stock components" rowKey="key" rows={data?.components ?? []}
          note="Kept apart from the pieces above and never added to them."
          columns={[{ title: "Component", dataIndex: "label" }, { title: "Count", align: "right", render: (_, c) => c.count ?? "—" },
            { title: "Gross Wt", align: "right", render: (_, c) => (c.gross_wt == null ? "—" : g(c.gross_wt)) },
            { title: "Pure Wt", align: "right", render: (_, c) => (c.pure_wt == null ? "—" : g(c.pure_wt)) }, { title: "Note", dataIndex: "note" }]}
          exportColumns={[{ key: "l", title: "Component", kind: "text", value: (c) => c.label }, { key: "c", title: "Count", kind: "int", value: (c) => c.count },
            { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (c) => c.gross_wt }, { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (c) => c.pure_wt },
            { key: "n", title: "Note", kind: "text", value: (c) => c.note }]} />
      )}
      <Tabs style={{ marginTop: 8 }} defaultActiveKey={ageing ? "ageing" : "groups"} items={[
        { key: "groups", label: "Summary", children: (
          <>
            <Segmented value={group} onChange={(v) => setGroup(String(v))} options={Object.entries(GROUP_LABELS).map(([value, label]) => ({ value, label }))} />
            <Row gutter={12}>
              <Col xs={24} lg={10}><Bars<StockGroupRow> title={`Pure Wt by ${GROUP_LABELS[group].toLowerCase()}`} rows={data?.groups[group] ?? []}
                label={(r) => (r.product_type ? `${r.label} · ${r.product_type}` : r.label)} value={(r) => r.pure_wt} format={(v) => g(String(v))} /></Col>
              <Col xs={24} lg={14}>
                <Section<StockGroupRow> title={`By ${GROUP_LABELS[group].toLowerCase()}`} name={`Stock by ${group}`} rowKey="key" rows={data?.groups[group] ?? []}
                  columns={[{ title: GROUP_LABELS[group], dataIndex: "label" },
                    ...(group === "purity" ? [{ title: "Product type", dataIndex: "product_type" }] : []), { title: "Pieces", align: "right", dataIndex: "pieces" },
                    { title: "Gross Wt", align: "right", render: (_, r) => g(r.gross_wt) }, { title: "Pure Wt", align: "right", render: (_, r) => g(r.pure_wt) },
                    ...(cost ? [{ title: "Purchase value", align: "right" as const, render: (_: unknown, r: StockGroupRow) => fmtMoney(r.known_value ?? "0") },
                      { title: "Cost unknown", align: "right" as const, dataIndex: "unknown_cost_pieces" }] : [])]}
                  exportColumns={[{ key: "l", title: GROUP_LABELS[group], kind: "text", value: (r) => r.label },
                    ...(group === "purity" ? [{ key: "t", title: "Product type", kind: "text" as const, value: (r: StockGroupRow) => r.product_type }] : []), { key: "p", title: "Pieces", kind: "int", value: (r) => r.pieces },
                    { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (r) => r.gross_wt }, { key: "nw", title: "Net Wt (g)", kind: "weight", value: (r) => r.net_wt },
                    { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (r) => r.pure_wt },
                    ...(cost ? [{ key: "v", title: "Purchase value", kind: "money" as const, value: (r: StockGroupRow) => r.known_value },
                      { key: "u", title: "Cost unknown (pcs)", kind: "int" as const, value: (r: StockGroupRow) => r.unknown_cost_pieces }] : [])]} />
              </Col>
            </Row>
          </>
        ) },
        { key: "ageing", label: "Ageing", children: (
          <>
            <Row gutter={12}>
              <Col xs={24} lg={10}><Bars<StockAgeRow> title="Pieces by age" rows={data?.ageing ?? []} label={(a) => a.bucket} value={(a) => a.pieces} format={(v) => `${v} pcs`} /></Col>
              <Col xs={24} lg={14}><Section<StockAgeRow> title="By age" name="Stock ageing" rowKey="bucket" rows={data?.ageing ?? []} columns={ageCols} exportColumns={ageExport} /></Col>
            </Row>
            <Section<StockAgeRow> title="By category and age" name="Stock ageing by category" rowKey={(a) => `${a.category}-${a.bucket}`} rows={data?.ageing_by_category ?? []}
              columns={[{ title: "Category", dataIndex: "category" }, ...ageCols]} exportColumns={ageExport} />
          </>
        ) },
        { key: "pieces", label: `Pieces (${data?.total ?? 0})`, children: pieces },
      ]} />
    </ReportCard>
  );
}

export function StockAgeingPage() {
  return <StockReportPage ageing />;
}

// ------------------------------------------------------------------ Old Silver Register
const OS_STATUS: Record<string, string> = { received: "Awaiting processing", processing: "In a receipt (pending)", processed: "Processed", restocked: "Back in stock (own product)" };

export function OldSilverRegisterPage() {
  const [range, setRange, ok] = useRange();
  const [f, setF] = useState<Record<string, string | undefined>>({});
  const paged = usePaged();
  const params: ReportParams = { ...range, ...f, ...paged.params };
  const { data, isFetching, error } = useReport<OldSilverRegister>("old-silver", params, ok);
  const { can } = useAuth();
  const cost = can("sale:view_cost");
  const s = data?.summary ?? {};
  const n = (k: string) => Number(s[k] ?? 0);
  const w = (k: string) => g(String(s[k] ?? "0"));
  const cols = [
    dateCol<ExchangeRegisterRow>("date", "Bill Date", (r) => r.bill_date, fmtDate, { alwaysVisible: true }),
    { ...textCol<ExchangeRegisterRow>("bill", "Bill No", (r) => r.bill_no), render: (r: ExchangeRegisterRow) => <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> },
    textCol<ExchangeRegisterRow>("cust", "Customer", (r) => r.customer),
    textCol<ExchangeRegisterRow>("kind", "Kind", (r) => (r.own_product ? "Our product" : "Other old silver")),
    textCol<ExchangeRegisterRow>("tag", "Tag Number", (r) => r.tag_number),
    textCol<ExchangeRegisterRow>("cat", "Category", (r) => r.category, { defaultHidden: true }),
    weightCol<ExchangeRegisterRow>("gw", "Gross Wt", (r) => r.gross_wt),
    weightCol<ExchangeRegisterRow>("lw", "Less Wt", (r) => r.less_wt, { defaultHidden: true }),
    weightCol<ExchangeRegisterRow>("nw", "Net Wt", (r) => r.net_wt),
    textCol<ExchangeRegisterRow>("pur", "Purity %", (r) => r.purity_pct),
    weightCol<ExchangeRegisterRow>("pw", "Pure Wt", (r) => r.pure_wt),
    ...(cost ? [moneyCol<ExchangeRegisterRow>("val", "Exchange value", (r) => r.value, fmtMoney)] : []),
    textCol<ExchangeRegisterRow>("st", "Status", (r) => OS_STATUS[r.status] ?? r.status),
    textCol<ExchangeRegisterRow>("ref", "Receipt / melting", (r) => r.reference),
  ];
  const batchCols = (kind: "receipt" | "melting") => [
    { title: "Batch", render: (_: unknown, b: BatchRow) => (kind === "receipt" ? <Link to={`/sales/old-silver-process/receipts/${b.id}`}>{b.batch_no}</Link> : b.batch_no) },
    { title: "Date", render: (_: unknown, b: BatchRow) => fmtDate(b.date) }, { title: "Status", dataIndex: "status" },
    { title: "Items", align: "right" as const, dataIndex: "items" },
    { title: "Gross Wt", align: "right" as const, render: (_: unknown, b: BatchRow) => g(b.gross_wt) },
    { title: "Pure Wt", align: "right" as const, render: (_: unknown, b: BatchRow) => g(b.pure_wt) },
    ...(kind === "receipt" ? [
      { title: "Tagged", align: "right" as const, render: (_: unknown, b: BatchRow) => `${b.tagged_pieces} pcs · ${g(b.tagged_wt)}` },
      { title: "Tag pending", align: "right" as const, render: (_: unknown, b: BatchRow) => g(b.pending_wt) },
      ...(cost ? [{ title: "Exchange value", align: "right" as const, render: (_: unknown, b: BatchRow) => fmtMoney(b.value ?? "0") },
        { title: "Tagged value", align: "right" as const, render: (_: unknown, b: BatchRow) => fmtMoney(b.allocated_cost ?? "0") },
        { title: "Untagged value", align: "right" as const, render: (_: unknown, b: BatchRow) => fmtMoney(b.remaining_cost ?? "0") }] : []),
    ] : [
      { title: "Melting %", align: "right" as const, render: (_: unknown, b: BatchRow) => b.melting_pct ?? "—" },
      { title: "Recovered pure", align: "right" as const, render: (_: unknown, b: BatchRow) => g(b.recovered_pure_wt) },
      { title: "Loss", align: "right" as const, render: (_: unknown, b: BatchRow) => g(b.loss_wt) },
    ]),
    { title: "By", dataIndex: "processed_by" },
  ];
  const batchExport = [{ key: "b", title: "Batch", kind: "text" as const, value: (b: BatchRow) => b.batch_no },
    { key: "d", title: "Date", kind: "date" as const, value: (b: BatchRow) => b.date }, { key: "s", title: "Status", kind: "text" as const, value: (b: BatchRow) => b.status },
    { key: "i", title: "Items", kind: "int" as const, value: (b: BatchRow) => b.items }, { key: "gw", title: "Gross Wt (g)", kind: "weight" as const, value: (b: BatchRow) => b.gross_wt },
    { key: "pw", title: "Pure Wt (g)", kind: "weight" as const, value: (b: BatchRow) => b.pure_wt },
    { key: "tw", title: "Tagged Wt (g)", kind: "weight" as const, value: (b: BatchRow) => b.tagged_wt },
    { key: "pe", title: "Tag pending (g)", kind: "weight" as const, value: (b: BatchRow) => b.pending_wt },
    { key: "rp", title: "Recovered pure (g)", kind: "weight" as const, value: (b: BatchRow) => b.recovered_pure_wt },
    { key: "l", title: "Loss (g)", kind: "weight" as const, value: (b: BatchRow) => b.loss_wt }];
  const up = (k: string) => (v: string | number | undefined) => { setF({ ...f, [k]: v as string | undefined }); paged.reset(); };
  return (
    <ReportCard title="Old Silver Register" of="branch" error={error}
      note="Old silver taken in exchange on active bills in the period, and what happened to it: our own products go back into stock; other old silver is processed into receipts (retagged) or melted into Shop Metal Stock.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Pick placeholder="Own and other" value={f.kind} onChange={up("kind")} width={150}
          options={[{ value: "own", label: "Our products" }, { value: "other", label: "Other old silver" }]} />
        <Pick placeholder="All statuses" value={f.status} onChange={up("status")} width={200}
          options={Object.entries(OS_STATUS).map(([value, label]) => ({ value, label }))} />
      </PeriodBar>
      <SummaryStrip title="Exchange items" items={[
        { label: "Items", value: n("items") }, { label: "Gross Wt", value: w("gross_wt") }, { label: "Pure Wt", value: w("pure_wt"), tone: "gold" },
        ...(cost ? [{ label: "Exchange value", value: fmtMoney(String(s.value ?? "0")) }] : []),
        { label: `Our products (${n("own_items")})`, value: w("own_gross_wt") },
        { label: `Awaiting (${n("awaiting_items")})`, value: w("awaiting_gross_wt") },
        { label: `In receipts, pending (${n("pending_items")})`, value: w("pending_gross_wt") },
        { label: `Processed (${n("processed_items")})`, value: w("processed_gross_wt"), tone: "emerald" },
      ]} />
      <SummaryStrip title="Processing in the period" items={[
        { label: "Receipts", value: n("receipts") }, { label: "Receipt Gross Wt", value: w("receipt_gross_wt") },
        { label: "Meltings completed", value: n("meltings_completed") }, { label: "Melted (gross)", value: w("melting_input_wt") },
        { label: "Recovered pure", value: w("recovered_pure_wt"), tone: "emerald" }, { label: "Melting loss", value: w("melting_loss_wt") },
      ]} />
      <Tabs style={{ marginTop: 8 }} items={[
        { key: "items", label: `Exchange items (${data?.total ?? 0})`, children: (
          <PagedTable<ExchangeRegisterRow> name="Old silver register" rowKey="id" columns={cols} rows={data?.items ?? []} total={data?.total ?? 0}
            loading={isFetching} paged={paged} idOf={(r) => r.id} searchPlaceholder="Search bill no, customer, tag…"
            fetchPage={async (page, size) => {
              const r = await fetchReport<OldSilverRegister>("old-silver", { ...params, page, page_size: size });
              return { items: r.items, total: r.total };
            }} />
        ) },
        { key: "receipts", label: `Receipts (${data?.receipts.length ?? 0})`, children: (
          <Section<BatchRow> title="Old silver receipts (retagging)" name="Old silver receipts" range={range} rowKey="id" rows={data?.receipts ?? []}
            columns={batchCols("receipt")} exportColumns={batchExport} />
        ) },
        { key: "meltings", label: `Meltings (${data?.meltings.length ?? 0})`, children: (
          <Section<BatchRow> title="Meltings" name="Old silver meltings" range={range} rowKey="id" rows={data?.meltings ?? []}
            columns={batchCols("melting")} exportColumns={batchExport} />
        ) },
      ]} />
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Shop Metal Stock Report
const TRANSFERS = [{ value: "transfer_out", label: "Sent to another branch" }, { value: "transfer_in", label: "Received from another branch" }];
const METAL_SOURCES = [{ value: "opening", label: "Opening" }, { value: "adjustment", label: "Adjustment" },
  { value: "melting", label: "Melting" }, { value: "dealer_transaction", label: "Dealer Transaction" }];

export function ShopMetalReportPage() {
  const [range, setRange, ok] = useRange();
  const [source, setSource] = useState<string | undefined>();
  const several = useSeveralBranches();
  const paged = usePaged();
  const params: ReportParams = { ...range, source, page: paged.params.page, page_size: paged.params.page_size,
    sort_by: paged.params.sort_by, sort_dir: paged.params.sort_dir };
  const { data, isFetching, error } = useReport<MetalReport>("shop-metal", params, ok);
  const cols = [
    dateCol<MetalMovementRow>("date", "Date", (m) => m.date, fmtDate, { alwaysVisible: true }),
    textCol<MetalMovementRow>("src", "Source", (m) => m.source),
    textCol<MetalMovementRow>("mv", "Movement", (m) => (m.is_reversal ? `${m.movement} (reversal)` : m.movement)),
    textCol<MetalMovementRow>("ref", "Reference", (m) => m.reference),
    weightCol<MetalMovementRow>("gw", "Gross Wt", (m) => m.gross_wt, { defaultHidden: true }),
    textCol<MetalMovementRow>("pur", "Purity %", (m) => m.purity_pct ?? "", { defaultHidden: true }),
    weightCol<MetalMovementRow>("in", "Pure in", (m) => m.pure_in),
    weightCol<MetalMovementRow>("out", "Pure out", (m) => m.pure_out),
    weightCol<MetalMovementRow>("run", "Running balance", (m) => m.running, { render: (m: MetalMovementRow) => <b>{g(m.running)}</b> }),
    textCol<MetalMovementRow>("user", "By", (m) => m.user),
    textCol<MetalMovementRow>("rem", "Remarks", (m) => m.remarks, { defaultHidden: true }),
  ];
  return (
    <ReportCard title="Shop Metal Stock Report" of="branch" error={error}
      note="Pure silver the shop holds, from the Shop Metal Stock movements (melting, Dealer Transactions, opening and adjustments). Weights in pure grams.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setSource(undefined)}>
        <Pick placeholder="All sources" value={source} onChange={(v) => { setSource(v as string | undefined); paged.reset(); }} width={230} options={several ? [...METAL_SOURCES, ...TRANSFERS] : METAL_SOURCES} />
      </PeriodBar>
      {source && <Alert type="info" showIcon style={{ marginBottom: 8 }} message="Filtered by source: the running balance column is the balance of all movements, not only those shown." />}
      <SummaryStrip items={[
        { label: "Brought forward", value: g(data?.brought_forward) },
        { label: "In", value: g(data?.metal_in), tone: "emerald" },
        { label: "Out", value: g(data?.metal_out) },
        { label: "Adjustments", value: g(data?.adjustments) },
        ...(several ? [{ label: "From / to other branches", value: g(data?.transfers) }] : []),
        { label: "Closing", value: g(data?.closing), tone: "gold" },
        { label: "Balance now", value: g(data?.current) },
      ]} />
      <div style={{ marginTop: 12 }}>
        <PagedTable<MetalMovementRow> name="Shop metal movements" rowKey="id" columns={cols} rows={data?.items ?? []} total={data?.total ?? 0}
          loading={isFetching} paged={paged} idOf={(m) => m.id}
          fetchPage={async (page, size) => {
            const r = await fetchReport<MetalReport>("shop-metal", { ...params, page, page_size: size });
            return { items: r.items, total: r.total };
          }} />
      </div>
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Employee Sales
export function EmployeeSalesPage() {
  const [range, setRange, ok] = useRange();
  const [f, setF] = useState<Record<string, string | number | undefined>>({});
  const { data, error } = useReport<EmployeeSalesReport>("employee-sales", { ...range, ...f }, ok);
  const cost = !!data?.can_view_cost;
  const t = data?.totals;
  return (
    <ReportCard title="Employee Sales" of="branch" error={error}
      note="Bills by the employee saved on each bill (bills without one are Unassigned). Gross profit counts only bills whose every item has a known cost, as in Profit & Loss.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})} />
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}><SaleFilterFields f={f} set={setF} withStatus={false} /></div>
      {cost && !!data?.incomplete_bills && <Alert type="warning" showIcon style={{ marginTop: 8 }}
        message={`${data.incomplete_bills} bill(s) have an item with unknown or unreliable cost and are left out of gross profit.`} />}
      <SummaryStrip items={[
        { label: "Bills", value: t?.bills ?? 0 }, { label: "Items", value: t?.items ?? 0 },
        { label: "Net sales", value: fmtMoney(t?.net_sales ?? 0), tone: "emerald" }, { label: "Average bill", value: fmtMoney(t?.average_bill ?? 0) },
        ...(cost ? [{ label: "Gross profit (known cost)", value: fmtMoney(t?.gross_profit ?? "0"), tone: "gold" as const }] : []),
      ]} />
      <Bars<EmployeeSalesRow> title="Net sales by employee" rows={data?.rows ?? []} label={(r) => r.employee} value={(r) => r.net_sales} format={(v) => fmtMoney(String(v))} />
      <Section<EmployeeSalesRow> title="Employees" name="Employee sales" range={range} rowKey={(r) => r.employee_id ?? r.employee} rows={data?.rows ?? []}
        columns={[{ title: "Employee", dataIndex: "employee" }, { title: "Bills", align: "right", dataIndex: "bills" }, { title: "Items", align: "right", dataIndex: "items" },
          { title: "Gross sales", align: "right", render: (_, r) => fmtMoney(r.gross_sales) }, { title: "Discount", align: "right", render: (_, r) => fmtMoney(r.discount) },
          { title: "Net sales", align: "right", render: (_, r) => <b>{fmtMoney(r.net_sales)}</b> }, { title: "Bill total", align: "right", render: (_, r) => fmtMoney(r.bill_total) },
          { title: "Average bill", align: "right", render: (_, r) => fmtMoney(r.average_bill) }, { title: "Net Wt", align: "right", render: (_, r) => g(r.gross_wt) },
          { title: "Pure Wt", align: "right", render: (_, r) => g(r.pure_wt) }, { title: "Items removed in edits", align: "right", dataIndex: "removed_items" },
          ...(cost ? [{ title: "Gross profit", align: "right" as const, render: (_: unknown, r: EmployeeSalesRow) => fmtMoney(r.gross_profit ?? "0") }] : [])]}
        summary={() => t && (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0}><b>Total</b></Table.Summary.Cell>
            <Table.Summary.Cell index={1} align="right"><b>{t.bills}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={2} align="right"><b>{t.items}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={3} align="right"><b>{fmtMoney(t.gross_sales)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={4} align="right"><b>{fmtMoney(t.discount)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={5} align="right"><b>{fmtMoney(t.net_sales)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={6} align="right"><b>{fmtMoney(t.bill_total)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={7} align="right"><b>{fmtMoney(t.average_bill)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={8} align="right"><b>{g(t.gross_wt)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={9} align="right"><b>{g(t.pure_wt)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={10} align="right"><b>{t.removed_items}</b></Table.Summary.Cell>
            {cost && <Table.Summary.Cell index={11} align="right"><b>{fmtMoney(t.gross_profit ?? "0")}</b></Table.Summary.Cell>}
          </Table.Summary.Row>
        )}
        exportColumns={[{ key: "e", title: "Employee", kind: "text", value: (r) => r.employee }, { key: "b", title: "Bills", kind: "int", value: (r) => r.bills },
          { key: "i", title: "Items", kind: "int", value: (r) => r.items }, { key: "gs", title: "Gross sales", kind: "money", value: (r) => r.gross_sales },
          { key: "d", title: "Discount", kind: "money", value: (r) => r.discount }, { key: "ns", title: "Net sales", kind: "money", value: (r) => r.net_sales },
          { key: "bt", title: "Bill total", kind: "money", value: (r) => r.bill_total }, { key: "ab", title: "Average bill", kind: "money", value: (r) => r.average_bill },
          { key: "gw", title: "Gross Wt (g)", kind: "weight", value: (r) => r.gross_wt }, { key: "pw", title: "Pure Wt (g)", kind: "weight", value: (r) => r.pure_wt },
          { key: "ri", title: "Items removed in edits", kind: "int", value: (r) => r.removed_items },
          ...(cost ? [{ key: "gp", title: "Gross profit", kind: "money" as const, value: (r: EmployeeSalesRow) => r.gross_profit }] : [])]} />
      {!!data?.by_branch.length && <Section<EmployeeSalesRow> title="Employees by branch" name="Employee sales by branch" range={range}
        rowKey={(r) => `${r.branch}-${r.employee_id ?? r.employee}`} rows={data.by_branch}
        columns={[{ title: "Branch", dataIndex: "branch" }, { title: "Employee", dataIndex: "employee" }, { title: "Bills", align: "right", dataIndex: "bills" },
          { title: "Items", align: "right", dataIndex: "items" }, { title: "Net sales", align: "right", render: (_, r) => <b>{fmtMoney(r.net_sales)}</b> },
          { title: "Bill total", align: "right", render: (_, r) => fmtMoney(r.bill_total) },
          ...(cost ? [{ title: "Gross profit", align: "right" as const, render: (_: unknown, r: EmployeeSalesRow) => fmtMoney(r.gross_profit ?? "0") }] : [])]}
        exportColumns={[{ key: "br", title: "Branch", kind: "text", value: (r) => r.branch }, { key: "e", title: "Employee", kind: "text", value: (r) => r.employee },
          { key: "b", title: "Bills", kind: "int", value: (r) => r.bills }, { key: "i", title: "Items", kind: "int", value: (r) => r.items },
          { key: "ns", title: "Net sales", kind: "money", value: (r) => r.net_sales }, { key: "bt", title: "Bill total", kind: "money", value: (r) => r.bill_total },
          ...(cost ? [{ key: "gp", title: "Gross profit", kind: "money" as const, value: (r: EmployeeSalesRow) => r.gross_profit }] : [])]} />}
    </ReportCard>
  );
}

// ------------------------------------------------------------------ Money between branches
type Way = "collected" | "paid";

export function AcrossBranchesPage() {
  const [range, setRange, ok] = useRange();
  const [way, setWay] = useState<Way>("collected");
  const paged = usePaged();
  const params: ReportParams = { ...range, way, ...paged.params };
  const { data, isFetching, error } = useReport<AcrossReport>("across-branches", params, ok);
  const silver = !!data && (Number(data.grams) !== 0 || data.pairs.some((p) => Number(p.grams_collected) || Number(p.grams_paid)));
  const took = way === "collected" ? "Collected at" : "Paid at";
  const cols = [
    dateCol<AcrossRow>("day", "Date", (r) => r.day, fmtDate, { alwaysVisible: true }),
    textCol<AcrossRow>("at", took, (r) => r.at, { alwaysVisible: true }),
    textCol<AcrossRow>("of", "For branch", (r) => r.of, { alwaysVisible: true }),
    { ...textCol<AcrossRow>("doc_no", "Document", (r) => r.doc_no), render: (r: AcrossRow) => (r.can_open ? <Link to={DOC_LINK[r.source](r.doc_id)}>{r.doc_no}</Link> : r.doc_no) },
    textCol<AcrossRow>("txn_type", "Transaction", (r) => r.txn_type),
    textCol<AcrossRow>("party", "Party", (r) => r.party),
    textCol<AcrossRow>("mode", "Mode", (r) => r.mode),
    moneyCol<AcrossRow>("amount", "Amount", (r) => r.amount, (v) => <b>{fmtMoney(v)}</b>),
    ...(silver ? [weightCol<AcrossRow>("grams", "Pure silver", (r) => r.grams)] : []),
  ];
  return (
    <ReportCard title="Collected and paid for other branches" of="branch" error={error}>
      <PeriodBar range={range} onChange={setRange} />
      {!!data?.hidden_sources.length && <Alert type="info" showIcon style={{ marginBottom: 8 }}
        message={`Not shown (no permission to read them): ${data.hidden_sources.join(", ")}.`} />}
      <Section<AcrossPair> title={<>Totals <InfoTip text="Money stays at the branch that took it; the bill stays at its own branch. Nothing is posted between branches. A Cash Transfer brings the cash over when you want it." /></>}
        name="For other branches" range={range} rowKey={(p) => `${p.at}-${p.of}`} rows={data?.pairs ?? []}
        columns={[{ title: "Branch", dataIndex: "at" }, { title: "For branch", dataIndex: "of" },
          { title: "Collected", align: "right", render: (_, p) => fmtMoney(p.collected) }, { title: "Paid", align: "right", render: (_, p) => fmtMoney(p.paid) },
          { title: "Holds for that branch", align: "right", render: (_, p) => <b>{fmtMoney(p.net)}</b> },
          ...(silver ? [{ title: "Silver received", align: "right" as const, render: (_: unknown, p: AcrossPair) => g(p.grams_collected) },
            { title: "Silver given", align: "right" as const, render: (_: unknown, p: AcrossPair) => g(p.grams_paid) }] : [])]}
        exportColumns={[{ key: "a", title: "Branch", kind: "text", value: (p) => p.at }, { key: "o", title: "For branch", kind: "text", value: (p) => p.of },
          { key: "c", title: "Collected", kind: "money", value: (p) => p.collected }, { key: "p", title: "Paid", kind: "money", value: (p) => p.paid },
          { key: "n", title: "Holds for that branch", kind: "money", value: (p) => p.net },
          { key: "gi", title: "Silver received (g)", kind: "weight", value: (p) => p.grams_collected }, { key: "go", title: "Silver given (g)", kind: "weight", value: (p) => p.grams_paid }]} />
      <Segmented style={{ margin: "12px 0 4px" }} value={way} onChange={(v) => { setWay(v as Way); paged.reset(); }}
        options={[{ value: "collected", label: "Collected" }, { value: "paid", label: "Paid" }]} />
      <PagedTable<AcrossRow> name={way === "collected" ? "Collected for other branches" : "Paid for other branches"} rowKey="key" columns={cols}
        rows={data?.rows ?? []} total={data?.total ?? 0} loading={isFetching} paged={paged} idOf={(r) => r.key} searchPlaceholder="Search document, party…"
        fetchPage={async (page, size) => {
          const r = await fetchReport<AcrossReport>("across-branches", { ...params, page, page_size: size });
          return { items: r.rows, total: r.total };
        }} />
      <SummaryStrip items={[{ label: way === "collected" ? "Collected for other branches" : "Paid for other branches", value: fmtMoney(data?.amount ?? 0), tone: "gold" },
        ...(silver ? [{ label: "Pure silver", value: g(data?.grams) }] : [])]} />
    </ReportCard>
  );
}
