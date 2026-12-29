/**
 * Savings Scheme reports (Batch D, owner 2026-12-23): the ten approved reports on the shared report kit
 * (period presets, server sorting and paging, column chooser, Excel of the page or of all rows, PDF and the
 * branded print). Every figure comes from the server (``/reports/scheme/*``, ``report:scheme``).
 */
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Alert, DatePicker, Segmented, Tabs, Typography } from "antd";
import dayjs from "dayjs";
import { type DataColumn } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useAuth } from "@/core/auth";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { fetchReport, type ReportName, type ReportParams, useReport } from "@/features/reports/api";
import { PageActions, PagedTable, PeriodBar, ReportCard, Section, dateCol, g, intCol, moneyCol, textCol, today, usePaged,
  useRange, weightCol } from "@/features/reports/reportKit";
import { Pick } from "@/features/reports/ReportsPages";
import { type PresetKey } from "@/features/reports/reportRules";
import type { ChitRow } from "./api";
import { ChitStatus } from "./ChitsPages";
import { ENTRY_KIND_LABEL, type EntryKind } from "./schemeRules";

interface Paged<T> { total: number; items: T[]; summary: Record<string, unknown> }
const S = (s: Record<string, unknown> | undefined, k: string) => String(s?.[k] ?? "0");
const KIND_OPTIONS = [{ value: "money", label: "Money" }, { value: "weight", label: "Weight" }];
const chitLink = <T extends { chit_id: number; chit_no: string }>() =>
  ({ ...textCol<T>("chit_no", "Chit ID", (r) => r.chit_no, { sorter: true }), render: (r: T) => <Link to={`/schemes/${r.chit_id}`}>{r.chit_no}</Link> });

/** A dashboard card may open a report on a preset period: ``?preset=today``. */
function usePresetRange(fallback: PresetKey = "thisMonth") {
  const [sp] = useSearchParams();
  const p = sp.get("preset");
  return useRange(p === "today" || p === "thisMonth" || p === "thisFy" ? p : fallback);
}

/** Filters of a report page; a dashboard card may open it filtered to one type: ``?kind=money`` or ``?kind=weight``. */
function useFilters() {
  const [sp] = useSearchParams();
  const kind = sp.get("kind");
  const [f, setF] = useState<Record<string, string | number | undefined>>(
    kind === "money" || kind === "weight" ? { kind } : {});
  return { f, setF };
}

/** One paged report: the request, the table and Download All (every page of the same request). */
function PagedReport<T extends object>({ name, report, params, enabled = true, columns, idOf, search, children }: {
  name: string; report: ReportName; params: ReportParams; enabled?: boolean; columns: DataColumn<T>[];
  idOf: (r: T) => string | number; search: string; children?: (data: Paged<T> | undefined) => React.ReactNode;
}) {
  const paged = usePaged();
  const all = { ...params, ...paged.params };
  const { data, isFetching, error } = useReport<Paged<T>>(report, all, enabled);
  return (
    <>
      {children?.(data)}
      {error ? <Alert type="error" showIcon message="Could not load the report." style={{ marginBottom: 8 }} /> : null}
      <PagedTable<T> name={name} rowKey="__key" columns={columns}
        rows={(data?.items ?? []).map((r) => ({ ...r, __key: idOf(r) }))} total={data?.total ?? 0} loading={isFetching}
        paged={paged} idOf={idOf} searchPlaceholder={search}
        fetchPage={async (page, size) => {
          const r = await fetchReport<Paged<T>>(report, { ...params, ...paged.params, page, page_size: size });
          return { items: r.items, total: r.total };
        }} />
    </>
  );
}

// ================================================================== 1. Collections
interface CollectionRow {
  id: number; receipt_no: string; chit_id: number; chit_no: string; customer_id: number; customer_name: string; scheme_name: string;
  kind: string; entry_kind: EntryKind; payment_date: string; entered_on: string; posting_date: string | null; instalments: number;
  amount: string; rate: string | null; grams: string | null; mode: string; reference: string; agent_name: string; version: number;
  status: string; source_ref: string;
}

