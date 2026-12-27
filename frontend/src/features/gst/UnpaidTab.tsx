/** GST → Reconciliation: credit of invoices unpaid after 180 days with its interest, the suppliers who did not file their
 *  return, the portal's credit ledger, and purchases from before the register. The Admin decides; others read. */
import { useState } from "react";
import { Alert, App, Button, Card, DatePicker, Descriptions, Form, Input, InputNumber, Modal, Radio, Select, Space, Switch, Tag, Tooltip, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { Table } from "@/components/SortableTable";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import type { ExportColumn as XCol } from "@/core/listExport";
import { ExcelButton, PdfButton } from "@/features/reports/reportKit";
import {
  type EarlierPurchase, type FilingDocument, type InterestAdjustment, type InterestResult, type InterestRow, type LedgerLine, type SupplierFiling, type UnpaidRow, useCreditLedger, useCreditProblems,
  useEarlier, useGstPost, useInterest, useSupplierFiling, useUnpaid,
} from "./creditApi";
import { useRegisterState } from "./api";
import { CreditDrawer, TextTag } from "./CreditRegister";
import { daysText, filingYears, interestDifference, PROPOSAL, UNPAID_STATE, urgency } from "./creditRules";
import { ddmmyyyy } from "./gstRules";
import { day, money } from "./gstKit";
import { monthName, shortMonth } from "./returnRules";

const muted = { fontSize: 12, color: "#64748b" };
const REASON = [{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }];

/** What keeps the month's GSTR-3B from being recorded. Nobody can pass over it, the Admin included. */
export function CreditProblems({ period }: { period: string }) {
  const { data } = useCreditProblems(period);
  if (!data?.length) return null;
  return <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`The GSTR-3B of ${monthName(period)} cannot be recorded yet`}
    description={<>{data.map((p) => <div key={`${p.code}${p.document_id}${p.entry_id}`}>{p.text}</div>)}<div style={{ ...muted, marginTop: 4 }}>Sales, purchases and payments go on as usual.</div></>} />;
}

// ------------------------------------------------------------------ 180 days
const UNPAID_EXPORT: XCol<UnpaidRow>[] = [
  { key: "ref", title: "Record", kind: "text", value: (r) => r.ref }, { key: "supplier", title: "Supplier", kind: "text", value: (r) => r.supplier_name },
  { key: "gstin", title: "GSTIN", kind: "text", value: (r) => r.supplier_gstin }, { key: "no", title: "Invoice", kind: "text", value: (r) => r.doc_no },
  { key: "date", title: "Invoice date", kind: "date", value: (r) => r.doc_date }, { key: "last", title: "Last day to pay", kind: "date", value: (r) => r.last_day },
  { key: "invoice", title: "Invoice amount", kind: "money", value: (r) => r.invoice }, { key: "unpaid", title: "Unpaid", kind: "money", value: (r) => r.unpaid },
  { key: "risk", title: "GST at stake", kind: "money", value: (r) => r.at_risk }, { key: "reversed", title: "Given back", kind: "money", value: (r) => r.reversed },
  { key: "state", title: "State", kind: "text", value: (r) => UNPAID_STATE[r.state].label },
];

