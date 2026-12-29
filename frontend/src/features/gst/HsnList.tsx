/** The one list of HSN codes (owner 2026-12-27), shown in Settings → GST → Codes and rates and in Products → HSN Codes, with
 *  the change of a wrong code: first what it changes, then one step that does all of it or nothing. */
import { useState } from "react";
import { Alert, App, Button, Card, Col, Collapse, DatePicker, Form, Input, InputNumber, Modal, Row, Select, Space, Switch, Table, Tag, Typography } from "antd";
import type { Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useHsnCodes, type HsnCode } from "@/features/products/api";
import { type CodeChange, useChangeCode, useChangeRate, useCodePreview, useSwitchCode } from "./api";
import { ddmmyyyy, pct } from "./gstRules";

const REASON = [{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }];
const muted = { color: "#64748b", fontSize: 12 };

export function HsnList({ onAdd }: { onAdd?: () => void }) {
  const edit = useAuth().can("gst:settings");
  const { data, isLoading } = useHsnCodes();
  const [off, setOff] = useState(false);
  const [open, setOpen] = useState<{ what: "change" | "switch"; row: HsnCode } | "rate" | null>(null);
  return (
    <Card size="small" title="HSN codes" style={{ marginBottom: 12 }} styles={{ body: { padding: 0 } }} extra={<Space wrap>
      <span style={muted}>Show switched off <Switch size="small" checked={off} onChange={setOff} /></span>
      {edit && <Button size="small" onClick={() => setOpen("rate")}>New GST rate</Button>}
      {edit && onAdd && <Button size="small" type="primary" onClick={onAdd}>Add code</Button>}</Space>}>
      <Table<HsnCode> rowKey="id" size="small" loading={isLoading} pagination={false} dataSource={(data ?? []).filter((r) => off || r.is_active)} scroll={{ x: "max-content" }} columns={[
        { title: "Code", dataIndex: "hsn_code", render: (v: string) => <b>{v}</b> }, { title: "Description", dataIndex: "hsn_name" },
        { title: "GST today", render: (_v, r) => pct(r.gst_rate) }, { title: "Unit", dataIndex: "unit_code", render: (v: string) => v || "—" },
        { title: "Categories", width: 380, render: (_v, r) => (r.categories.length ? <Typography.Text style={{ fontSize: 12 }}>{r.categories.slice(0, 6).join(", ")}{r.categories.length > 6 ? ` and ${r.categories.length - 6} more` : ""}</Typography.Text> : "—") },
        { title: "Status", render: (_v, r) => <><Tag color={r.is_active ? "green" : "default"}>{r.is_active ? "In use" : "Switched off"}</Tag>{!r.is_active && <span style={muted}>{r.note}</span>}</> },
        ...(edit ? [{ title: "", render: (_v: unknown, r: HsnCode) => <Space size={4}>
          {r.is_active && <Button size="small" onClick={() => setOpen({ what: "change", row: r })}>Change code</Button>}
          {(!r.is_active || !r.categories.length) && <Button size="small" onClick={() => setOpen({ what: "switch", row: r })}>{r.is_active ? "Switch off" : "Switch on"}</Button>}</Space> }] : []),
      ]} />
      {open === "rate" ? <NewRate onClose={() => setOpen(null)} /> : open?.what === "change" ? <ChangeCode row={open.row} onClose={() => setOpen(null)} />
        : open ? <SwitchCode row={open.row} onClose={() => setOpen(null)} /> : null}
    </Card>
  );
}