export function SchemeCollectionsPage() {
  const [range, setRange, ok] = usePresetRange();
  const { f, setF } = useFilters();
  const [basis, setBasis] = useState<"payment" | "posting">("payment");
  const cols: DataColumn<CollectionRow>[] = [
    textCol("receipt_no", "Receipt No", (r) => r.receipt_no || r.source_ref || "—", { sorter: true, alwaysVisible: true }),
    dateCol("payment_date", "Payment Date", (r) => r.payment_date, fmtDate, { sorter: true }),
    dateCol("posting_date", "Day Book Date", (r) => r.posting_date, fmtDate, { sorter: true }),
    dateCol("entered_on", "Entered On", (r) => r.entered_on, fmtDate, { sorter: true, defaultHidden: true }),
    textCol("entry_kind", "Entry", (r) => ENTRY_KIND_LABEL[r.entry_kind] ?? r.entry_kind, { sorter: true }),
    chitLink<CollectionRow>(),
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    textCol("scheme_name", "Scheme", (r) => r.scheme_name, { sorter: true, defaultHidden: true }),
    intCol("instalments", "Instalments", (r) => r.instalments, { sorter: true }),
    moneyCol("amount", "Amount", (r) => r.amount, fmtMoney, { sorter: true }),
    moneyCol("rate", "Rate / g", (r) => r.rate, fmtMoney, { sorter: true }),
    weightCol("grams", "Grams", (r) => r.grams, { sorter: true }),
    textCol("mode", "Mode", (r) => r.mode, { sorter: true }),
    textCol("reference", "Reference", (r) => r.reference, { defaultHidden: true }),
    textCol("agent_name", "Agent", (r) => r.agent_name, { sorter: true }),
    textCol("status", "Status", (r) => (r.status === "cancelled" ? "Voided" : r.version > 1 ? `Active (v${r.version})` : "Active"), { sorter: true }),
  ];
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  return (
    <ReportCard title="Scheme Collections" of="branch"
      note="Scheme receipts in the period: money held for customers, never sales. Late entries (received earlier, entered later) and imported history are kept apart; imported history never reaches the Day Book. Voided receipts are listed but not counted.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Segmented value={basis} onChange={(v) => setBasis(v as "payment" | "posting")}
          options={[{ value: "payment", label: "By payment date" }, { value: "posting", label: "By Day Book date" }]} />
        <Pick placeholder="All entries" value={f.entry_kind} onChange={up("entry_kind")} width={140}
          options={(Object.keys(ENTRY_KIND_LABEL) as EntryKind[]).map((k) => ({ value: k, label: ENTRY_KIND_LABEL[k] }))} />
        <Pick placeholder="Money and Weight" value={f.kind} onChange={up("kind")} width={150} options={KIND_OPTIONS} />
        <Pick placeholder="Active and voided" value={f.status} onChange={up("status")} width={150}
          options={[{ value: "active", label: "Active" }, { value: "cancelled", label: "Voided" }]} />
      </PeriodBar>
      <PagedReport<CollectionRow> name="Scheme collections" report="scheme/collections" params={{ ...range, ...f, basis }} enabled={ok}
        columns={cols} idOf={(r) => r.id} search="Search receipt, chit, customer, mobile…">
        {(d) => (
          <>
            <SummaryStrip items={[
              { label: "Receipts", value: Number(d?.summary.receipts ?? 0) }, { label: "Collected", value: fmtMoney(S(d?.summary, "amount")), tone: "gold" },
              { label: "Grams (Weight)", value: g(S(d?.summary, "grams")) },
              { label: `Current (${d?.summary.current_receipts ?? 0})`, value: fmtMoney(S(d?.summary, "current_amount")) },
              { label: `Late entries (${d?.summary.late_receipts ?? 0})`, value: fmtMoney(S(d?.summary, "late_amount")) },
              { label: `Imported (${d?.summary.imported_receipts ?? 0})`, value: fmtMoney(S(d?.summary, "imported_amount")) },
              { label: "Voided", value: Number(d?.summary.voided ?? 0) },
            ]} />
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: 4 }}>
              By mode: {((d?.summary.by_mode as { mode: string; receipts: number; amount: string }[] | undefined) ?? [])
                .map((m) => `${m.mode} ${fmtMoney(m.amount)} (${m.receipts})`).join(" · ") || "—"}
            </Typography.Paragraph>
          </>
        )}
      </PagedReport>
    </ReportCard>
  );
}

// ================================================================== 2-4. Active Schemes, Pending Instalments, Maturity Due (+ pending gifts)
type ChitView = "active" | "pending" | "maturity" | "gifts_pending";

function chitColumns(view: ChitView): DataColumn<ChitRow>[] {
  return [
    { ...textCol<ChitRow>("chit_no", "Chit ID", (r) => r.chit_no, { sorter: true, alwaysVisible: true }),
      render: (r: ChitRow) => <Link to={`/schemes/${r.id}`}>{r.chit_no}</Link> },
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    textCol("customer_mobile", "Mobile", (r) => r.customer_mobile, { sorter: true }),
    textCol("scheme_name", "Scheme", (r) => r.scheme_name, { sorter: true }),
    textCol("kind", "Type", (r) => (r.kind === "weight" ? "Weight" : "Money")),
    dateCol("enrol_date", "Enrolled", (r) => r.enrol_date, fmtDate, { sorter: true }),
    dateCol("maturity_date", "Maturity", (r) => r.maturity_date, fmtDate, { sorter: true }),
    moneyCol("instalment", "Instalment", (r) => r.instalment, fmtMoney, { sorter: true }),
    textCol("dues_paid", "Dues paid", (r) => `${r.dues_paid} / ${r.months}`, { sorter: true }),
    ...(view === "pending" ? [intCol<ChitRow>("dues_overdue", "Dues overdue", (r) => r.dues_overdue),
      moneyCol<ChitRow>("overdue_amount", "Amount overdue", (r) => r.overdue_amount, fmtMoney)] : []),
    moneyCol("principal", "Principal", (r) => r.principal, fmtMoney, { sorter: true }),
    weightCol("grams", "Grams", (r) => r.grams, { sorter: true }),
    { ...textCol<ChitRow>("progress", "Progress", (r) => r.progress), render: (r: ChitRow) => <ChitStatus row={r} /> },
    textCol("employee_name", "Employee", (r) => r.employee_name, { sorter: true, defaultHidden: view !== "active" }),
    textCol("gift_status", "Gift", (r) => r.gift_status, { defaultHidden: view !== "gifts_pending" }),
  ];
}