export function UnpaidTab({ period }: { period: string }) {
  const { can } = useAuth();
  const { data, error } = useUnpaid();
  const [deciding, setDeciding] = useState<UnpaidRow | null>(null);
  const [credit, setCredit] = useState<number | null>(null);
  const rows = data ?? [];
  const due = rows.filter((r) => r.state === "decide").length;
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <CreditProblems period={period} />
      <Typography.Paragraph type="secondary">
        A dealer's invoice has to be paid within 180 days of its date. The GST of the part still unpaid is then given back with interest, and claimed again when that part is paid.
        Money, silver, goods sent back and a set-off all count as payment.
      </Typography.Paragraph>
      <Space className="no-print" style={{ marginBottom: 8 }}>
        <ExcelButton<UnpaidRow> name="Unpaid after 180 days" rows={rows} columns={UNPAID_EXPORT} /><PdfButton<UnpaidRow> name="Unpaid after 180 days" rows={rows} columns={UNPAID_EXPORT} />
        {due > 0 && <Tag color="red">{due} to decide</Tag>}
      </Space>
      <Table<UnpaidRow> size="small" rowKey="document_id" dataSource={rows} scroll={{ x: true }} pagination={rows.length > 50 ? { pageSize: 50 } : false}
        locale={{ emptyText: "No invoice is near or past its 180 days." }} columns={[
          { title: "Record", render: (_v, r) => <><a onClick={() => setCredit(r.document_id)}>{r.ref}</a><div style={muted}>{r.doc_no}{r.doc_date ? ` of ${ddmmyyyy(r.doc_date)}` : ""}</div></> },
          { title: "Supplier", render: (_v, r) => <>{r.supplier_name}<div style={muted}>{r.supplier_gstin}</div></> },
          { title: "Last day to pay", render: (_v, r) => <>{day(r.last_day)}<div style={{ fontSize: 12, color: urgency(r.days_left) }}>{daysText(r.days_left)}</div></> },
          { title: "Invoice", align: "right", render: (_v, r) => <>{money(r.invoice)}{Number(r.returned) > 0 && <div style={muted}>sent back {money(r.returned)}</div>}</> },
          { title: "Unpaid", align: "right", render: (_v, r) => <b>{money(r.unpaid)}</b> },
          { title: <Tooltip title="The GST of the unpaid part">GST at stake</Tooltip>, align: "right", render: (_v, r) => <>{money(r.at_risk)}<div style={muted}>of {money(r.tax)}</div></> },
          { title: "Given back", align: "right", render: (_v, r) => (Number(r.reversed) ? money(r.reversed) : "—") },
          { title: "State", render: (_v, r) => <TextTag of={UNPAID_STATE[r.state]} /> },
          { title: "", render: (_v, r) => r.proposal && <>{PROPOSAL[r.proposal.kind]} <b>{money(r.proposal.amount.total)}</b><div style={muted}>{r.proposal.can_decide ? `in the return of ${shortMonth(r.proposal.period)}` : `can be decided from ${shortMonth(r.proposal.period)}`}</div>
            {can("gst:itc") && r.proposal.can_decide && <Button size="small" type="primary" className="no-print" onClick={() => setDeciding(r)}>Decide</Button>}</> },
        ]} />
      <Interest period={period} />
      {deciding && <DecideForm row={deciding} onClose={() => setDeciding(null)} />}
      {credit && <CreditDrawer id={credit} onClose={() => setCredit(null)} />}
    </>
  );
}

