/** GST → Periods: one row per month, its review and the returns recorded for it, and the corrections of filed returns.
 *  A month ends by its date; the accountant files on the portal and the Admin records here what was filed. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Select, Space, Spin, Tag, Tooltip, Typography } from "antd";
import dayjs from "dayjs";
import { Table } from "@/components/SortableTable";
import { errorMessage } from "@/core/api";
import { gstinProblem } from "@/core/gstin";
import { useAuth } from "@/core/auth";
import { ExcelButton, PageActions, PdfButton, ReportCard } from "@/features/reports/reportKit";
import { Filing3bForm } from "./Filing3bForm";
import { day, DocLink, FiguresText, money, NotStarted, StatusTag } from "./gstKit";
import { arnProblem, CORRECTION_KIND, CORRECTION_STATUS, type Figures, type Form as FormName, FORM_NAME, isZero, minus, monthName, nextForms, ROUTE, same, shortMonth, taxOf } from "./returnRules";
import { type Correction, type Filing, MENU, type MonthRow, useAddCorrection, useCorrections, useGstMonth, useGstMonths, useGstr1, useMonthDocuments, useRecordFiling, useReopen, useReview, useWithdrawCorrection } from "./returnsApi";

const muted = { fontSize: 12, color: "#64748b" };
const REASON = [{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }];
const ZERO: Figures = { taxable: "0.00", cgst: "0.00", sgst: "0.00", igst: "0.00" };
const sum = (rows: Figures[]) => rows.reduce((a, r) => minus(a, minus(ZERO, r)), ZERO);

export function GstPeriodsPage() {
  const { can } = useAuth();
  const { data: months, isLoading, error } = useGstMonths();
  const { data: corrections } = useCorrections();
  const [reviewing, setReviewing] = useState<MonthRow | null>(null);
  const [filing, setFiling] = useState<{ month: MonthRow; form: FormName } | null>(null);
  const [reopening, setReopening] = useState<MonthRow | null>(null);
  const waiting = (m: MonthRow) => (corrections ?? []).some((c) => c.period === m.period && c.route === "gstr1a" && c.status === "open");
  const close = can("gst:close");
  return (
    <ReportCard title="GST Periods" error={error} noExport={!can("gst:export")}
      note="A month ends by itself on its last day. The accountant files on the portal; what was filed is recorded here and never changes afterwards.">
      <Space wrap className="no-print" style={{ marginBottom: 12 }}>
        <PageActions queryKey={MENU} />
        {close && Boolean(months?.length) && <Link to="/sales/add?missed=1"><Button>Record a missed sale</Button></Link>}
      </Space>
      {isLoading ? <Spin /> : !months?.length ? (error ? null : <NotStarted />) : <>
        <Table<MonthRow> size="small" rowKey="period" dataSource={months} pagination={months.length > 24 ? { pageSize: 24 } : false} scroll={{ x: true }}
          expandable={{ rowExpandable: (m) => m.filings.length > 0 || Boolean(m.note), expandedRowRender: (m) => <History month={m} /> }}
          columns={[
            { title: "Month", render: (_v, m) => <Link to={`/gst/returns?month=${m.period}`}><b>{monthName(m.period)}</b></Link> },
            { title: "Status", render: (_v, m) => <Space size={4} wrap><StatusTag status={m.status} />
              {m.late && <Tooltip title="Past the usual date"><Tag color="red">{m.late} late</Tag></Tooltip>}</Space> },
            { title: "Documents", dataIndex: "documents", align: "right" },
            { title: "Sales value", align: "right", render: (_v, m) => money(m.total.taxable) },
            { title: "Sales GST", align: "right", render: (_v, m) => money(taxOf(m.total)) },
            ...(["GSTR1", "GSTR1A", "GSTR3B"] as const).map((f) => ({ title: FORM_NAME[f], render: (_v: unknown, m: MonthRow) => {
              const x = m.filings.find((y) => y.form === f);
              if (x) return <>{day(x.filed_on)}<div style={muted}>{x.arn}</div>{!isZero(x.difference) && f !== "GSTR3B" && <Tag color="orange">Other figures</Tag>}</>;
              return f === "GSTR1A" ? "—" : <span style={muted}>usually by {day(f === "GSTR1" ? m.gstr1_due : m.gstr3b_due)}</span>;
            } })),
            ...(close ? [{ title: "", render: (_v: unknown, m: MonthRow) => (
              <Space size={4} wrap className="no-print">
                {m.status === "ended" && <Button size="small" onClick={() => setReviewing(m)}>Review</Button>}
                {m.status === "reviewed" && <Button size="small" onClick={() => setReopening(m)}>Undo review</Button>}
                {nextForms(m.status, m.filings.map((x) => x.form), waiting(m)).map((f) => <Button key={f} size="small" type="primary" onClick={() => setFiling({ month: m, form: f })}>Record {FORM_NAME[f]}</Button>)}
              </Space>) }] : []),
          ]} />
        <Corrections months={months} rows={corrections ?? []} />
      </>}
      {reviewing && <ReviewForm month={reviewing} onClose={() => setReviewing(null)} />}
      {reopening && <ReasonForm title={`Undo the review of ${monthName(reopening.period)}`} month={reopening} onClose={() => setReopening(null)} />}
      {filing?.form === "GSTR3B" && <Filing3bForm month={filing.month} onClose={() => setFiling(null)} />}
      {filing && filing.form !== "GSTR3B" && <FilingForm month={filing.month} form={filing.form} corrections={(corrections ?? []).filter((c) => c.period === filing.month.period && c.route === "gstr1a" && c.status === "open")} onClose={() => setFiling(null)} />}
    </ReportCard>
  );
}

function History({ month }: { month: MonthRow }) {
  return (
    <>
      {month.reviewed_at && <div style={muted}>Reviewed on {day(month.reviewed_at)} by {month.reviewed_by_name}</div>}
      {month.note && <div style={muted}>Note: {month.note}</div>}
      {month.filings.length > 0 && <Table<Filing> size="small" rowKey="form" pagination={false} dataSource={month.filings} columns={[
        { title: "Return", render: (_v, f) => FORM_NAME[f.form] }, { title: "Filed on", render: (_v, f) => day(f.filed_on) }, { title: "ARN", dataIndex: "arn" },
        { title: "Portal", render: (_v, f) => <FiguresText f={f.portal} /> }, { title: "ERP at that time", render: (_v, f) => <FiguresText f={f.figures} /> },
        { title: "Portal less ERP", render: (_v, f) => (isZero(f.difference) ? <Tag color="green">Same</Tag> : <FiguresText f={f.difference} />) },
        { title: "Remarks", render: (_v, f) => <>{f.open_exceptions > 0 && <Tag color="orange">Filed with {f.open_exceptions} open point(s)</Tag>}{f.reason}</> },
        { title: "Recorded", render: (_v, f) => <>{day(f.created_at)}<div style={muted}>{f.created_by_name}</div></> }]} />}
    </>
  );
}

// ------------------------------------------------------------------ steps
function ReviewForm({ month, onClose }: { month: MonthRow; onClose: () => void }) {
  const { message } = App.useApp();
  const { data, error } = useGstMonth(month.period);
  const review = useReview();
  const [note, setNote] = useState("");
  return (
    <Modal open title={`Review ${monthName(month.period)}`} okText="Mark as reviewed" okButtonProps={{ disabled: !data?.may_review }} confirmLoading={review.isPending} onCancel={onClose}
      onOk={async () => {
        try { await review.mutateAsync({ period: month.period, body: { version: data!.version, note } }); message.success("Month reviewed"); onClose(); }
        catch (e) { message.error(errorMessage(e)); }
      }}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : !data ? <Spin /> : data.may_review
        ? <Alert type="success" showIcon message="Every check agrees and no point is open." />
        : <Alert type="warning" showIcon message="Not ready for review" description={<>{data.review_blockers.map((b) => <div key={b}>{b}</div>)}
          <Link to={`/gst/reconciliation?month=${month.period}&tab=points`}>Open Reconciliation</Link></>} />}
      <Input.TextArea style={{ marginTop: 12 }} rows={2} maxLength={500} placeholder="Note (optional)" aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} />
    </Modal>
  );
}

function ReasonForm({ title, month, onClose }: { title: string; month: MonthRow; onClose: () => void }) {
  const { message } = App.useApp();
  const reopen = useReopen();
  const [form] = Form.useForm();
  return (
    <Modal open title={title} okText="Undo review" confirmLoading={reopen.isPending} onCancel={onClose} onOk={async () => {
      const v = await form.validateFields().catch(() => null);
      if (!v) return;
      try { await reopen.mutateAsync({ period: month.period, body: { version: month.version, reason: v.reason } }); message.success("Review undone"); onClose(); }
      catch (e) { message.error(errorMessage(e)); }
    }}>
      <Form form={form} layout="vertical"><Form.Item name="reason" label="Reason" rules={REASON}><Input maxLength={500} /></Form.Item></Form>
    </Modal>
  );
}

const FIELDS = [["taxable", "Taxable value"], ["cgst", "CGST"], ["sgst", "SGST"], ["igst", "IGST"]] as const;
/** Amounts as the portal shows them, beside the ERP's own. */
function PortalFields({ negative }: { negative?: boolean }) {
  return (
    <Space wrap align="start">
      {FIELDS.map(([k, label]) => <Form.Item key={k} name={["portal", k]} label={label} rules={[{ required: true, message: "Enter the amount" }]}>
        <InputNumber style={{ width: 130 }} precision={2} stringMode min={negative ? undefined : "0"} /></Form.Item>)}
    </Space>
  );
}
const figuresOf = (v: Partial<Record<keyof Figures, string | number | null>> | undefined): Figures | null =>
  (v && FIELDS.every(([k]) => v[k] != null && v[k] !== "") ? Object.fromEntries(FIELDS.map(([k]) => [k, Number(v[k]).toFixed(2)])) as unknown as Figures : null);

