/** GST → Registers: every GST register of one month on the shared list (sorting, paging, totals, Excel, PDF, print). */
import { useSearchParams } from "react-router-dom";
import { Alert, Tabs, Tag, Tooltip, Typography } from "antd";
import { Link } from "react-router-dom";
import type { DataColumn } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { PagedTable, Section, dateCol, moneyCol, textCol, usePaged, weightCol } from "@/features/reports/reportKit";
import { errorMessage } from "@/core/api";
import { type TaxDocument, useRegisterState } from "./api";
import { DOC_STATUS, ddmmyyyy } from "./gstRules";
import { DocLink, figureColumns, figureExport, MonthPage, RecordLink, useMonth } from "./gstKit";
import { taxOf } from "./returnRules";
import { CreditRegister } from "./CreditRegister";
import { type DealerNoteRow, fetchRegister, type HsnRow, type Paged, type PurchaseRow, type Register, type SeriesRow, useGstr1, useRegister } from "./returnsApi";

const KINDS: Record<string, { doc: TaxDocument["doc_type"]; label: string }> = {
  sales: { doc: "INV", label: "Sales" }, credit: { doc: "CN", label: "Credit Notes" }, debit: { doc: "DN", label: "Debit Notes" },
  metal: { doc: "MI", label: "Metal Invoices" }, self: { doc: "SI", label: "Self-Invoices" }, vouchers: { doc: "PV", label: "Purchase Vouchers" },
};

export function GstRegistersPage() {
  const month = useMonth();
  const [sp, setSp] = useSearchParams();
  const state = useRegisterState().data;
  const { can } = useAuth();
  const tab = sp.get("tab") ?? "sales";
  const p = month.period ?? "";
  const documents = (key: string) => <DocumentRegister key={`${key}${p}`} period={p} kind={key} />;
  return (
    <MonthPage title="GST Registers" month={month}
      extra={can("report:scheme") ? <Link to="/reports/scheme/gifts">Gift Register</Link> : undefined}>
      <Tabs activeKey={tab} destroyInactiveTabPane
        onChange={(k) => setSp((prev) => { const n = new URLSearchParams(prev); n.set("tab", k); return n; }, { replace: true })}
        items={[
          ...["sales", "credit", "debit", "metal"].map((k) => ({ key: k, label: KINDS[k].label, children: documents(k) })),
          { key: "purchases", label: "Purchases", children: <Purchases key={p} period={p} /> },
          { key: "input-credit", label: "Input credit", children: <CreditRegister key={[p, ...["state", "source", "supplier", "place", "result", "claimed_in", "all"].map((k) => sp.get(k))].join("|")} period={p} /> },
          { key: "dealer-notes", label: "Dealer Credit Notes", children: <DealerNotes key={p} period={p} /> },
          { key: "vouchers", label: KINDS.vouchers.label, children: documents("vouchers") },
          { key: "hsn", label: "HSN / SAC", children: <Hsn period={p} /> },
          { key: "series", label: "Documents Issued", children: <Series period={p} /> },
          ...(state?.reverse_charge || tab === "self" ? [{ key: "self", label: KINDS.self.label, children: documents("self") }] : []),
        ]} />
    </MonthPage>
  );
}

function PagedRegister<T extends object>({ name, register, params, columns, idOf, search, strip }: {
  name: string; register: Register; params: Record<string, unknown>; columns: DataColumn<T>[]; idOf: (r: T) => string | number;
  search: string; strip: (d: Paged<T>) => { label: string; value: React.ReactNode }[];
}) {
  const paged = usePaged();
  const { data, isFetching, error } = useRegister<T>(register, { ...params, ...paged.params });
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error, "Could not load the register.")} style={{ marginBottom: 8 }} /> : null}
      {data && <div style={{ marginBottom: 12 }}><SummaryStrip items={strip(data)} /></div>}
      <PagedTable<T> name={name} rowKey="__key" columns={columns} rows={(data?.items ?? []).map((r) => ({ ...r, __key: idOf(r) }))}
        total={data?.total ?? 0} loading={isFetching} paged={paged} idOf={idOf} searchPlaceholder={search}
        fetchPage={(page, size) => fetchRegister<T>(register, { ...params, ...paged.params, page, page_size: size })} />
    </>
  );
}
const totals = (t: Record<string, string>, more: { label: string; value: React.ReactNode }[] = []) => [
  { label: "Taxable value", value: fmtMoney(t.taxable) }, { label: "CGST", value: fmtMoney(t.cgst) },
  { label: "SGST", value: fmtMoney(t.sgst) }, { label: "IGST", value: fmtMoney(t.igst) }, ...more];