function DecideForm({ row, onClose }: { row: UnpaidRow; onClose: () => void }) {
  const { message } = App.useApp();
  const post = useGstPost();
  const [note, setNote] = useState("");
  const p = row.proposal!;
  async function submit() {
    try {
      await post.mutateAsync({ path: `unpaid-180/${row.document_id}`, body: { amount: { cgst: p.amount.cgst, sgst: p.amount.sgst, igst: p.amount.igst }, note: note.trim() } });
      message.success("Saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={`${PROPOSAL[p.kind]} ${money(p.amount.total)}`} okText={PROPOSAL[p.kind].split(" ")[0] === "Change" ? "Change" : PROPOSAL[p.kind]} onOk={submit} onCancel={onClose} confirmLoading={post.isPending}>
      <Typography.Paragraph>{row.ref}, {row.supplier_name}. As on {day(p.as_of)}:</Typography.Paragraph>
      <Descriptions size="small" bordered column={1}>
        <Descriptions.Item label="Invoice">{money(p.invoice)}</Descriptions.Item>
        {Number(p.returned) > 0 && <Descriptions.Item label="Goods sent back">{money(p.returned)}</Descriptions.Item>}
        <Descriptions.Item label="Unpaid">{money(p.unpaid)} of {money(p.kept)}</Descriptions.Item>
        <Descriptions.Item label="GST of the invoice">{money(row.tax)}</Descriptions.Item>
        <Descriptions.Item label={PROPOSAL[p.kind]}><b>{money(p.amount.total)}</b> <span style={muted}>CGST {money(p.amount.cgst)}, SGST {money(p.amount.sgst)}, IGST {money(p.amount.igst)}</span></Descriptions.Item>
        <Descriptions.Item label="Return of">{monthName(p.period)}</Descriptions.Item>
      </Descriptions>
      <Input.TextArea rows={2} maxLength={500} style={{ marginTop: 12 }} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
    </Modal>
  );
}

// ------------------------------------------------------------------ interest
const Working = ({ r, chosen }: { r: InterestResult; chosen: boolean }) => (
  <>{r.interest == null ? <Tooltip title={r.problem}><Tag color="orange">Not known</Tag></Tooltip> : <b style={{ color: chosen ? "#047857" : undefined }}>{money(r.interest)}</b>}
    {r.interest == null ? <div style={{ ...muted, maxWidth: 240 }}>{r.problem}</div> : r.parts.map((p, i) => <div key={i} style={muted}>{money(p.amount)}, {ddmmyyyy(p.since)} to {ddmmyyyy(p.until)}, {p.days} days: {money(p.interest)}</div>)}</>
);

function Interest({ period }: { period: string }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const post = useGstPost();
  const [filed, setFiled] = useState<Dayjs>(() => dayjs(`${period}-20`).add(1, "month"));
  const [changing, setChanging] = useState<InterestRow | null>(null);
  const { data } = useInterest(filed.format("YYYY-MM-DD"), period);
  if (!data?.length) return null;
  const none = data.some((r) => r.cause === "unpaid_180" && r.method == null);
  async function review(r: InterestRow, x: InterestResult) {
    try { await post.mutateAsync({ path: `reversal-interest/${r.entry_id}`, body: { filed_on: filed.format("YYYY-MM-DD"), interest: x.interest } }); message.success("Interest reviewed"); }
    catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Card size="small" title={`Interest on credit given back in ${monthName(period)}`} style={{ marginTop: 16 }}
      extra={<Space>Return filed on <DatePicker allowClear={false} format="DD-MM-YYYY" value={filed} onChange={(v) => v && setFiled(v)} /></Space>}>
      {none && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="The interest method is not confirmed. Both results are only for comparison, and the return waits."
        description="Once the GST consultant has confirmed method A or B, the Admin enters it in Settings → GST → Options." />}
      <Table<InterestRow> size="small" rowKey="entry_id" dataSource={data} pagination={false} scroll={{ x: true }} columns={[
        { title: "Record", render: (_v, r) => <>{r.ref}<div style={muted}>{r.supplier_name}</div></> },
        { title: "Why", render: (_v, r) => (r.cause === "unpaid_180" ? "Unpaid after 180 days" : <Tooltip title="Whether interest is due depends on the case. A person chooses the result, or explains in Returns → GSTR-3B why there is none.">Claimed by mistake</Tooltip>) }, { title: "Given back", align: "right", render: (_v, r) => <>{money(r.amount.total)}<div style={muted}>on {day(r.given_back_on)}</div></> },
        { title: <Tooltip title="On the whole amount, from the claim">Method A</Tooltip>, render: (_v, r) => <Working r={r.method_a} chosen={r.method === "a"} /> },
        { title: <Tooltip title="Only on the credit that was really used, from its use. It needs the lines of the Credit Ledger.">Method B</Tooltip>, render: (_v, r) => <Working r={r.method_b} chosen={r.method === "b"} /> },
        { title: "Reviewed", render: (_v, r) => (r.reviewed == null ? <Tag color="orange">Not yet</Tag> : <><Tag color={r.adjustment ? "blue" : "green"}>{money(r.reviewed)}</Tag>{r.adjustments.map((a) => <Adjusted key={a.at + a.adjusted} a={a} now={a.at === r.adjustment?.at} />)}</>) },
        ...(can("gst:itc") ? [{ title: "", className: "no-print", render: (_v: unknown, r: InterestRow) => {
          const may = r.cause !== "unpaid_180" ? [r.method_a, r.method_b] : r.method === "a" ? [r.method_a] : r.method === "b" ? [r.method_b] : [];
          const open = r.planned ? may.filter((x, i) => x.interest != null && x.interest !== r.reviewed && may.findIndex((y) => y.interest === x.interest) === i) : [];
          return <Space size={4}>{open.map((x) => <Button key={x.interest} size="small" loading={post.isPending} onClick={() => review(r, x)}>Confirm {money(x.interest)}</Button>)}
            {r.planned && r.cause === "unpaid_180" && may.some((x) => x.interest != null) && <Button size="small" onClick={() => setChanging(r)}>Adjust</Button>}</Space>;
        } }] : []),
      ]} />
      {changing && <AdjustForm row={changing} filedOn={filed.format("YYYY-MM-DD")} onClose={() => setChanging(null)} />}
    </Card>
  );
}

const Adjusted = ({ a, now }: { a: InterestAdjustment; now: boolean }) => (
  <div style={{ ...muted, maxWidth: 260, textDecoration: now ? undefined : "line-through" }}>
    Adjusted from {money(a.calculated)} to {money(a.adjusted)} ({interestDifference(a.calculated, a.adjusted)}) by {a.actor_name}, {dayjs(a.at).format("DD-MM-YYYY HH:mm")}: {a.reason}
  </div>
);

/** The interest of a 180-day reversal, changed by the Admin. The ERP's own figure stays beside it. */
function AdjustForm({ row, filedOn, onClose }: { row: InterestRow; filedOn: string; onClose: () => void }) {
  const { message } = App.useApp();
  const post = useGstPost();
  const [form] = Form.useForm();
  const adjusted = Form.useWatch("adjusted", form) as string | null | undefined;
  const calculated = (row.method === "b" ? row.method_b : row.method_a).interest!;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await post.mutateAsync({ path: `reversal-interest/${row.entry_id}`, body: { filed_on: filedOn, interest: calculated, adjusted: v.adjusted, reason: v.reason.trim() } });
      message.success("Interest adjusted");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={`Adjust the interest of ${row.ref}`} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={post.isPending}>
      <Descriptions size="small" bordered column={1} style={{ marginBottom: 12 }}>
        <Descriptions.Item label={`Worked out for ${ddmmyyyy(filedOn)}`}>{money(calculated)}</Descriptions.Item>
        <Descriptions.Item label="Difference">{adjusted == null || adjusted === "" ? "—" : interestDifference(calculated, String(adjusted))}</Descriptions.Item>
      </Descriptions>
      <Form form={form} layout="vertical">
        <Form.Item name="adjusted" label="Interest to pay" rules={[{ required: true, message: "Enter the amount" },
          { validator: (_r, v) => (v != null && v !== "" && Number(v) === Number(calculated) ? Promise.reject(new Error("This is the worked out amount: use Confirm instead.")) : Promise.resolve()) }]}>
          <InputNumber stringMode min="0" precision={2} style={{ width: "100%" }} /></Form.Item>
        <Form.Item name="reason" label="Reason" rules={REASON}><Input.TextArea rows={2} maxLength={500} /></Form.Item>
      </Form>
      <Typography.Text type="secondary">Both amounts, the difference, your name and the time are kept. If the return is filed on another day, look at it again.</Typography.Text>
    </Modal>
  );
}

// ------------------------------------------------------------------ the portal's credit ledger
const LEDGER_EXPORT: XCol<LedgerLine>[] = [
  { key: "date", title: "Date", kind: "date", value: (r) => r.entry_date }, { key: "ref", title: "Reference", kind: "text", value: (r) => r.reference },
  { key: "kind", title: "Kind", kind: "text", value: (r) => (r.kind === "credit" ? "Credit added" : "Credit used") },
  ...(["cgst", "sgst", "igst"] as const).map((k): XCol<LedgerLine> => ({ key: k, title: k.toUpperCase(), kind: "money", value: (r) => r[k] })),
  ...(["balance_cgst", "balance_sgst", "balance_igst"] as const).map((k): XCol<LedgerLine> => ({ key: k, title: `Balance ${k.slice(8).toUpperCase()}`, kind: "money", value: (r) => r[k] })),
  { key: "status", title: "State", kind: "text", value: (r) => (r.status === "active" ? "" : `Corrected: ${r.reason}`) },
];

export function CreditLedgerTab() {
  const { can } = useAuth();
  const { data, error } = useCreditLedger();
  const [adding, setAdding] = useState(false);
  const [wrong, setWrong] = useState<LedgerLine | null>(null);
  const rows = data ?? [];
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Typography.Paragraph type="secondary">
        Lines copied from the Electronic Credit Ledger of the GST portal, oldest first. They show when credit was really used, which interest method B needs.
        While lines are missing, that interest is shown as not known, never as zero.
      </Typography.Paragraph>
      <Space className="no-print" style={{ marginBottom: 8 }}>
        {can("gst:close") && <Button type="primary" onClick={() => setAdding(true)}>Add a line</Button>}
        <ExcelButton<LedgerLine> name="Credit Ledger" rows={rows} columns={LEDGER_EXPORT} /><PdfButton<LedgerLine> name="Credit Ledger" rows={rows} columns={LEDGER_EXPORT} />
      </Space>
      <Table<LedgerLine> size="small" rowKey="id" dataSource={rows} scroll={{ x: true }} pagination={rows.length > 50 ? { pageSize: 50 } : false} locale={{ emptyText: "No line has been entered." }} columns={[
        { title: "Date", render: (_v, r) => day(r.entry_date) }, { title: "Reference", dataIndex: "reference" },
        { title: "Kind", render: (_v, r) => (r.kind === "credit" ? <Tag color="green">Credit added</Tag> : <Tag color="blue">Credit used</Tag>) },
        { title: "Return", render: (_v, r) => (r.return_period ? shortMonth(r.return_period) : "—") },
        ...(["cgst", "sgst", "igst"] as const).map((k) => ({ title: k.toUpperCase(), align: "right" as const, render: (_v: unknown, r: LedgerLine) => money(r[k]) })),
        ...(["balance_cgst", "balance_sgst", "balance_igst"] as const).map((k) => ({ title: `Balance ${k.slice(8).toUpperCase()}`, align: "right" as const, render: (_v: unknown, r: LedgerLine) => money(r[k]) })),
        { title: "", render: (_v, r) => (r.status !== "active" ? <Tag title={r.reason}>Corrected</Tag> : <>
          {!r.follows && <Tooltip title="Its balance does not follow from the line before: a line is missing or an amount is wrong"><Tag color="red">Does not follow</Tag></Tooltip>}
          {can("gst:close") && <Button size="small" type="link" className="no-print" onClick={() => setWrong(r)}>Wrong line</Button>}</>) },
      ]} />
      {adding && <LineForm onClose={() => setAdding(false)} />}
      {wrong && <ReasonForm title={`Mark the line of ${day(wrong.entry_date)} as wrong`} help="It stays in the list as corrected. Enter the right line afterwards." path={`credit-ledger/${wrong.id}/correct`} onClose={() => setWrong(null)} />}
    </>
  );
}