function ChitReport({ view, params, enabled = true, name }: { view: ChitView; params: ReportParams; enabled?: boolean; name: string }) {
  return (
    <PagedReport<ChitRow> name={name} report="scheme/chits" params={{ view, ...params }} enabled={enabled} columns={chitColumns(view)}
      idOf={(r) => r.id} search="Search chit, customer, mobile, scheme…">
      {(d) => (
        <SummaryStrip items={[
          { label: "Chits", value: Number(d?.summary.count ?? 0) },
          { label: "Principal held", value: fmtMoney(S(d?.summary, "principal")), tone: "gold" },
          { label: "Grams held", value: g(S(d?.summary, "grams")) },
          ...(view === "pending" ? [
            { label: "Chits overdue", value: Number(d?.summary.pending_chits ?? 0) },
            { label: "Dues overdue", value: Number(d?.summary.pending_dues ?? 0) },
            { label: "Amount overdue", value: fmtMoney(S(d?.summary, "pending_amount")), tone: "emerald" as const },
          ] : []),
        ]} />
      )}
    </PagedReport>
  );
}

function ChitFilters({ f, setF }: ReturnType<typeof useFilters>) {
  return <Pick placeholder="Money and Weight" value={f.kind} onChange={(v) => setF({ ...f, kind: v })} width={150} options={KIND_OPTIONS} />;
}

export function ActiveSchemesPage() {
  const { f, setF } = useFilters();
  return (
    <ReportCard title="Active Schemes" of="branch" note="Every active chit as it stands now: dues paid, principal and grams collected, and progress.">
      <div style={{ marginBottom: 8, display: "flex", gap: 8 }}><ChitFilters f={f} setF={setF} /><PageActions /></div>
      <ChitReport view="active" params={f} name="Active schemes" />
    </ReportCard>
  );
}

export function PendingInstalmentsPage() {
  const { f, setF } = useFilters();
  return (
    <ReportCard title="Pending Instalments" of="branch"
      note="Active chits whose next due date has passed (due k falls on the enrolment date plus k − 1 months). Amount overdue = dues overdue × instalment.">
      <div style={{ marginBottom: 8, display: "flex", gap: 8 }}><ChitFilters f={f} setF={setF} /><PageActions /></div>
      <ChitReport view="pending" params={f} name="Pending instalments" />
    </ReportCard>
  );
}

export function MaturityDuePage() {
  const [sp] = useSearchParams();
  const { f, setF } = useFilters();
  const t = today();
  const [mode, setMode] = useState<"upcoming" | "reached">(sp.get("view") === "reached" ? "reached" : "upcoming");
  const [range, setRange] = useState<[string, string]>([t, dayjs(t).add(30, "day").format("YYYY-MM-DD")]);
  const params: ReportParams = mode === "reached" ? { ...f, progress: "maturity_passed" }
    : { ...f, maturity_from: range[0], maturity_to: range[1] };
  return (
    <ReportCard title="Maturity Due" of="branch"
      note="Active chits by maturity date. “Maturity reached” lists every active chit whose maturity date has passed but which is not closed yet (closure is manual); its bonus, if earned, is in the Scheme Liability report.">
      <div style={{ marginBottom: 8, display: "flex", gap: 8, flexWrap: "wrap" }}>
        <Segmented value={mode} onChange={(v) => setMode(v as "upcoming" | "reached")}
          options={[{ value: "upcoming", label: "Maturing between" }, { value: "reached", label: "Maturity reached, not closed" }]} />
        {mode === "upcoming" && <DatePicker.RangePicker format="DD-MM-YYYY" allowClear={false} value={[dayjs(range[0]), dayjs(range[1])]}
          onChange={(r) => r?.[0] && r?.[1] && setRange([r[0].format("YYYY-MM-DD"), r[1].format("YYYY-MM-DD")])} />}
        <ChitFilters f={f} setF={setF} />
        <PageActions />
      </div>
      <ChitReport view="maturity" params={params} name="Maturity due" />
    </ReportCard>
  );
}

// ================================================================== 5. Scheme Closures
interface ClosureRow {
  id: number; disb_no: string; disb_date: string; chit_id: number; chit_no: string; customer_name: string; scheme_name: string; kind: string;
  closure_type: string; basis: string; rate: string | null; principal_cost: string; principal_grams: string | null; principal_open: string;
  bonus_open: string; bonus_value: string; offer_amount: string; employee_name: string; status: string; cancel_reason: string;
}