// ------------------------------------------------------------------ documents
type D = TaxDocument;
const s = { sorter: true };

function DocumentRegister({ period, kind }: { period: string; kind: string }) {
  const { doc, label } = KINDS[kind];
  const note = doc === "CN" || doc === "DN";
  const tax = (["cgst", "sgst", "igst"] as const).map((k) => moneyCol<D>(k, k.toUpperCase(), (r) => r[k], fmtMoney, s));
  const original = (r: D) => r.links.map((l) => `${l.no}${l.date ? ` of ${ddmmyyyy(l.date)}` : ""}`).join(", ");
  const columns: DataColumn<D>[] = [
    { ...textCol<D>("doc_no", "Number", (r) => r.doc_no + (r.revision_no > 1 ? ` · rev. ${r.revision_no}` : ""), s), alwaysVisible: true,
      render: (r) => <><DocLink id={r.id} no={r.doc_no} />{r.revision_no > 1 && <div style={{ fontSize: 12, color: "#64748b" }}>revision {r.revision_no}</div>}</> },
    dateCol<D>("document_date", "Date", (r) => r.document_date, ddmmyyyy, s),
    textCol<D>("party_name", doc === "MI" || doc === "SI" ? "Dealer" : "Party", (r) => r.party_name, s),
    ...(doc === "PV" ? [] : [textCol<D>("party_gstin", "GSTIN", (r) => r.party_gstin, s),
      textCol<D>("place_of_supply", "Place of Supply", (r) => r.place_of_supply, s)]),
    ...(note ? [textCol<D>("original", "Original", original), textCol<D>("reason", "Reason", (r) => r.reason, s)] : []),
    ...(doc === "MI" || doc === "PV" ? [weightCol<D>("grams", "Weight", (r) => r.grams)] : []),
    ...(doc === "MI" ? [moneyCol<D>("rate_per_gram", "Rate / g", (r) => r.rate_per_gram, fmtMoney)] : []),
    ...(doc === "PV" ? [textCol<D>("purity", "Purity", (r) => r.purity), textCol<D>("payout", "Settled", (r) => r.payout)]
      : [moneyCol<D>("taxable", "Taxable", (r) => r.taxable, fmtMoney, s), ...tax]),
    moneyCol<D>("total", doc === "PV" ? "Value" : "Total", (r) => r.total, fmtMoney, s),
    { ...textCol<D>("source_ref", doc === "MI" ? "Dealer Transaction" : doc === "SI" ? "Purchase" : "Bill", (r) => r.source_ref),
      render: (r) => <RecordLink type={r.sale_id ? "sale" : r.dealer_transaction_id ? "dealer_transaction" : "purchase"}
        id={r.sale_id ?? r.dealer_transaction_id ?? r.purchase_id}>{r.source_ref}</RecordLink> },
    { ...textCol<D>("status", "Status", (r) => DOC_STATUS[r.status].label + (r.gst_effective ? "" : ", no GST effect"), s),
      render: (r) => <><Tag color={DOC_STATUS[r.status].color}>{DOC_STATUS[r.status].label}</Tag>
        {!r.gst_effective && <Tag color="orange">No GST effect</Tag>}{r.address_missing && <Tag color="orange">Address missing</Tag>}</> },
  ];
  return (
    <>
      {doc === "PV" && <Typography.Paragraph type="secondary">Internal documents for old silver bought from customers. They are not part of any return.</Typography.Paragraph>}
      <PagedRegister<D> name={label} register="documents" params={{ period, doc_type: doc, status: "current" }} columns={columns}
        idOf={(r) => r.id} search="Number, party or GSTIN…"
        strip={(d) => [{ label: "Documents", value: d.total }, ...(doc === "PV" ? [] : totals(d.totals)), { label: doc === "PV" ? "Value" : "Total", value: fmtMoney(d.totals.total) }]} />
    </>
  );
}