function ReasonForm({ title, help, path, body, onClose }: { title: string; help: string; path: string; body?: Record<string, unknown>; onClose: (done: boolean) => void }) {
  const { message } = App.useApp();
  const post = useGstPost();
  const [reason, setReason] = useState("");
  return (
    <Modal open title={title} okText="Save" onCancel={() => onClose(false)} confirmLoading={post.isPending} okButtonProps={{ disabled: reason.trim().length < 5 }}
      onOk={async () => { try { await post.mutateAsync({ path, body: { ...body, reason: reason.trim() } }); message.success("Saved"); onClose(true); } catch (e) { message.error(errorMessage(e), 8); } }}>
      <Typography.Paragraph>{help}</Typography.Paragraph>
      <Input.TextArea rows={2} maxLength={500} placeholder="Reason (at least 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

function LineForm({ onClose }: { onClose: () => void }) {
  const { message } = App.useApp();
  const post = useGstPost();
  const [form] = Form.useForm();
  const n = (v: unknown) => (v == null || v === "" ? "0" : String(v));
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await post.mutateAsync({ path: "credit-ledger", body: { entry_date: v.date.format("YYYY-MM-DD"), kind: v.kind, reference: v.reference ?? "", return_period: v.month ? v.month.format("YYYY-MM") : null,
        cgst: n(v.cgst), sgst: n(v.sgst), igst: n(v.igst), balance: { cgst: n(v.bc), sgst: n(v.bs), igst: n(v.bi) } } });
      message.success("Line saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  const box = (name: string, label: string) => <Form.Item name={name} label={label} style={{ flex: 1 }}><InputNumber stringMode min="0" precision={2} style={{ width: "100%" }} /></Form.Item>;
  return (
    <Modal open title="Line of the Electronic Credit Ledger" okText="Save" onOk={submit} onCancel={onClose} confirmLoading={post.isPending}>
      <Form form={form} layout="vertical" initialValues={{ kind: "credit" }}>
        <Form.Item name="kind"><Radio.Group options={[{ value: "credit", label: "Credit added" }, { value: "debit", label: "Credit used or given back" }]} /></Form.Item>
        <Form.Item name="date" label="Date" rules={[{ required: true, message: "Choose the day" }]}><DatePicker format="DD-MM-YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isAfter(dayjs(), "day")} /></Form.Item>
        <Space style={{ display: "flex" }}><Form.Item name="reference" label="Reference number"><Input maxLength={60} /></Form.Item>
          <Form.Item name="month" label="Return of"><DatePicker picker="month" format="MMM YYYY" /></Form.Item></Space>
        <Space style={{ display: "flex" }}>{box("cgst", "CGST")}{box("sgst", "SGST")}{box("igst", "IGST")}</Space>
        <Typography.Text type="secondary">Balance after this line, as the portal shows it</Typography.Text>
        <Space style={{ display: "flex" }}>{box("bc", "CGST")}{box("bs", "SGST")}{box("bi", "IGST")}</Space>
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ suppliers who did not file (Rule 37A)
const FILING: Record<string, [string, string]> = { to_check: ["To check", "orange"], filed: ["Filed", "green"], supplier_not_filed: ["Not filed: given back", "red"] };
type FlatFiling = FilingDocument & { supplier: string; gstin: string };
const FILING_EXPORT: XCol<FlatFiling>[] = [
  { key: "supplier", title: "Supplier", kind: "text", value: (r) => r.supplier }, { key: "gstin", title: "GSTIN", kind: "text", value: (r) => r.gstin },
  { key: "no", title: "Invoice", kind: "text", value: (r) => r.doc_no }, { key: "period", title: "Supplier's return of", kind: "text", value: (r) => shortMonth(r.period) },
  { key: "claimed", title: "GST claimed", kind: "money", value: (r) => r.claimed }, { key: "state", title: "Answer", kind: "text", value: (r) => FILING[r.state]?.[0] ?? r.state },
];

export function SupplierFilingTab() {
  const { can } = useAuth();
  const years = filingYears(useRegisterState().data?.today ?? dayjs().format("YYYY-MM-DD"));
  const [chosen, setFy] = useState("");
  const fy = chosen || years[1];
  const [ask, setAsk] = useState<{ ids: number[]; filed: boolean; name: string } | null>(null);
  const { data, error } = useSupplierFiling(fy);
  const flat = (data?.suppliers ?? []).flatMap((s) => s.documents.map((d) => ({ ...d, supplier: s.supplier_name, gstin: s.supplier_gstin })));
  const act = can("gst:itc");
  const buttons = (ids: number[], name: string) => <Space size={4} className="no-print">
    <Button size="small" onClick={() => setAsk({ ids, filed: true, name })}>Filed</Button><Button size="small" danger onClick={() => setAsk({ ids, filed: false, name })}>Not filed</Button></Space>;
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Typography.Paragraph type="secondary">
        Once a year: a supplier must have filed its own GSTR-3B for the month of its invoice. {data && <>For credit claimed in {fy}, check it on the portal by <b>{day(data.check_by)}</b>. Credit of a supplier who had not
        filed is given back by <b>{day(data.reverse_by)}</b> and claimed again once it files.</>}
      </Typography.Paragraph>
      <Space className="no-print" style={{ marginBottom: 8 }}>
        <Select aria-label="Year" value={fy} onChange={setFy} style={{ width: 160 }} options={years.map((y) => ({ value: y, label: `Claimed in ${y}` }))} />
        <ExcelButton<FlatFiling> name={`Suppliers' returns ${fy}`} rows={flat} columns={FILING_EXPORT} /><PdfButton<FlatFiling> name="Suppliers' returns" rows={flat} columns={FILING_EXPORT} />
      </Space>
      <Table<SupplierFiling> size="small" rowKey="supplier_gstin" dataSource={data?.suppliers ?? []} pagination={false} locale={{ emptyText: "No credit was claimed in this year." }}
        expandable={{ expandedRowRender: (s) => <Table<FilingDocument> size="small" rowKey="id" pagination={false} dataSource={s.documents} columns={[
          { title: "Record", dataIndex: "ref" }, { title: "Invoice", render: (_v, d) => <>{d.doc_no}<div style={muted}>{day(d.doc_date)}</div></> }, { title: "Supplier's return of", render: (_v, d) => monthName(d.period) },
          { title: "GST claimed", align: "right", render: (_v, d) => money(d.claimed) }, { title: "Answer", render: (_v, d) => <><Tag color={FILING[d.state]?.[1]}>{FILING[d.state]?.[0] ?? d.state}</Tag>{d.note && <div style={muted}>{d.note}</div>}</> },
          ...(act ? [{ title: "", render: (_v: unknown, d: FilingDocument) => buttons([d.id], `${s.supplier_name}, ${d.doc_no}`) }] : [])]} /> }}
        columns={[{ title: "Supplier", render: (_v, s) => <>{s.supplier_name}<div style={muted}>{s.supplier_gstin}</div></> }, { title: "Invoices", align: "right", render: (_v, s) => s.documents.length },
          { title: "GST claimed", align: "right", render: (_v, s) => money(s.claimed) }, { title: "", render: (_v, s) => (s.to_check ? <Tag color="orange">{s.to_check} to check</Tag> : <Tag color="green">Checked</Tag>) },
          ...(act ? [{ title: "", render: (_v: unknown, s: SupplierFiling) => s.to_check > 0 && buttons(s.documents.filter((d) => d.state === "to_check").map((d) => d.id), s.supplier_name) }] : [])]} />
      {ask && <ReasonForm title={`${ask.name}: ${ask.filed ? "return filed" : "return not filed"}`} path={`supplier-filing/${fy}`} body={{ document_ids: ask.ids, filed: ask.filed }}
        help={`${ask.ids.length} invoice(s). ${ask.filed ? "The credit stays, or is claimed again if it was given back for this reason and nothing else holds it." : "Their credit is given back in the next return that is still open."}`} onClose={() => setAsk(null)} />}
    </>
  );
}

// ------------------------------------------------------------------ purchases from before the register
/** Opens from the input credit register. */
export function EarlierPurchases({ onClose }: { onClose: () => void }) {
  const { data, error } = useEarlier(true);
  const { message } = App.useApp();
  const post = useGstPost();
  const [picked, setPicked] = useState<EarlierPurchase | null>(null);
  const [claimed, setClaimed] = useState(true);
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v || !picked) return;
    const n = (x: unknown) => (claimed && x != null && x !== "" ? String(x) : "0");
    try {
      await post.mutateAsync({ path: "earlier-purchases", body: { purchase_id: picked.purchase_id, claimed: { cgst: n(v.cgst), sgst: n(v.sgst), igst: n(v.igst) },
        claimed_on: claimed && v.on ? v.on.format("YYYY-MM-DD") : null, reason: v.reason } });
      message.success(`${picked.ref} added`);
      setPicked(null);
      form.resetFields();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open width={860} title="Purchases from before the GST register" footer={null} onCancel={onClose}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Add only a purchase whose GST still matters: it was claimed and the dealer is not fully paid, or it was never claimed. Nothing is claimed twice." />
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Table<EarlierPurchase> size="small" rowKey="purchase_id" dataSource={data ?? []} pagination={{ pageSize: 10, hideOnSinglePage: true }} columns={[
        { title: "Receipt", render: (_v, r) => <>{r.ref}<div style={muted}>{day(r.entry_date)}</div></> }, { title: "Dealer", dataIndex: "dealer_name" },
        { title: "Invoice", render: (_v, r) => <>{r.invoice_no || "—"}<div style={muted}>{day(r.invoice_date)}</div></> }, { title: "GST", align: "right", render: (_v, r) => money(r.tax) },
        { title: "", render: (_v, r) => r.on_credit && <Tag color="orange">Not fully paid</Tag> },
        { title: "", render: (_v, r) => <Button size="small" onClick={() => setPicked(r)}>Add</Button> }]} />
      {picked && <Modal open title={`Add ${picked.ref} (GST ${money(picked.tax)})`} okText="Add" onOk={submit} onCancel={() => setPicked(null)} confirmLoading={post.isPending}>
        <Form form={form} layout="vertical">
          <Form.Item label="Its GST was already claimed in a return"><Switch checked={claimed} onChange={setClaimed} /></Form.Item>
          {claimed && <><Space style={{ display: "flex" }}>{(["cgst", "sgst", "igst"] as const).map((k) => <Form.Item key={k} name={k} label={`${k.toUpperCase()} claimed`}><InputNumber stringMode min="0" precision={2} /></Form.Item>)}</Space>
            <Form.Item name="on" label="That return was filed on" rules={[{ required: true, message: "Choose the day" }]}><DatePicker format="DD-MM-YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isAfter(dayjs(), "day")} /></Form.Item></>}
          <Form.Item name="reason" label="Reason" rules={REASON}><Input.TextArea rows={2} maxLength={500} /></Form.Item>
        </Form>
      </Modal>}
    </Modal>
  );
}