export function SchemeClosuresPage() {
  const [range, setRange, ok] = usePresetRange();
  const { f, setF } = useFilters();
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  const cols: DataColumn<ClosureRow>[] = [
    textCol("disb_no", "Dis. ID", (r) => r.disb_no, { sorter: true, alwaysVisible: true }),
    dateCol("disb_date", "Date", (r) => r.disb_date, fmtDate, { sorter: true }),
    chitLink<ClosureRow>(),
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    textCol("scheme_name", "Scheme", (r) => r.scheme_name, { sorter: true, defaultHidden: true }),
    textCol("closure_type", "Closure", (r) => (r.closure_type === "early" ? "Early" : "Maturity"), { sorter: true }),
    textCol("basis", "Basis", (r) => (r.basis === "WEIGHT" ? "Grams" : "Rupees"), { sorter: true }),
    moneyCol("principal_cost", "Principal ₹ collected", (r) => r.principal_cost, fmtMoney, { sorter: true }),
    weightCol("principal_grams", "Principal grams", (r) => r.principal_grams, { sorter: true }),
    moneyCol("bonus_inr", "Bonus ₹", (r) => (r.basis === "WEIGHT" ? null : r.bonus_open), fmtMoney),
    weightCol("bonus_g", "Bonus grams", (r) => (r.basis === "WEIGHT" ? r.bonus_open : null)),
    moneyCol("bonus_value", "Bonus value ₹", (r) => r.bonus_value, fmtMoney, { sorter: true }),
    moneyCol("offer_amount", "Offer ₹", (r) => r.offer_amount, fmtMoney, { sorter: true }),
    moneyCol("rate", "Closing rate", (r) => r.rate, fmtMoney, { defaultHidden: true }),
    textCol("employee_name", "Employee", (r) => r.employee_name, { sorter: true }),
    textCol("status", "Status", (r) => (r.status === "cancelled" ? `Cancelled: ${r.cancel_reason}` : "Active"), { sorter: true }),
  ];
  return (
    <ReportCard title="Scheme Closures" of="branch"
      note="Chits closed in the period (their disbursement, Dis. ID). Bonus and offer are scheme benefits in the Profit & Loss on the closure date; a cancelled closure is listed and not counted.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Pick placeholder="Maturity and early" value={f.closure_type} onChange={up("closure_type")} width={160}
          options={[{ value: "maturity", label: "Maturity" }, { value: "early", label: "Early" }]} />
        <Pick placeholder="Money and Weight" value={f.kind} onChange={up("kind")} width={150} options={KIND_OPTIONS} />
        <Pick placeholder="Active and cancelled" value={f.status} onChange={up("status")} width={160}
          options={[{ value: "active", label: "Active" }, { value: "cancelled", label: "Cancelled" }]} />
      </PeriodBar>
      <PagedReport<ClosureRow> name="Scheme closures" report="scheme/closures" params={{ ...range, ...f }} enabled={ok} columns={cols}
        idOf={(r) => r.id} search="Search Dis. ID, chit, customer…">
        {(d) => (
          <SummaryStrip items={[
            { label: "Closures", value: Number(d?.summary.closures ?? 0) },
            { label: "Maturity / early", value: `${d?.summary.maturity ?? 0} / ${d?.summary.early ?? 0}` },
            { label: "Principal ₹ collected", value: fmtMoney(S(d?.summary, "principal_cost")) },
            { label: "Principal grams", value: g(S(d?.summary, "principal_grams")) },
            { label: "Bonus value", value: fmtMoney(S(d?.summary, "bonus_value")) },
            { label: "Offers", value: fmtMoney(S(d?.summary, "offer_amount")) },
            { label: "Benefits (P&L)", value: fmtMoney(S(d?.summary, "benefits")), tone: "gold" },
            { label: "Cancelled", value: Number(d?.summary.cancelled ?? 0) },
          ]} />
        )}
      </PagedReport>
    </ReportCard>
  );
}

// ================================================================== 6. Disbursement Register
interface MovementRow {
  id: number; entry_date: string; kind: string; disbursement_id: number; disb_no: string; basis: string; chit_id: number; chit_no: string;
  customer_name: string; source_type: string; source_id: number | null; reference: string; amount: string; grams: string | null;
  offer: string; bonus: string; principal: string; cost: string; waiver: string; rounding: string; rate: string | null; mode: string;
  reversed: boolean;
}
const MOVE_LABEL: Record<string, string> = { use: "Used", reversal: "Returned", refund: "Refund" };