// ------------------------------------------------------------------ purchases
function Purchases({ period }: { period: string }) {
  const m = (k: "taxable" | "cgst" | "sgst" | "igst" | "tax", title: string) => moneyCol<PurchaseRow>(k, title, (r) => r[k], fmtMoney, s);
  return (
    <PagedRegister<PurchaseRow> name="Purchases" register="registers/purchases" params={{ period }} idOf={(r) => r.key}
      search="Receipt, dealer, GSTIN or invoice…"
      strip={(d) => [{ label: "Entries", value: d.total }, ...totals(d.totals), { label: "GST, not yet confirmed as credit", value: fmtMoney(d.totals.tax) }]}
      columns={[
        { ...textCol<PurchaseRow>("ref", "Receipt No", (r) => r.ref, s), alwaysVisible: true,
          render: (r) => <><RecordLink type={r.kind === "purchase" ? "purchase" : "dealer_transaction"} id={r.id}>{r.ref}</RecordLink>
            {r.kind === "silver" && <div style={{ fontSize: 12, color: "#64748b" }}>silver received</div>}</> },
        dateCol<PurchaseRow>("date", "Date", (r) => r.date, ddmmyyyy, s),
        textCol<PurchaseRow>("dealer_name", "Dealer", (r) => r.dealer_name, s),
        textCol<PurchaseRow>("dealer_gstin", "GSTIN", (r) => r.dealer_gstin, s),
        textCol<PurchaseRow>("invoice_no", "Dealer Invoice", (r) => r.invoice_no, s),
        dateCol<PurchaseRow>("invoice_date", "Invoice Date", (r) => r.invoice_date, ddmmyyyy, s),
        m("taxable", "Taxable"), m("cgst", "CGST"), m("sgst", "SGST"), m("igst", "IGST"), m("tax", "GST"),
        { ...textCol<PurchaseRow>("warnings", "To check", (r) => [...(r.reverse_charge ? ["Reverse charge"] : []), ...r.warnings].join("; ")), sorter: false,
          render: (r) => <>{r.reverse_charge && <Tag color="blue">Reverse charge</Tag>}{r.warnings.map((w) => <div key={w} style={{ color: "#c2410c", fontSize: 12 }}>{w}</div>)}</> },
      ]} />
  );
}

