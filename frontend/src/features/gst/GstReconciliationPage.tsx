/** GST → Reconciliation: the ten checks, the open points of a month, and the points the accountant has to confirm. */
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, App, Button, DatePicker, Form, Input, Modal, Radio, Space, Tabs, Tag, Tooltip, Typography } from "antd";
import dayjs from "dayjs";
import { Table } from "@/components/SortableTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { ExcelButton, PdfButton } from "@/features/reports/reportKit";
import { day, money, MonthPage, RecordLink, useMonth } from "./gstKit";
import { Gstr2bTab } from "./Gstr2bTab";
import { CreditLedgerTab, SupplierFilingTab, UnpaidTab } from "./UnpaidTab";
import { CHECK_STATE, monthName, NEEDED_FOR, POINT_STATE, POINT_TYPE, shortMonth } from "./returnRules";
import { type Check, type MonthDetail, type OpenPoint, type StatutoryPoint, useAddNotes, useAnswerPoint, useGstMonth, useStatutoryPoints } from "./returnsApi";

const muted = { fontSize: 12, color: "#64748b" };

export function GstReconciliationPage() {
  const month = useMonth();
  const [sp, setSp] = useSearchParams();
  const { data, error } = useGstMonth(month.period);
  const open = (data?.exceptions ?? []).filter((e) => e.type !== "information" && e.state !== "accountant_position").length;
  return (
    <MonthPage title="GST Reconciliation" month={month}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Tabs activeKey={sp.get("tab") ?? "checks"} destroyInactiveTabPane
        onChange={(k) => setSp((prev) => { const n = new URLSearchParams(prev); n.set("tab", k); return n; }, { replace: true })}
        items={[
          { key: "checks", label: "Checks", children: data && <Checks data={data} /> },
          { key: "points", label: `Exceptions${open ? ` (${open})` : ""}`, children: data && <Exceptions key={data.period} data={data} /> },
          { key: "gstr2b", label: "GSTR-2B", children: data && <Gstr2bTab key={data.period} period={data.period} /> },
          { key: "unpaid", label: "Unpaid after 180 days", children: data && <UnpaidTab key={data.period} period={data.period} /> },
          { key: "supplier-filing", label: "Suppliers' returns", children: <SupplierFilingTab /> },
          { key: "credit-ledger", label: "Credit Ledger", children: <CreditLedgerTab /> },
          { key: "accountant", label: "For the Accountant", children: <ForAccountant /> },
        ]} />
    </MonthPage>
  );
}

// ------------------------------------------------------------------ checks
function Checks({ data }: { data: MonthDetail }) {
  const bad = data.checks.filter((c) => c.state === "differs").length;
  return (
    <>
      <Alert showIcon type={bad ? "error" : "success"} style={{ marginBottom: 12 }}
        message={bad ? `${bad} check(s) of ${monthName(data.period)} do not agree` : `Every check of ${monthName(data.period)} agrees`} />
      <Space className="no-print" style={{ marginBottom: 8 }}>
        <ExcelButton<Check> name={`GST checks ${data.period}`} rows={data.checks} columns={CHECK_EXPORT} />
        <PdfButton<Check> name="Checks" rows={data.checks} columns={CHECK_EXPORT} />
      </Space>
      <Table<Check> size="small" rowKey="no" dataSource={data.checks} pagination={false} scroll={{ x: true }} columns={[
        { title: "#", dataIndex: "no", width: 40 },
        { title: "Check", render: (_v, c) => <><b>{c.title}</b><div style={muted}>{c.rule}</div></> },
        { title: "Figures", render: (_v, c) => (c.left == null ? "" : <div style={{ fontSize: 12 }}>{c.left_label}: <b>{money(c.left)}</b><br />{c.right_label}: <b>{money(c.right)}</b></div>) },
        { title: "Result", render: (_v, c) => <><Tag color={CHECK_STATE[c.state].color}>{CHECK_STATE[c.state].label}</Tag>
          {c.problems.map((x) => <div key={x} style={{ fontSize: 12, color: "#b91c1c" }}>{x}</div>)}</> },
      ]} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 12 }}>
        The Sales report shows bills as they are today; a filed return shows them as they were filed. The difference is every credit note,
        debit note and added invoice issued later for bills of that month.
      </Typography.Paragraph>
    </>
  );
}
const CHECK_EXPORT = [
  { key: "no", title: "Check", kind: "int" as const, value: (c: Check) => c.no }, { key: "title", title: "Title", kind: "text" as const, value: (c: Check) => c.title },
  { key: "rule", title: "Rule", kind: "text" as const, value: (c: Check) => c.rule }, { key: "state", title: "Result", kind: "text" as const, value: (c: Check) => CHECK_STATE[c.state].label },
  { key: "left", title: "Left", kind: "money" as const, value: (c: Check) => c.left }, { key: "right", title: "Right", kind: "money" as const, value: (c: Check) => c.right },
  { key: "problems", title: "Details", kind: "text" as const, value: (c: Check) => c.problems.join("; ") },
];