// ------------------------------------------------------------------ another code
/** ``category``: only this category moves to another code; without it, the code itself was wrong. */
export function ChangeCode({ row, category, onClose }: { row: HsnCode; category?: { id: number; name: string }; onClose: () => void }) {
  const { message } = App.useApp();
  const { data: codes } = useHsnCodes();
  const [form] = Form.useForm();
  const [seen, setSeen] = useState<CodeChange | null>(null);
  const preview = useCodePreview(), change = useChangeCode();
  const to = String(Form.useWatch("to_code", form) ?? "").trim();
  const known = (codes ?? []).find((c) => c.hsn_code === to);
  const target = () => ({ to_code: to, ...(category ? { category_id: category.id } : {}), description: known ? "" : (form.getFieldValue("description") ?? "") });

  async function look() {
    if (!await form.validateFields(["to_code", "description"]).catch(() => null)) return;
    try { setSeen(await preview.mutateAsync({ id: row.id, body: target() })); } catch (e) { setSeen(null); message.error(errorMessage(e), 10); }
  }
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v || !seen) return;
    try {
      await change.mutateAsync({ id: row.id, body: { ...target(), reason: v.reason.trim(), seen: seen.token } });
      message.success(`${row.hsn_code} is now ${to}`);
      onClose();
    } catch (e) { setSeen(null); message.error(errorMessage(e), 10); }
  }
  return (
    <Modal open width={720} title={category ? `Another HSN code for ${category.name}` : `Change the code ${row.hsn_code}`} onCancel={onClose}
      footer={[<Button key="c" onClick={onClose}>Cancel</Button>, seen
        ? <Button key="s" type="primary" danger loading={change.isPending} onClick={submit}>Change {row.hsn_code} to {seen.to_code}</Button>
        : <Button key="p" type="primary" loading={preview.isPending} onClick={look}>Show what changes</Button>]}>
      <Typography.Paragraph type="secondary">
        {category ? `Only ${category.name} gets another code. ${row.hsn_code} stays for everything else.`
          : `For a code that was wrong. Every record with ${row.hsn_code} gets the right code of its own category, and ${row.hsn_code} is switched off. Prices, tax and balances stay the same.`}
      </Typography.Paragraph>
      <Form form={form} layout="vertical" onValuesChange={(v) => { if (!("reason" in v)) setSeen(null); }}>
        <Row gutter={12}>
          <Col xs={24} sm={8}><Form.Item name="to_code" label="Right code" rules={[{ required: true, pattern: /^\s*(\d{4}|\d{6}|\d{8})\s*$/, message: "4 digits" }]}>
            <Input maxLength={8} autoFocus placeholder="e.g. 7113" /></Form.Item></Col>
          <Col xs={24} sm={16}>{/^\d{4,8}$/.test(to) && codes && (known ? <Form.Item label="Description"><Input disabled value={known.hsn_name} /></Form.Item>
            : <Form.Item name="description" label="Description (a new code)" extra="Left empty, it keeps the present one."><Input maxLength={150} placeholder={row.hsn_name} /></Form.Item>)}</Col>
        </Row>
        {seen && <Changes c={seen} />}
        {seen && <Form.Item name="reason" label="Reason" rules={REASON} style={{ marginTop: 12 }}><Input maxLength={500} /></Form.Item>}
      </Form>
    </Modal>
  );
}