const NOTE_STATE = { received: { label: "Received", color: "green" }, waiting: { label: "Waiting", color: "orange" }, cancelled: { label: "Cancelled", color: "red" } };
function DealerNotes({ period }: { period: string }) {
  const m = (k: "taxable" | "cgst" | "sgst" | "igst" | "tax", title: string) => moneyCol<DealerNoteRow>(k, title, (r) => r[k], fmtMoney, s);
  return (
    <PagedRegister<DealerNoteRow> name="Dealer Credit Notes" register="registers/dealer-credit-notes" params={{ period }} idOf={(r) => r.key}
      search="Return, dealer, GSTIN or note…"
      strip={(d) => [{ label: "Notes and waiting returns", value: d.total }, ...totals(d.totals), { label: "GST of notes received", value: fmtMoney(d.totals.tax) }]}
      columns={[
        { ...textCol<DealerNoteRow>("return_no", "Return or purchase", (r) => r.return_no, s), alwaysVisible: true,
          render: (r) => <><RecordLink type={r.return_id ? "purchase_return" : "purchase"} id={r.return_id ?? r.purchase_id}>{r.return_no}</RecordLink>
            {!r.return_id && <div style={{ fontSize: 12, color: "#64748b" }}>price changed</div>}</> },
        textCol<DealerNoteRow>("kind", "Kind", (r) => (r.kind === "DN" ? "Debit note" : "Credit note")),
        dateCol<DealerNoteRow>("return_date", "Its Date", (r) => r.return_date, ddmmyyyy, s),
        textCol<DealerNoteRow>("dealer_name", "Dealer", (r) => r.dealer_name, s),
        textCol<DealerNoteRow>("dealer_gstin", "GSTIN", (r) => r.dealer_gstin, s),
        textCol<DealerNoteRow>("note_no", "Dealer Note", (r) => r.note_no, s),
        dateCol<DealerNoteRow>("note_date", "Note Date", (r) => r.note_date, ddmmyyyy, s),
        m("taxable", "Taxable"), m("cgst", "CGST"), m("sgst", "SGST"), m("igst", "IGST"), m("tax", "GST"),
        { ...textCol<DealerNoteRow>("state", "State", (r) => NOTE_STATE[r.state].label, s),
          render: (r) => <Tooltip title={r.state === "waiting" ? "The value and GST are what we expect from the return" : ""}><Tag color={NOTE_STATE[r.state].color}>{NOTE_STATE[r.state].label}</Tag></Tooltip> },
      ]} />
  );
}

// ------------------------------------------------------------------ summaries, from the GSTR-1 working paper
export function Hsn({ period }: { period: string }) {
  const { data } = useGstr1(period);
  const table = (business: boolean) => {
    const rows = (data?.hsn ?? []).filter((r) => r.business === business);
    const name = business ? "Business sales by code" : "Consumer sales by code";
    return (
      <Section<HsnRow> name={name} title={name} rows={rows} rowKey={(r) => `${r.hsn_code}${r.unit_code}${r.rate}`}
        columns={[{ title: "HSN / SAC", dataIndex: "hsn_code" }, { title: "Unit", dataIndex: "unit_code" },
          { title: "Quantity", align: "right", render: (_v, r) => Number(r.quantity).toLocaleString("en-IN", { minimumFractionDigits: 3 }) },
          { title: "Rate", align: "right", render: (_v, r) => `${Number(r.rate)}%` }, ...figureColumns<HsnRow>(),
          { title: "GST", align: "right", render: (_v, r) => fmtMoney(taxOf(r)) }]}
        exportColumns={[{ key: "hsn", title: "HSN / SAC", kind: "text", value: (r) => r.hsn_code }, { key: "unit", title: "Unit", kind: "text", value: (r) => r.unit_code },
          { key: "qty", title: "Quantity", kind: "weight", value: (r) => r.quantity }, { key: "rate", title: "Rate %", kind: "number", value: (r) => r.rate },
          ...figureExport<HsnRow>()]} />
    );
  };
  return <>{table(true)}{table(false)}</>;
}

export function Series({ period }: { period: string }) {
  const { data } = useGstr1(period);
  return (
    <Section<SeriesRow> name="Documents issued" title="Documents issued" rows={data?.series ?? []} rowKey={(r) => r.doc_type + r.first_no}
      note="Each number counts once, however many revisions it has. The document types are to be checked on the portal."
      columns={[{ title: "Series", dataIndex: "nature" }, { title: "First", dataIndex: "first_no" }, { title: "Last", dataIndex: "last_no" },
        { title: "Total", dataIndex: "total", align: "right" }, { title: "Cancelled", dataIndex: "cancelled", align: "right" }, { title: "Net", dataIndex: "net", align: "right" }]}
      exportColumns={[{ key: "nature", title: "Series", kind: "text", value: (r) => r.nature }, { key: "first", title: "First", kind: "text", value: (r) => r.first_no },
        { key: "last", title: "Last", kind: "text", value: (r) => r.last_no }, { key: "total", title: "Total", kind: "int", value: (r) => r.total },
        { key: "cancelled", title: "Cancelled", kind: "int", value: (r) => r.cancelled }, { key: "net", title: "Net", kind: "int", value: (r) => r.net }]} />
  );
}