// ------------------------------------------------------------------ open points
const POINT_EXPORT = [
  { key: "type", title: "Type", kind: "text" as const, value: (e: OpenPoint) => POINT_TYPE[e.type].label }, { key: "title", title: "Point", kind: "text" as const, value: (e: OpenPoint) => e.title },
  { key: "text", title: "Details", kind: "text" as const, value: (e: OpenPoint) => e.text }, { key: "ref", title: "Reference", kind: "text" as const, value: (e: OpenPoint) => e.ref },
  { key: "amount", title: "Amount", kind: "money" as const, value: (e: OpenPoint) => e.amount }, { key: "month", title: "Month", kind: "text" as const, value: (e: OpenPoint) => e.period },
  { key: "state", title: "State", kind: "text" as const, value: (e: OpenPoint) => POINT_STATE[e.state].label }, { key: "note", title: "Note", kind: "text" as const, value: (e: OpenPoint) => e.note },
  { key: "by", title: "Given by", kind: "text" as const, value: (e: OpenPoint) => e.given_by }, { key: "on", title: "Given on", kind: "date" as const, value: (e: OpenPoint) => e.given_on },
  { key: "reference", title: "Written in", kind: "text" as const, value: (e: OpenPoint) => e.reference },
];

function Exceptions({ data }: { data: MonthDetail }) {
  const { can } = useAuth();
  const [picked, setPicked] = useState<string[]>([]);
  const [writing, setWriting] = useState(false);
  const count = (t: string, settled = false) => data.exceptions.filter((e) => e.type === t && (settled || e.state !== "accountant_position")).length;
  const chosen = data.exceptions.filter((e) => picked.includes(e.key));
  return (
    <>
      <SummaryStrip items={[{ label: "Must be put right", value: count("blocking", true) }, { label: "Waiting for the accountant", value: count("statutory") },
        { label: "To know", value: count("information", true) }]} />
      <Space className="no-print" style={{ margin: "12px 0" }}>
        {can("gst:close") && <Button type="primary" disabled={!chosen.length} onClick={() => setWriting(true)}>Write a note{chosen.length ? ` (${chosen.length})` : ""}</Button>}
        <ExcelButton<OpenPoint> name={`GST exceptions ${data.period}`} rows={data.exceptions} columns={POINT_EXPORT} />
        <PdfButton<OpenPoint> name="Exceptions" rows={data.exceptions} columns={POINT_EXPORT} />
      </Space>
      <Table<OpenPoint> size="small" rowKey="key" dataSource={data.exceptions} scroll={{ x: true }} pagination={data.exceptions.length > 50 ? { pageSize: 50 } : false}
        locale={{ emptyText: "Nothing is open in this month." }}
        rowSelection={can("gst:close") ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) } : undefined}
        columns={[
          { title: "Type", render: (_v, e) => <Tooltip title={POINT_TYPE[e.type].help}><Tag color={POINT_TYPE[e.type].color}>{POINT_TYPE[e.type].label}</Tag></Tooltip> },
          { title: "Point", render: (_v, e) => <><b>{e.title}</b><div style={{ fontSize: 12 }}>{e.text}</div>
            {e.carried && <Tag color="purple">from {shortMonth(e.period)}</Tag>}{e.point != null && <span style={muted}>Point {e.point} of the accountant's list</span>}</> },
          { title: "Reference", render: (_v, e) => <RecordLink type={e.open_type} id={e.open_id}>{e.ref || (e.open_id ? "Open" : "")}</RecordLink> },
          { title: "Amount", align: "right", render: (_v, e) => (e.amount == null ? "" : money(e.amount)) },
          { title: "State", render: (_v, e) => <><Tag color={POINT_STATE[e.state].color}>{POINT_STATE[e.state].label}</Tag>
            {e.note && <div style={{ fontSize: 12, maxWidth: 320 }}>{e.note}{e.given_by && <div style={muted}>{e.given_by}, {day(e.given_on)}, {e.reference}</div>}</div>}</> },
        ]} />
      {writing && <NoteForm period={data.period} points={chosen} onClose={(done) => { setWriting(false); if (done) setPicked([]); }} />}
    </>
  );
}

function PositionFields({ required }: { required: boolean }) {
  return (
    <>
      <Form.Item name="given_by" label="Given by" rules={[{ required, message: "Enter who gave it" }]}><Input maxLength={120} placeholder="Name of the accountant" /></Form.Item>
      <Form.Item name="given_on" label="Given on" rules={[{ required, message: "Choose the day" }]}>
        <DatePicker format="DD-MM-YYYY" style={{ width: "100%" }} disabledDate={(d) => d.isAfter(dayjs(), "day")} /></Form.Item>
      <Form.Item name="reference" label="Written in" rules={[{ required, message: "Enter where it is written" }]}><Input maxLength={200} placeholder="e.g. e-mail of 5 December, letter no. 4" /></Form.Item>
    </>
  );
}
const NOTE_RULES = [{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }];