export function DisbursementRegisterPage() {
  const [range, setRange, ok] = usePresetRange();
  const { f, setF } = useFilters();
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  const cols: DataColumn<MovementRow>[] = [
    dateCol("entry_date", "Date", (r) => r.entry_date, fmtDate, { sorter: true, alwaysVisible: true }),
    textCol("kind", "Movement", (r) => `${MOVE_LABEL[r.kind] ?? r.kind}${r.reversed ? " (returned later)" : ""}`, { sorter: true }),
    textCol("disb_no", "Dis. ID", (r) => r.disb_no, { sorter: true }),
    chitLink<MovementRow>(),
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    { ...textCol<MovementRow>("reference", "Bill / Order", (r) => r.reference, { sorter: true }),
      render: (r: MovementRow) => r.source_type === "sale" && r.source_id ? <Link to={`/sales/${r.source_id}`}>{r.reference}</Link>
        : r.source_type === "order" && r.source_id ? <Link to={`/products/orders/${r.source_id}`}>{r.reference}</Link> : r.reference || r.mode },
    moneyCol("amount", "Amount ₹", (r) => r.amount, fmtMoney, { sorter: true }),
    weightCol("grams", "Grams", (r) => r.grams),
    moneyCol("waiver", "Waiver ₹", (r) => r.waiver, fmtMoney, { sorter: true }),
    moneyCol("rounding", "Rounding ₹", (r) => r.rounding, fmtMoney, { sorter: true }),
    moneyCol("offer", "Offer part", (r) => r.offer, fmtMoney, { defaultHidden: true }),
    textCol("bonus", "Bonus part", (r) => (r.basis === "WEIGHT" ? g(r.bonus) : fmtMoney(r.bonus)), { defaultHidden: true }),
    textCol("principal", "Principal part", (r) => (r.basis === "WEIGHT" ? g(r.principal) : fmtMoney(r.principal)), { defaultHidden: true }),
    moneyCol("cost", "Cost basis ₹", (r) => r.cost, fmtMoney, { defaultHidden: true }),
    moneyCol("rate", "Rate", (r) => r.rate, fmtMoney, { defaultHidden: true }),
  ];
  return (
    <ReportCard title="Disbursement Register" of="branch"
      note="Every movement of a disbursement: used on a sales bill or moved to a Product Order (not money), returned when the bill or order is cancelled (exactly as used), and refunds (money out). The waiver is a sales discount on the bill.">
      <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
        <Pick placeholder="All movements" value={f.kind} onChange={up("kind")} width={150}
          options={[{ value: "use", label: "Used" }, { value: "reversal", label: "Returned" }, { value: "refund", label: "Refund" }]} />
        <Pick placeholder="Bills and orders" value={f.source_type} onChange={up("source_type")} width={150}
          options={[{ value: "sale", label: "Sales bills" }, { value: "order", label: "Product Orders" }]} />
      </PeriodBar>
      <PagedReport<MovementRow> name="Disbursement register" report="scheme/disbursements" params={{ ...range, ...f }} enabled={ok}
        columns={cols} idOf={(r) => r.id} search="Search Dis. ID, chit, customer, bill…">
        {(d) => (
          <SummaryStrip items={[
            { label: `Used on bills (${d?.summary.use_sale_count ?? 0})`, value: fmtMoney(S(d?.summary, "use_sale_amount")) },
            { label: `Moved to orders (${d?.summary.use_order_count ?? 0})`, value: fmtMoney(S(d?.summary, "use_order_amount")) },
            { label: `Returned from bills (${d?.summary.reversal_sale_count ?? 0})`, value: fmtMoney(S(d?.summary, "reversal_sale_amount")) },
            { label: `Returned from orders (${d?.summary.reversal_order_count ?? 0})`, value: fmtMoney(S(d?.summary, "reversal_order_amount")) },
            { label: "Net used", value: fmtMoney(S(d?.summary, "net_used")), tone: "gold" },
            { label: `Refunds (${d?.summary.refund_count ?? 0})`, value: fmtMoney(S(d?.summary, "refund_amount")) },
            { label: "Waivers (net)", value: fmtMoney(S(d?.summary, "waiver")) },
            { label: "Rounding (net)", value: fmtMoney(S(d?.summary, "rounding")) },
          ]} />
        )}
      </PagedReport>
    </ReportCard>
  );
}

// ================================================================== 7. Unused Disbursements
interface UnusedRow {
  id: number; disb_no: string; disb_date: string; age_days: number; chit_id: number; chit_no: string; customer_id: number; customer_name: string;
  customer_mobile: string; closure_type: string; basis: string; offer_left: string; bonus_left: string; principal_left: string; cost_left: string;
  available_inr: string | null; available_grams: string | null; value_today: string | null;
}

