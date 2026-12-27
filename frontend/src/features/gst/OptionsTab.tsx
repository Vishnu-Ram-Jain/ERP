import { type ReactNode, useState } from "react";
import { Alert, App, Button, Card, Collapse, DatePicker, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { type GstOption, type OptionChange, useGstOptions, useOptionHistory, useRegisterState, useSetOption } from "./api";
import { BANDS, caseValue, ddmmyyyy, endedYears, isOff, nowAndNext, OPTIONS, optionText, period } from "./gstRules";
import { ExcludedModal, MissedInvoicesModal } from "./MissedInvoices";

type Option = (typeof OPTIONS)[number];
/** ``planned``: the day of a start saved for later that is called off; the setting itself is off already. */
type Change = { o: Option; to?: "on" | "off"; planned?: string };
const today = () => dayjs().format("YYYY-MM-DD");
const muted = { color: "#64748b", fontSize: 12 };

/** The register and its options (GST settings simplification, owner 2026-12-27). A change applies at once; the history keeps
 *  who made it and when. The law's amounts are in a closed section: nothing needs to be entered there. */
export function OptionsTab({ edit }: { edit: boolean }) {
  const { data, isLoading } = useGstOptions();
  const state = useRegisterState();
  const { user } = useAuth();
  const [open, setOpen] = useState<Change | null>(null);
  const [preview, setPreview] = useState(false);
  const [history, setHistory] = useState(false);
  if (isLoading || !data) return <Card loading />;
  const of = (key: string) => nowAndNext(data.filter((r) => r.option_key === key), today());
  const on = state.data?.register_on;

  function buttons(o: Option): ReactNode {
    if (!edit || (o.key === "register" && !user?.is_superuser)) return null;
    const { now, next } = of(o.key), off = isOff(now?.value);
    if (o.kind !== "switch") return <Button size="small" onClick={() => setOpen({ o })}>Change</Button>;
    return <Space size={4}>
      <Button size="small" danger={!off && o.key === "register"} type={off ? "primary" : "default"} onClick={() => setOpen({ o, to: off ? "on" : "off" })}>{off ? "Switch on" : "Switch off"}</Button>
      {next && off && <Button size="small" onClick={() => setOpen({ o, to: "off", planned: next.valid_from })}>Call off the start on {ddmmyyyy(next.valid_from)}</Button>}</Space>;
  }
  function value(o: Option): ReactNode {
    const { now, next } = of(o.key);
    return <Space size={4} wrap>
      {now ? <Tag color={isOff(now.value) ? "default" : "green"}>{optionText(o.key, now.value)}</Tag> : o.legal ? <Tag color="blue">{optionText(o.key, o.legal)}, by law</Tag> : <Tag>{o.kind === "switch" || o.kind === "case" ? "Off" : "Not set"}</Tag>}
      {next && <Tag color="gold">From {ddmmyyyy(next.valid_from)}: {optionText(o.key, next.value)}</Tag>}</Space>;
  }
  const lines = (list: Option[]) => <Table<Option> size="small" rowKey="key" pagination={false} showHeader={false} dataSource={list} scroll={{ x: "max-content" }} columns={[
    { title: "Setting", render: (_v, o) => <div style={{ maxWidth: 560, whiteSpace: "normal" }}>{o.label}{o.help && <div style={muted}>{o.help}</div>}</div> },
    { title: "Value", render: (_v, o) => value(o) }, { title: "", align: "right", render: (_v, o) => buttons(o) }]} />;

  return (<>
    {OPTIONS.filter((o) => !o.under && !o.legal).map((o) => {
      const under = OPTIONS.filter((x) => x.under === o.key);
      const waits = (o.key === "metal_two_supply" || o.key === "reverse_charge") && !on && !isOff(of(o.key).now?.value);
      return (
        <Card key={o.key} size="small" title={<Space wrap size={[8, 0]}>{o.label}{value(o)}</Space>} style={{ marginBottom: 12 }} styles={{ title: { whiteSpace: "normal", padding: "6px 0" } }} extra={buttons(o)}>
          <Typography.Text type="secondary">{o.help}</Typography.Text>
          {o.key === "register" && state.data?.active && <div style={{ marginTop: 8 }}>The register began on {ddmmyyyy(state.data.starts_on)}.{!on && " It is switched off now: bills print as usual, but the ERP keeps no GST copy of them. They are listed in GST → Overview."}</div>}
          {waits && <div style={{ marginTop: 8 }}><Typography.Text type="warning">It starts to work when the GST register is on.</Typography.Text></div>}
          {under.length > 0 && !isOff(of(o.key).now?.value) && <div style={{ marginTop: 8 }}>{lines(under)}</div>}
        </Card>
      );
    })}
    <Collapse size="small" style={{ marginBottom: 12 }} onChange={(keys) => setHistory(([] as string[]).concat(keys).includes("history"))} items={[
      { key: "law", label: "Late fee and interest: set by law", children: <>
        <Typography.Paragraph type="secondary">Nothing to enter here. The ERP uses the amounts of the law; change one only when the law changes.</Typography.Paragraph>{lines(OPTIONS.filter((o) => o.legal))}</> },
      { key: "history", label: "Who changed what, and when", children: history && <History rows={data} /> },
    ]} />
    {open && <OptionForm {...open} onClose={(saved) => { setOpen(null); if (saved && open.o.key === "register" && open.to === "on") setPreview(true); }} />}
    {preview && <MissedInvoicesModal ifAny onClose={() => setPreview(false)} />}
  </>);
}

const label = (key: string) => { const o = OPTIONS.find((x) => x.key === key); return o?.under ? `${OPTIONS.find((x) => x.key === o.under)?.label}: ${o.label.toLowerCase()}` : o?.label ?? key; };

function History({ rows }: { rows: GstOption[] }) {
  const { data, isLoading } = useOptionHistory(true);
  const [left, setLeft] = useState(false);
  return (<>
    <Button size="small" style={{ marginBottom: 8 }} onClick={() => setLeft(true)}>What was saved while the register was off</Button>
    {left && <ExcludedModal onClose={() => setLeft(false)} />}
    <Table<OptionChange> size="small" rowKey={(r) => `${r.option_key} ${r.at}`} loading={isLoading} dataSource={data ?? []} pagination={(data?.length ?? 0) > 20 ? { pageSize: 20 } : false} scroll={{ x: "max-content" }}
      locale={{ emptyText: "Nothing was changed yet" }} columns={[
        { title: "When", render: (_v, r) => dayjs(r.at).format("DD-MM-YYYY HH:mm:ss") }, { title: "Who", dataIndex: "by", render: (v: string) => v || "—" }, { title: "Setting", render: (_v, r) => label(r.option_key) },
        { title: "Before", render: (_v, r) => (r.before == null ? "—" : optionText(r.option_key, r.before)) }, { title: "After", render: (_v, r) => (r.value == null ? "Removed" : optionText(r.option_key, r.value)) },
        { title: "Reason", dataIndex: "reason" }]} />
    <Typography.Paragraph type="secondary" style={{ margin: "12px 0 4px" }}>The value at the end of each day:</Typography.Paragraph>
    <Table<GstOption> size="small" rowKey="id" dataSource={rows.filter((r) => OPTIONS.some((o) => o.key === r.option_key))} pagination={rows.length > 20 ? { pageSize: 20 } : false} scroll={{ x: "max-content" }} columns={[
      { title: "Setting", render: (_v, r) => label(r.option_key) }, { title: "Applies", render: (_v, r) => period(r.valid_from, r.valid_to) }, { title: "Value", render: (_v, r) => optionText(r.option_key, r.value) }]} />
  </>);
}

/** What the person must know before the register is switched. */
const REGISTER_NOTE: Record<"on" | "off", { type: "warning" | "info"; message: string; points: string[] }> = {
  off: { type: "warning", message: "Until you switch it on again:", points: [
    "Customers still get their normal printed bill with GST. Only the ERP's locked GST copy of it is missing.",
    "Every such bill is listed in GST → Overview. A month cannot be reviewed until each has its invoice, or a written explanation.",
    "Silver given to dealers is saved without GST and without a Metal Invoice, and is listed too.",
    "The GST of your purchases is recorded as before. Months already reviewed or filed do not change."] },
  on: { type: "info", message: "From now on every bill keeps its GST copy.", points: [
    "Invoices, notes and vouchers are kept for good: they are corrected with a new revision or a note, never deleted.",
    "Bills saved while it was off are shown next, so that you can make their invoices."] },
};

function OptionForm({ o, to, planned, onClose }: Change & { onClose: (saved: boolean) => void }) {
  const { message } = App.useApp();
  const save = useSetOption();
  const [form] = Form.useForm();
  const caseOn = (Form.useWatch("on", form) ?? "on") === "on";
  const note = o.key === "register" && to && !planned ? REGISTER_NOTE[to] : null;
  const verb = planned ? `Call off the start on ${ddmmyyyy(planned)}` : `Switch ${to}`;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const value = to ?? (o.kind === "band" ? `${v.year}@${v.value}` : o.kind === "case" ? (v.on === "off" ? "off" : caseValue(v.code ?? "", v.rate)) : String(v.value).trim());
    if (!value) { message.error("Enter the service code (4 to 8 digits) and the rate, as the accountant gave them."); return; }
    const start = (v.valid_from as Dayjs | undefined)?.format("YYYY-MM-DD");
    try {
      await save.mutateAsync({ option_key: o.key, value, reason: v.reason.trim(), ...(o.legal && start !== today() ? { valid_from: start } : {}) });
      message.success(`${o.label} saved`);
      onClose(true);
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={to ? `${o.label}: ${verb.toLowerCase()}` : o.label} okText={to ? verb : "Save"} okButtonProps={{ danger: note === REGISTER_NOTE.off }} onOk={submit} onCancel={() => onClose(false)} confirmLoading={save.isPending}>
      {note && <Alert type={note.type} showIcon style={{ marginBottom: 12 }} message={note.message} description={<ul style={{ margin: 0, paddingLeft: 18 }}>{note.points.map((p) => <li key={p}>{p}</li>)}</ul>} />}
      {!note && o.help && <Typography.Paragraph type="secondary">{o.help}</Typography.Paragraph>}
      <Form form={form} layout="vertical" initialValues={{ on: "on", valid_from: dayjs() }}>
        {o.kind === "band" && <Form.Item name="year" label="Financial year" rules={[{ required: true, message: "Choose the year" }]}><Select options={endedYears(today())} /></Form.Item>}
        {o.kind === "band" && <Form.Item name="value" label="Turnover of that year" rules={[{ required: true, message: "Choose the group" }]}><Select options={BANDS} /></Form.Item>}
        {(o.kind === "amount" || o.kind === "percent") && <Form.Item name="value" label="Value" rules={[{ required: true, message: "Enter the value" }]}>
          <Input placeholder={o.kind === "percent" ? "Yearly rate in %, e.g. 18" : o.key.startsWith("late_fee") ? "Amount in ₹" : o.key === "match_tolerance" ? "Amount in ₹, from 0 to 100" : "Amount in ₹ per person per day, or off"} /></Form.Item>}
        {o.kind === "case" && <Form.Item name="on" label="Value"><Select options={[{ value: "on", label: "On" }, { value: "off", label: "Off" }]} /></Form.Item>}
        {o.kind === "case" && caseOn && <>
          <Form.Item name="code" label="Service code (SAC)" rules={[{ required: true, pattern: /^[0-9]{4,8}$/, message: "4 to 8 digits" }]}><Input maxLength={8} /></Form.Item>
          <Form.Item name="rate" label="GST rate %" rules={[{ required: true, message: "Enter the rate" }]}><InputNumber min={0} max={100} style={{ width: "100%" }} /></Form.Item></>}
        {o.legal && <Form.Item name="valid_from" label="From" extra="Today, or the day on which the law changes." rules={[{ required: true }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} disabledDate={(d) => d.isBefore(dayjs(), "day")} /></Form.Item>}
        <Form.Item name="reason" label="Reason" rules={[{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}