function Changes({ c }: { c: CodeChange }) {
  const say = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
  const rows = [
    c.new_code && `${c.to_code} is added to the list with the same GST rate (${pct(c.gst_rate)}).`,
    `${say(c.categories.length, "category", "categories")}, ${say(c.in_stock, "piece")} in stock, and open orders`,
    c.gift_items.length > 0 && say(c.gift_items.length, "gift item"),
    c.purchases_total > 0 && `${say(c.purchases_total, "purchase")}: only the code; the saved tax stays, and the change is in the history of each`,
    c.drafts > 0 && say(c.drafts, "purchase draft"),
    c.others.length > 0 && `Old records of these categories get the code their category has now: ${c.others.join(", ")}`,
    c.bills_total > 0 && `${say(c.bills_total, "bill")} of this month${c.revisions ? `; ${say(c.revisions, "GST invoice")} issued again with the same number as a new revision` : ""}`,
  ].filter(Boolean) as string[];
  const lists = [["Categories", c.categories.map((n) => ({ ref: n, day: null, note: "" })), c.categories.length], ["Purchases that change", c.purchases, c.purchases_total],
    ["Bills that change", c.bills, c.bills_total]] as const;
  const list = (rows: CodeChange["left"], total: number) => <ul style={{ margin: 0, paddingLeft: 18, maxHeight: 160, overflow: "auto" }}>
    {rows.map((x, i) => <li key={i}>{x.ref}{x.day ? ` of ${ddmmyyyy(x.day)}` : ""}: {x.note}</li>)}{total > rows.length && <li>and {total - rows.length} more</li>}</ul>;
  return (<>
    <Alert type="info" showIcon message={`These get ${c.to_code} (${c.to_name})`} description={<ul style={{ margin: 0, paddingLeft: 18 }}>{rows.map((r) => <li key={r}>{r}</li>)}</ul>} />
    {c.unclear_total > 0 && <Alert type="error" showIcon style={{ marginTop: 8 }} message="Please check these: their category gives no right code"
      description={<>{list(c.unclear, c.unclear_total)}They are not changed, and {c.from_code} stays switched on. Give the category its code, then change {c.from_code} again.</>} />}
    {c.left_total > 0 && <Alert type="warning" showIcon style={{ marginTop: 8 }} message="These keep their code" description={list(c.left, c.left_total)} />}
    <Collapse size="small" ghost items={lists.filter(([, , n]) => n > 0).map(([title, list, n]) => ({ key: title, label: `${title} (${n})`,
      children: <div style={{ maxHeight: 180, overflow: "auto", fontSize: 12 }}>{list.map((x) => <div key={x.ref}>{x.ref}{x.day ? ` · ${ddmmyyyy(x.day)}` : ""}{x.note ? ` · ${x.note}` : ""}</div>)}{n > list.length && <div>and {n - list.length} more</div>}</div> }))} />
  </>);
}

function SwitchCode({ row, onClose }: { row: HsnCode; onClose: () => void }) {
  const { message } = App.useApp();
  const send = useSwitchCode();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try { await send.mutateAsync({ id: row.id, body: { is_active: !row.is_active, reason: v.reason.trim() } }); message.success("Saved."); onClose(); }
    catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={`Switch ${row.hsn_code} ${row.is_active ? "off" : "on"}`} okText={row.is_active ? "Switch off" : "Switch on"} onOk={submit} onCancel={onClose} confirmLoading={send.isPending}>
      <Typography.Paragraph type="secondary">{row.is_active ? "It can no longer be chosen. Old records that have it keep it." : "It can be chosen again."}</Typography.Paragraph>
      <Form form={form} layout="vertical"><Form.Item name="reason" label="Reason" rules={REASON}><Input maxLength={200} /></Form.Item></Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ a new GST rate
function NewRate({ onClose }: { onClose: () => void }) {
  const { message } = App.useApp();
  const send = useChangeRate();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await send.mutateAsync({ group: v.group, rate: String(v.rate), valid_from: (v.valid_from as Dayjs).format("YYYY-MM-DD"), reference: v.reference ?? "", reason: v.reason.trim() });
      message.success("New rate saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title="New GST rate" okText="Save" onOk={submit} onCancel={onClose} confirmLoading={send.isPending}>
      <Typography.Paragraph type="secondary">Enter it once when the law changes. Every code with the present rate, and the tax of new bills and purchases, change from that day. What is saved keeps the old rate.</Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ group: "goods" }}>
        <Form.Item name="group" label="For" rules={[{ required: true }]}><Select options={[{ value: "goods", label: "All silver goods" }, { value: "repair", label: "Repairs" }]} /></Form.Item>
        <Row gutter={12}>
          <Col span={12}><Form.Item name="rate" label="Total GST %" rules={[{ required: true, message: "Enter the rate" }]}><InputNumber style={{ width: "100%" }} min={0} max={100} precision={3} /></Form.Item></Col>
          <Col span={12}><Form.Item name="valid_from" label="From" rules={[{ required: true, message: "Choose the day" }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
        </Row>
        <Form.Item name="reference" label="Notification (optional)"><Input maxLength={200} /></Form.Item>
        <Form.Item name="reason" label="Reason" rules={REASON}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}