export function UnusedDisbursementsPage() {
  const { f, setF } = useFilters();
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  const cols: DataColumn<UnusedRow>[] = [
    textCol("disb_no", "Dis. ID", (r) => r.disb_no, { sorter: true, alwaysVisible: true }),
    dateCol("disb_date", "Closed on", (r) => r.disb_date, fmtDate, { sorter: true }),
    intCol("age_days", "Days unused", (r) => r.age_days, { sorter: true }),
    chitLink<UnusedRow>(),
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    textCol("customer_mobile", "Mobile", (r) => r.customer_mobile),
    textCol("closure_type", "Closure", (r) => (r.closure_type === "early" ? "Early" : "Maturity"), { sorter: true }),
    moneyCol("available_inr", "Available ₹", (r) => r.available_inr, fmtMoney),
    weightCol("available_grams", "Available grams", (r) => r.available_grams),
    moneyCol("value_today", "Grams at today's rate", (r) => r.value_today, fmtMoney),
    moneyCol("cost_left", "Cost basis ₹", (r) => r.cost_left, fmtMoney, { sorter: true }),
  ];
  return (
    <ReportCard title="Unused Disbursements" of="branch"
      note="Closed chits with value still to be used on a bill or an order. Rupee disbursements in ₹; grams disbursements in grams (plus any offer in ₹), valued at today's 99.9 rate; the cost basis is the ₹ collected for the principal grams still held.">
      <div style={{ marginBottom: 8, display: "flex", gap: 8 }}>
        <Pick placeholder="Rupees and grams" value={f.basis} onChange={up("basis")} width={150}
          options={[{ value: "INR", label: "Rupees" }, { value: "WEIGHT", label: "Grams" }]} />
        <Pick placeholder="Any age" value={f.min_age} onChange={up("min_age")} width={150}
          options={[30, 90, 180, 365].map((d) => ({ value: d, label: `Unused ${d}+ days` }))} />
        <PageActions />
      </div>
      <PagedReport<UnusedRow> name="Unused disbursements" report="scheme/unused" params={f} columns={cols} idOf={(r) => r.id}
        search="Search Dis. ID, chit, customer, mobile…">
        {(d) => (
          <SummaryStrip items={[
            { label: "Disbursements", value: Number(d?.summary.disbursements ?? 0) },
            { label: "Available ₹", value: fmtMoney(S(d?.summary, "available_inr")), tone: "gold" },
            { label: "Available grams", value: g(S(d?.summary, "available_grams")) },
            { label: "Grams at today's rate", value: d?.summary.weight_value ? fmtMoney(String(d.summary.weight_value)) : "No 99.9 rate today" },
            { label: "Cost basis of the grams", value: fmtMoney(S(d?.summary, "weight_cost")) },
          ]} />
        )}
      </PagedReport>
    </ReportCard>
  );
}

// ================================================================== 8. Gift Register
interface GiftRow {
  id: number; issue_date: string; chit_id: number | null; chit_no: string; sale_id: number | null; bill_no: string; customer_name: string;
  scheme_name: string; item: string; hsn_code: string; tagged: boolean; unit_cost: string | null; gst_cost: string | null; gst_amount: string | null; quantity: number;
  employee_name: string; remarks: string; status: string;
}

export function GiftRegisterPage() {
  const { can } = useAuth();
  const [sp] = useSearchParams();
  const [range, setRange, ok] = usePresetRange();
  const { f, setF } = useFilters();
  const cols: DataColumn<GiftRow>[] = [
    dateCol("issue_date", "Date", (r) => r.issue_date, fmtDate, { sorter: true, alwaysVisible: true }),
    { ...textCol<GiftRow>("chit_no", "Given with", (r) => r.chit_no || r.bill_no, { sorter: true }),
      render: (r: GiftRow) => (r.sale_id ? <Link to={`/sales/${r.sale_id}`}>Bill {r.bill_no}</Link> : <Link to={`/schemes/${r.chit_id}`}>Chit {r.chit_no}</Link>) },
    textCol("customer_name", "Given to", (r) => r.customer_name, { sorter: true }),
    textCol("scheme_name", "Scheme", (r) => r.scheme_name, { defaultHidden: true }),
    textCol("item", "Gift", (r) => r.item, { sorter: true }),
    textCol("tagged", "From", (r) => (r.tagged ? "Stock (tag)" : "Bought article")),
    textCol("hsn_code", "HSN", (r) => r.hsn_code, { defaultHidden: true }),
    ...(can("sale:view_cost") ? [
      textCol<GiftRow>("unit_cost", "Cost of one (₹)", (r) => (r.unit_cost == null ? "Not known" : fmtMoney(r.unit_cost))),
      textCol<GiftRow>("gst_cost", "GST in cost (₹)", (r) => (Number(r.gst_cost ?? 0) ? fmtMoney(r.gst_cost) : "")),
      textCol<GiftRow>("gst_amount", "GST paid on it (₹)", (r) => (r.gst_amount == null ? "" : fmtMoney(r.gst_amount)), { defaultHidden: true }),
    ] : []),
    intCol("quantity", "Qty", (r) => r.quantity, { sorter: true }),
    textCol("employee_name", "Given by", (r) => r.employee_name, { sorter: true }),
    textCol("remarks", "Remarks", (r) => r.remarks, { defaultHidden: true }),
    textCol("status", "Status", (r) => (r.status === "cancelled" ? "Cancelled" : "Issued"), { sorter: true }),
  ];
  return (
    <ReportCard title="Gift Register" of="branch" note="Every gift, given with a sale bill or to a scheme member, and the active chits that have not had a gift yet. Only silver pieces are counted in stock.">
      <Tabs defaultActiveKey={sp.get("tab") === "pending" ? "pending" : "issued"} items={[
        { key: "issued", label: "Gifts issued", children: (
          <>
            <PeriodBar range={range} onChange={setRange} onReset={() => setF({})}>
              <Pick placeholder="Issued and cancelled" value={f.status} onChange={(v) => setF({ ...f, status: v })} width={170}
                options={[{ value: "issued", label: "Issued" }, { value: "cancelled", label: "Cancelled" }]} />
              <Pick placeholder="Bills and schemes" value={f.source} onChange={(v) => setF({ ...f, source: v })} width={170}
                options={[{ value: "sale", label: "With a sale bill" }, { value: "chit", label: "With a scheme" }]} />
            </PeriodBar>
            <PagedReport<GiftRow> name="Gift register" report="scheme/gifts" params={{ ...range, ...f }} enabled={ok} columns={cols}
              idOf={(r) => r.id} search="Search bill, chit, customer, gift…">
              {(d) => (
                <SummaryStrip items={[
                  { label: "Gifts issued", value: Number(d?.summary.issues ?? 0) }, { label: "Quantity", value: Number(d?.summary.quantity ?? 0) },
                  ...((d?.summary.by_item as { item: string; quantity: number }[] | undefined) ?? []).slice(0, 4)
                    .map((i) => ({ label: i.item, value: i.quantity })),
                  { label: "Cancelled", value: Number(d?.summary.cancelled ?? 0) },
                ]} />
              )}
            </PagedReport>
          </>
        ) },
        { key: "pending", label: "Pending gifts", children: <ChitReport view="gifts_pending" params={{}} name="Pending gifts" /> },
      ]} />
    </ReportCard>
  );
}