function FilingForm({ month, form: name, corrections, onClose }: { month: MonthRow; form: FormName; corrections: Correction[]; onClose: () => void }) {
  const { message } = App.useApp();
  const record = useRecordFiling();
  const [form] = Form.useForm();
  const { data: paper } = useGstr1(name === "GSTR1A" ? null : month.period);
  const { data: detail } = useGstMonth(month.period);
  const ours = name === "GSTR1A" ? sum(corrections.map((c) => c.change)) : paper?.total;
  const portal = figuresOf(Form.useWatch("portal", form));
  const leftOut: number[] = Form.useWatch("left_out", form) ?? [];
  const open = (detail?.exceptions ?? []).filter((e) => !e.carried && (e.type === "blocking" || (e.type === "statutory" && e.state !== "accountant_position"))).length;
  const needsReason = name === "GSTR1" && (month.status !== "reviewed" || open > 0);
  const difference = ours && portal && !same(portal, ours) ? minus(portal, ours) : null;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await record.mutateAsync({ period: month.period, body: {
        form: name, arn: v.arn.trim(), filed_on: v.filed_on.format("YYYY-MM-DD"), portal: figuresOf(v.portal), version: month.version, reason: v.reason ?? "",
        left_out: (v.left_out ?? []).map((id: number) => ({ document_id: id, reason: v.left_out_reason })) } });
      message.success(`${FORM_NAME[name]} of ${monthName(month.period)} recorded`);
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open width={680} title={`Record ${FORM_NAME[name]} of ${monthName(month.period)}`} okText="Record" onOk={submit} onCancel={onClose} confirmLoading={record.isPending}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Enter it only after the accountant has filed on the portal. A recorded return cannot be changed or removed." />
      {ours && <p>{name === "GSTR1A" ? "The open corrections add up to" : "The ERP's figures"}: <b><FiguresText f={ours} /></b></p>}
      <Form form={form} layout="vertical">
        <Space wrap align="start">
          <Form.Item name="arn" label="ARN" rules={[{ required: true, message: "Enter the ARN" }, { validator: (_r, v) => { const e = v && arnProblem(v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}><Input maxLength={20} style={{ width: 220 }} /></Form.Item>
          <Form.Item name="filed_on" label="Filed on" rules={[{ required: true, message: "Choose the day" }]}>
            <DatePicker format="DD-MM-YYYY" disabledDate={(d) => d.isAfter(dayjs(), "day") || d.format("YYYY-MM") <= month.period} /></Form.Item>
        </Space>
        <Space size={16} style={{ display: "flex", marginBottom: 8 }}><Typography.Text strong>Totals on the portal{name === "GSTR1A" ? " (what GSTR-1A changed)" : ""}</Typography.Text>
        {ours && <Checkbox checked={Boolean(portal && same(portal, ours))} onChange={(e) => form.setFieldsValue({ portal: e.target.checked ? ours : { taxable: null, cgst: null, sgst: null, igst: null } })}>I checked: the portal shows the same</Checkbox>}</Space>
        <PortalFields negative />
        {difference && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={<>The portal differs from the ERP by <FiguresText f={difference} /></>}
          description="Record what was filed. Then enter a correction for the document that was filed wrongly." />}
        {name === "GSTR1" && <>
          <Form.Item name="left_out" label="Documents not in the return (if any)">
            <Select mode="multiple" allowClear showSearch optionFilterProp="label" placeholder="None: every document was filed"
              options={(paper?.rows ?? []).map((r) => ({ value: r.id, label: `${r.doc_no} · ${r.party_name} · ${money(r.taxable)}` }))} /></Form.Item>
          {leftOut.length > 0 && <Form.Item name="left_out_reason" label="Why they were left out" rules={REASON}><Input maxLength={500} /></Form.Item>}
        </>}
        {needsReason && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={month.status !== "reviewed" ? "This month is not reviewed" : `${open} point(s) are still open`}
          description="If it was filed all the same, enter the reason. Open points follow into the next month until the accountant's position is recorded." />}
        <Form.Item name="reason" label={needsReason ? "Reason" : "Remarks (optional)"} rules={needsReason ? REASON : []}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ corrections
const EXPORT = [
  { key: "kind", title: "Kind", kind: "text" as const, value: (c: Correction) => CORRECTION_KIND[c.kind] }, { key: "doc", title: "Document", kind: "text" as const, value: (c: Correction) => c.doc_no },
  { key: "party", title: "Party", kind: "text" as const, value: (c: Correction) => c.party_name }, { key: "month", title: "Month", kind: "text" as const, value: (c: Correction) => c.period },
  { key: "to", title: "Reported in", kind: "text" as const, value: (c: Correction) => c.target_period }, { key: "route", title: "How", kind: "text" as const, value: (c: Correction) => ROUTE[c.route] },
  { key: "filed", title: "Filed value", kind: "money" as const, value: (c: Correction) => c.filed.taxable }, { key: "right", title: "Right value", kind: "money" as const, value: (c: Correction) => c.correct.taxable },
  { key: "gst", title: "GST change", kind: "money" as const, value: (c: Correction) => taxOf(c.change) }, { key: "state", title: "State", kind: "text" as const, value: (c: Correction) => CORRECTION_STATUS[c.status].label },
  { key: "reason", title: "Reason", kind: "text" as const, value: (c: Correction) => c.reason },
];

function Corrections({ months, rows }: { months: MonthRow[]; rows: Correction[] }) {
  const { can } = useAuth();
  const { message, modal } = App.useApp();
  const withdraw = useWithdrawCorrection();
  const [adding, setAdding] = useState(false);
  const may = can("gst:correct");
  const filed = months.filter((m) => m.status === "gstr1_filed" || m.status === "gstr3b_filed");
  function ask(c: Correction) {
    let reason = "";
    modal.confirm({ title: `Withdraw the correction of ${c.doc_no}?`, okText: "Withdraw",
      content: <Input aria-label="Reason" placeholder="Reason (at least 5 characters)" maxLength={500} onChange={(e) => { reason = e.target.value; }} />,
      onOk: async () => {
        if (reason.trim().length < 5) { message.error("Enter a reason (at least 5 characters)."); throw new Error("reason"); }
        await withdraw.mutateAsync({ id: c.id, body: { reason } }).then(() => message.success("Correction withdrawn"), (e) => { message.error(errorMessage(e)); });
      } });
  }
  return (
    <Card size="small" title="Corrections" style={{ marginTop: 16 }} extra={<Space>
      {may && <Tooltip title={filed.length ? "" : "Only for a month whose GSTR-1 is recorded"}><Button size="small" type="primary" className="no-print" disabled={!filed.length} onClick={() => setAdding(true)}>Return filed wrongly</Button></Tooltip>}
      <ExcelButton<Correction> name="GST corrections" rows={rows} columns={EXPORT} /><PdfButton<Correction> name="Corrections" rows={rows} columns={EXPORT} /></Space>}>
      <Typography.Paragraph type="secondary" style={{ marginTop: -4 }}>
        For a return that was filed with other figures than the ERP's documents. The bill and its documents never change. To change a bill itself, use Edit Bill or Correct invoice.
      </Typography.Paragraph>
      <Table<Correction> size="small" rowKey="id" dataSource={rows} scroll={{ x: true }} pagination={rows.length > 20 ? { pageSize: 20 } : false} locale={{ emptyText: "No corrections." }} columns={[
        { title: "Document", render: (_v, c) => <><DocLink id={c.document_id} no={c.doc_no} /><div style={muted}>{CORRECTION_KIND[c.kind]} · {c.party_name}</div></> },
        { title: "Month", render: (_v, c) => shortMonth(c.period) },
        { title: "Filed", render: (_v, c) => (c.kind === "missed_sale" ? "Not filed" : <><FiguresText f={c.filed} />{c.filed_gstin && c.kind === "filed_wrong" && <div style={muted}>{c.filed_gstin}</div>}</>) },
        { title: "Right", render: (_v, c) => <FiguresText f={c.correct} /> },
        { title: "Reported", render: (_v, c) => <>{shortMonth(c.target_period)}<div style={muted}>{ROUTE[c.route]}</div></> },
        { title: "State", render: (_v, c) => <Tag color={CORRECTION_STATUS[c.status].color}>{CORRECTION_STATUS[c.status].label}</Tag> },
        { title: "Reason", render: (_v, c) => <>{c.reason}<div style={muted}>{c.accountant_reference && `${c.accountant_reference} · `}{day(c.created_at)}, {c.created_by_name}</div></> },
        ...(may ? [{ title: "", render: (_v: unknown, c: Correction) => (c.kind === "filed_wrong" && c.status === "open" ? <Button size="small" className="no-print" onClick={() => ask(c)}>Withdraw</Button> : null) }] : []),
      ]} />
      {adding && <CorrectionForm months={filed} all={months} onClose={() => setAdding(false)} />}
    </Card>
  );
}

function CorrectionForm({ months, all, onClose }: { months: MonthRow[]; all: MonthRow[]; onClose: () => void }) {
  const { message } = App.useApp();
  const add = useAddCorrection();
  const [form] = Form.useForm();
  const period: string | undefined = Form.useWatch("period", form);
  const id: number | undefined = Form.useWatch("document_id", form);
  const { data } = useMonthDocuments(period ?? null);
  const documents = (data?.items ?? []).filter((d) => d.doc_type !== "SI" && d.gst_effective);
  const doc = documents.find((d) => d.id === id);
  const month = months.find((m) => m.period === period);
  const later = all.filter((m) => period && m.period > period && !m.filings.some((f) => f.form === "GSTR1"));
  const gstr1a = month?.status === "gstr1_filed" && !month.filings.some((f) => f.form === "GSTR1A");
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await add.mutateAsync({ document_id: v.document_id, filed: figuresOf(v.portal), filed_gstin: doc?.party_gstin ? v.filed_gstin ?? "" : null,
        target_period: v.target_period ?? null, reason: v.reason, accountant_reference: v.accountant_reference ?? "" });
      message.success("Correction saved");
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open width={680} title="Return filed wrongly" okText="Save correction" onOk={submit} onCancel={onClose} confirmLoading={add.isPending}>
      <Form form={form} layout="vertical" initialValues={{ period: months[0]?.period }}>
        <Form.Item name="period" label="Month of the return" rules={[{ required: true }]}>
          <Select options={months.map((m) => ({ value: m.period, label: monthName(m.period) }))} onChange={() => form.setFieldsValue({ document_id: undefined, target_period: undefined })} /></Form.Item>
        <Form.Item name="document_id" label="Document" rules={[{ required: true, message: "Choose the document" }]}>
          <Select showSearch optionFilterProp="label" onChange={(v) => form.setFieldsValue({ filed_gstin: documents.find((d) => d.id === v)?.party_gstin })}
            options={documents.map((d) => ({ value: d.id, label: `${d.doc_no} · ${d.party_name} · ${money(d.taxable)}` }))} /></Form.Item>
        {doc && <p>Right, as issued: <b><FiguresText f={doc} /></b></p>}
        <Typography.Text strong>What the return says for it (0 if it was left out)</Typography.Text>
        <PortalFields />
        {doc?.party_gstin && <Form.Item name="filed_gstin" label="GSTIN in the return" rules={[{ validator: (_r, v) => { const e = v ? gstinProblem(v) : null; return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}><Input maxLength={15} style={{ width: 220 }} /></Form.Item>}
        {month && <Alert type="info" showIcon style={{ marginBottom: 12 }} message={gstr1a ? "GSTR-3B is not recorded yet: this goes in GSTR-1A of the same month. A wrong GSTIN goes in a later GSTR-1."
          : "This goes in a later GSTR-1 as an amendment. The accountant works out any interest."} />}
        {!gstr1a && <Form.Item name="target_period" label="Month to report it in"><Select allowClear placeholder="The next month that is not filed" options={later.map((m) => ({ value: m.period, label: monthName(m.period) }))} /></Form.Item>}
        <Form.Item name="reason" label="Reason" rules={REASON}><Input maxLength={500} /></Form.Item>
        <Form.Item name="accountant_reference" label="Accountant's reference (optional)"><Input maxLength={200} /></Form.Item>
      </Form>
    </Modal>
  );
}