export function NoteForm({ period, points, onClose }: { period: string; points: OpenPoint[]; onClose: (done: boolean) => void }) {
  const { message } = App.useApp();
  const add = useAddNotes();
  const [form] = Form.useForm();
  const blocking = points.some((p) => p.type === "blocking");
  const state = Form.useWatch("state", form) ?? "explained";
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await add.mutateAsync({ period, body: { keys: points.map((p) => p.key), state: v.state, note: v.note,
        ...(v.state === "accountant_position" ? { given_by: v.given_by, given_on: v.given_on.format("YYYY-MM-DD"), reference: v.reference } : {}) } });
      message.success("Note saved");
      onClose(true);
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open title={points.length === 1 ? points[0].title : `Note on ${points.length} points`} okText="Save note" onOk={submit} confirmLoading={add.isPending} onCancel={() => onClose(false)}>
      <Form form={form} layout="vertical" initialValues={{ state: "explained" }}>
        <Form.Item name="state"><Radio.Group options={[{ value: "explained", label: "My explanation" },
          { value: "accountant_position", label: "Accountant's written position", disabled: blocking }]} /></Form.Item>
        <Alert type="info" showIcon style={{ marginBottom: 12 }} message={blocking ? "A point that must be put right stays open until the records are corrected."
          : state === "explained" ? "An explanation is kept, but points for the accountant stay open until the written position is entered."
            : "Enter only what the accountant gave in writing. The amount stays visible in every export."} />
        <Form.Item name="note" label="Note" rules={NOTE_RULES}><Input.TextArea rows={3} maxLength={500} /></Form.Item>
        {state === "accountant_position" && <PositionFields required />}
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ the accountant's list
function ForAccountant() {
  const { data } = useStatutoryPoints();
  const { can } = useAuth();
  const [answering, setAnswering] = useState<StatutoryPoint | null>(null);
  const rows = data ?? [];
  const columns = [
    { key: "no", title: "No", kind: "int" as const, value: (p: StatutoryPoint) => p.no }, { key: "title", title: "Point", kind: "text" as const, value: (p: StatutoryPoint) => p.title },
    { key: "question", title: "Question", kind: "text" as const, value: (p: StatutoryPoint) => p.question }, { key: "done", title: "What the ERP does", kind: "text" as const, value: (p: StatutoryPoint) => p.done },
    { key: "need", title: "Needed", kind: "text" as const, value: (p: StatutoryPoint) => NEEDED_FOR[p.needed_for].label },
    { key: "answer", title: "Answer", kind: "text" as const, value: (p: StatutoryPoint) => (p.answered ? `${p.note} (${p.given_by}, ${day(p.given_on)}, ${p.reference})` : "NOT CONFIRMED") },
  ];
  return (
    <>
      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message={`${rows.filter((r) => !r.answered).length} of ${rows.length} points are not confirmed yet`}
        description="An answer here is kept with its history. It does not settle a month by itself: each case is still confirmed in its own month." />
      <Space className="no-print" style={{ marginBottom: 8 }}>
        <ExcelButton<StatutoryPoint> name="Points for the accountant" rows={rows} columns={columns} />
        <PdfButton<StatutoryPoint> name="Points for the accountant" rows={rows} columns={columns} />
      </Space>
      <Table<StatutoryPoint> size="small" rowKey="no" dataSource={rows} pagination={false} scroll={{ x: true }} columns={[
        { title: "#", dataIndex: "no", width: 40 },
        { title: "Question", render: (_v, p) => <><b>{p.title}</b><div>{p.question}</div><div style={muted}>In the ERP: {p.done}</div></> },
        { title: "Needed", render: (_v, p) => <Tag color={NEEDED_FOR[p.needed_for].color}>{NEEDED_FOR[p.needed_for].label}</Tag> },
        { title: "Answer", render: (_v, p) => (p.answered ? <><Tag color="green">Confirmed</Tag><div style={{ fontSize: 12, maxWidth: 300 }}>{p.note}<div style={muted}>{p.given_by}, {day(p.given_on)}, {p.reference}</div></div></>
          : <Tag color="red">Not confirmed</Tag>) },
        ...(can("gst:close") ? [{ title: "", className: "no-print", render: (_v: unknown, p: StatutoryPoint) => <Button size="small" onClick={() => setAnswering(p)}>{p.answered ? "New answer" : "Enter answer"}</Button> }] : []),
      ]} />
      {answering && <AnswerForm point={answering} onClose={() => setAnswering(null)} />}
    </>
  );
}

function AnswerForm({ point, onClose }: { point: StatutoryPoint; onClose: () => void }) {
  const { message } = App.useApp();
  const answer = useAnswerPoint();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await answer.mutateAsync({ no: point.no, body: { ...v, given_on: v.given_on.format("YYYY-MM-DD") } });
      message.success("Answer saved");
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open title={`Point ${point.no}: ${point.title}`} okText="Save answer" onOk={submit} onCancel={onClose} confirmLoading={answer.isPending}>
      <Typography.Paragraph>{point.question}</Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.Item name="note" label="The accountant's written answer" rules={NOTE_RULES}><Input.TextArea rows={3} maxLength={500} /></Form.Item>
        <PositionFields required />
      </Form>
    </Modal>
  );
}