// ================================================================== 9. Employee Performance
interface EmployeeRow { employee: string; enrolments: number; enrolled_instalment: string; receipts: number; collected: string; grams: string; closures: number }

export function SchemeEmployeePage() {
  const [range, setRange, ok] = usePresetRange();
  const { data, error } = useReport<EmployeeRow[]>("scheme/employees", { ...range }, ok);
  const rows = data ?? [];
  return (
    <ReportCard title="Scheme Employee Performance" of="branch" error={error}
      note="Enrolments by the chit's employee, collections by the receipt's agent (imported history is not counted: it was not collected here), closures by the closing employee. Cancelled chits, voided receipts and cancelled closures are left out.">
      <PeriodBar range={range} onChange={setRange} />
      <Section<EmployeeRow> title="By employee" name="Scheme employee performance" range={range} rowKey="employee" rows={rows}
        columns={[{ title: "Employee", dataIndex: "employee" },
          { title: "Enrolments", align: "right", dataIndex: "enrolments", sorter: (a, b) => a.enrolments - b.enrolments },
          { title: "Monthly instalments enrolled", align: "right", render: (_, r) => fmtMoney(r.enrolled_instalment) },
          { title: "Receipts", align: "right", dataIndex: "receipts", sorter: (a, b) => a.receipts - b.receipts },
          { title: "Collected", align: "right", render: (_, r) => fmtMoney(r.collected), sorter: (a, b) => Number(a.collected) - Number(b.collected) },
          { title: "Grams", align: "right", render: (_, r) => g(r.grams) },
          { title: "Closures", align: "right", dataIndex: "closures" }]}
        exportColumns={[{ key: "e", title: "Employee", kind: "text", value: (r) => r.employee },
          { key: "n", title: "Enrolments", kind: "int", value: (r) => r.enrolments },
          { key: "i", title: "Monthly instalments enrolled", kind: "money", value: (r) => r.enrolled_instalment },
          { key: "r", title: "Receipts", kind: "int", value: (r) => r.receipts }, { key: "c", title: "Collected", kind: "money", value: (r) => r.collected },
          { key: "g", title: "Grams", kind: "weight", value: (r) => r.grams }, { key: "x", title: "Closures", kind: "int", value: (r) => r.closures }]} />
    </ReportCard>
  );
}

// ================================================================== 10. Scheme Liability
interface LiabilityRow {
  chit_id: number; chit_no: string; customer_id: number; customer_name: string; scheme_name: string; kind: string; state: string;
  state_label: string; disb_no: string; principal_cost: string; principal_grams: string | null; bonus: string; bonus_unit: string;
  bonus_unrecognised: string; offer: string; opening_inr: string; used_inr: string; refunded_inr: string; forfeited_inr: string;
  available_inr: string; available_grams: string; value_inr: string | null; unrealised: string | null;
}

export function SchemeLiabilityPage() {
  const { f, setF } = useFilters();
  const [asOf, setAsOf] = useState(today());
  const [settled, setSettled] = useState(false);
  const up = (k: string) => (v: string | number | undefined) => setF({ ...f, [k]: v });
  const cols: DataColumn<LiabilityRow>[] = [
    chitLink<LiabilityRow>(),
    textCol("customer_name", "Customer", (r) => r.customer_name, { sorter: true }),
    textCol("scheme_name", "Scheme", (r) => r.scheme_name, { sorter: true, defaultHidden: true }),
    textCol("kind", "Type", (r) => (r.kind === "weight" ? "Weight" : "Money"), { sorter: true }),
    textCol("state_label", "State", (r) => (r.disb_no ? `${r.state_label} · ${r.disb_no}` : r.state_label), { sorter: true }),
    moneyCol("principal_cost", "Principal ₹ (cost)", (r) => r.principal_cost, fmtMoney, { sorter: true }),
    weightCol("principal_grams", "Principal grams", (r) => r.principal_grams, { sorter: true }),
    moneyCol("bonus_inr", "Bonus ₹", (r) => (r.bonus_unit === "g" ? null : r.bonus), fmtMoney),
    weightCol("bonus_g", "Bonus grams", (r) => (r.bonus_unit === "g" ? r.bonus : null)),
    moneyCol("bonus_unrecognised", "Bonus earned, not closed", (r) => r.bonus_unrecognised, fmtMoney, { sorter: true }),
    moneyCol("offer", "Offer", (r) => r.offer, fmtMoney, { sorter: true, defaultHidden: true }),
    moneyCol("used_inr", "Used", (r) => r.used_inr, fmtMoney, { sorter: true }),
    moneyCol("refunded_inr", "Refunded", (r) => r.refunded_inr, fmtMoney, { sorter: true, defaultHidden: true }),
    moneyCol("forfeited_inr", "Forfeited", (r) => r.forfeited_inr, fmtMoney, { defaultHidden: true }),
    moneyCol("available_inr", "Owed ₹", (r) => r.available_inr, fmtMoney, { sorter: true }),
    weightCol("available_grams", "Owed grams", (r) => r.available_grams, { sorter: true }),
    moneyCol("value_inr", "Grams at the day's rate", (r) => r.value_inr, fmtMoney, { sorter: true }),
    moneyCol("unrealised", "Unrealised (value − cost)", (r) => r.unrealised, fmtMoney, { sorter: true }),
  ];
  return (
    <ReportCard title="Scheme Liability" of="branch"
      note="What the shop owes scheme customers at the end of the chosen day, rebuilt from history (payment versions and voids known by then, closures and their cancellations, uses, returns and refunds dated by then). Liability = principal + earned bonus + offer − used + returned − refunded. A matured chit not yet closed shows its earned bonus, which reaches the Profit & Loss only at closure. Grams are valued at that day's 99.9 rate.">
      <div style={{ marginBottom: 8, display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <span>As of</span>
        <DatePicker format="DD-MM-YYYY" allowClear={false} value={dayjs(asOf)} disabledDate={(d) => d.isAfter(dayjs(), "day")}
          onChange={(d) => d && setAsOf(d.format("YYYY-MM-DD"))} />
        <Pick placeholder="Money and Weight" value={f.kind} onChange={up("kind")} width={150} options={KIND_OPTIONS} />
        <Pick placeholder="All states" value={f.state} onChange={up("state")} width={170}
          options={[{ value: "open", label: "Active" }, { value: "matured", label: "Matured – not closed" }, { value: "closed", label: "Closed (disbursement)" }]} />
        <Segmented value={settled ? "all" : "owed"} onChange={(v) => setSettled(v === "all")}
          options={[{ value: "owed", label: "Still owed" }, { value: "all", label: "Include settled" }]} />
        <PageActions />
      </div>
      <PagedReport<LiabilityRow> name="Scheme liability" report="scheme/liability" params={{ as_of: asOf, settled, ...f }} columns={cols}
        idOf={(r) => r.chit_id} search="Search chit, customer, scheme, Dis. ID…">
        {(d) => (
          <>
            <SummaryStrip items={[
              { label: `Chits (${d?.summary.open ?? 0} active · ${d?.summary.matured ?? 0} matured · ${d?.summary.closed ?? 0} closed)`, value: Number(d?.summary.chits ?? 0) },
              { label: "Owed in ₹", value: fmtMoney(S(d?.summary, "available_inr")), tone: "gold" },
              { label: "Owed in grams", value: g(S(d?.summary, "available_grams")) },
              { label: "Grams at the day's rate", value: d?.summary.value_inr ? fmtMoney(String(d.summary.value_inr)) : "No 99.9 rate that day" },
              { label: "Total liability ₹", value: d?.summary.liability_inr ? fmtMoney(String(d.summary.liability_inr)) : "—", tone: "emerald" },
              { label: "Principal ₹ (cost basis)", value: fmtMoney(S(d?.summary, "principal_cost")) },
              { label: "Bonus earned, not closed", value: fmtMoney(S(d?.summary, "bonus_unrecognised")) },
              { label: "Unrealised (grams)", value: d?.summary.unrealised ? fmtMoney(String(d.summary.unrealised)) : "—" },
            ]} />
            {!d || d.summary.rate ? null : <Alert type="warning" showIcon style={{ margin: "8px 0" }}
              message="No 99.9 rate was entered for that day: grams are shown, but not valued." />}
          </>
        )}
      </PagedReport>
    </ReportCard>
  );
}
