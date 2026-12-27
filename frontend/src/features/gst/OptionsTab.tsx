import { useState } from "react";
import { Alert, App, Button, Card, DatePicker, Descriptions, Form, Input, InputNumber, Modal, Segmented, Select, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useGstOptions, useGstRates, useRegisterState, useSetOption, type GstOption } from "./api";
import { BANDS, caseValue, ddmmyyyy, endedYears, OPTIONS, optionText, period } from "./gstRules";

/** The options of the GST register, each with the date it starts (GST Phase 1B). Nothing is on until the Admin saves it;
 * the fees and the interest of a late return follow the law until then. */
export function OptionsTab({ edit }: { edit: boolean }) {
  const { data, isLoading } = useGstOptions();
  const state = useRegisterState();
  const [open, setOpen] = useState<string | null>(null);
  if (isLoading || !data) return <Card loading />;
  const started = state.data?.active;
  return (<>
    {!data.some((o) => o.option_key === "register" && o.value === "on") && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="The GST register has not been given a start date"
      description="Until it starts, bills work exactly as before and no tax document is made. It starts on the first day of a coming month, once your accountant has confirmed the open points and the Zinger records are imported. After it has started, the date cannot be changed." />}
    {started && <Alert type="success" showIcon style={{ marginBottom: 12 }} message={`The GST register runs since ${ddmmyyyy(state.data!.starts_on)}`} />}
    {OPTIONS.map((o) => {
      const rows = data.filter((r) => r.option_key === o.key);
      const today = dayjs().format("YYYY-MM-DD");
      const now = rows.find((r) => r.valid_from <= today && (!r.valid_to || r.valid_to >= today));
      const next = rows.find((r) => r.valid_from > today);
      return (
        <Card key={o.key} size="small" title={o.label} style={{ marginBottom: 12 }}
          extra={edit && !(o.key === "register" && started) && <Button size="small" onClick={() => setOpen(o.key)}>Change</Button>}>
          <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>{o.help}</Typography.Paragraph>
          <Descriptions size="small" column={{ xs: 1, md: 2 }}>
            <Descriptions.Item label="Today">{now ? <Tag color={now.value === "off" ? "default" : "green"}>{optionText(o.key, now.value)}</Tag> : o.legal ? <Tag color="blue">{optionText(o.key, o.legal)}, by law</Tag> : <Tag>Not set</Tag>}</Descriptions.Item>
            {next && <Descriptions.Item label="From">{ddmmyyyy(next.valid_from)}: {optionText(o.key, next.value)}</Descriptions.Item>}
          </Descriptions>
          {rows.length > 0 && <Table<GstOption> size="small" rowKey="id" pagination={false} dataSource={rows} columns={[
            { title: "Applies", render: (_v, r) => period(r.valid_from, r.valid_to) }, { title: "Value", render: (_v, r) => optionText(o.key, r.value) },
            { title: "Reason", dataIndex: "reason" }]} />}
        </Card>
      );
    })}
    {open && <OptionForm optionKey={open} onClose={() => setOpen(null)} />}
  </>);
}

function OptionForm({ optionKey, onClose }: { optionKey: string; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSetOption();
  const rates = useGstRates();
  const [form] = Form.useForm();
  const o = OPTIONS.find((x) => x.key === optionKey)!;
  const on = Form.useWatch("value", form);
  const monthly = optionKey === "register" || optionKey === "metal_two_supply";
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const value = o.kind === "band" ? `${v.year}@${v.value}` : o.kind !== "case" ? String(v.value) : v.value === "off" ? "off" : caseValue(v.code ?? "", v.rate);
    if (!value) { message.error("Enter the service code (4 to 8 digits) and the rate, as the accountant gave them."); return; }
    try {
      await save.mutateAsync({ option_key: optionKey, value, valid_from: (v.valid_from as Dayjs).format("YYYY-MM-DD"), reason: v.reason,
        ...(o.by ? { confirmed_by: v.confirmed_by, confirmed_on: (v.confirmed_on as Dayjs).format("YYYY-MM-DD") } : {}) });
      message.success(`${o.label} saved`);
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={o.label} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      {optionKey === "register" && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="From this date every bill makes tax documents that can never be changed or deleted, and the date can no longer be moved. Set it only after your accountant has confirmed the open points." />}
      <Form form={form} layout="vertical" initialValues={{ value: o.kind === "switch" || o.kind === "case" ? "on" : undefined }}>
        {o.kind === "band" && <Form.Item name="year" label="Financial year of the turnover" extra="It sets the highest late fee for the returns of the financial year after it." rules={[{ required: true, message: "Choose the year" }]}><Select options={endedYears(dayjs().format("YYYY-MM-DD"))} /></Form.Item>}
        <Form.Item name="value" label={o.kind === "band" ? "Turnover of that year" : "Value"} rules={[{ required: true }]}>
          {o.kind === "switch" || o.kind === "case" ? <Segmented options={[{ value: "on", label: "On" }, { value: "off", label: "Off" }]} />
            : o.kind === "code" ? <Select options={(rates.data ?? []).filter((r) => r.kind === "HSN" && !r.valid_to).map((r) => ({ value: r.code, label: `${r.code} · ${r.description} · ${Number(r.rate)}%` }))} />
              : o.kind === "band" ? <Select options={BANDS} /> : o.choices ? <Select options={o.choices} placeholder={`As the ${o.by} confirmed`} /> : <Input placeholder={o.kind === "percent" ? "Yearly rate in %, e.g. 18" : optionKey.startsWith("late_fee") ? "Amount in ₹" : optionKey === "match_tolerance" ? "Amount in ₹, from 0 to 100" : "Amount in ₹ per person per day, or off"} />}
        </Form.Item>
        {o.kind === "case" && on !== "off" && <>
          <Form.Item name="code" label="Service code (SAC)" rules={[{ required: true, pattern: /^[0-9]{4,8}$/, message: "4 to 8 digits" }]}><Input maxLength={8} /></Form.Item>
          <Form.Item name="rate" label="GST rate %" rules={[{ required: true, message: "Enter the rate" }]}><InputNumber min={0} max={100} style={{ width: "100%" }} /></Form.Item></>}
        {o.by && <>
          <Form.Item name="confirmed_by" label={`Confirmed by (name of the ${o.by})`} rules={[{ required: true, whitespace: true, min: 3, message: "Enter the name" }]}><Input maxLength={120} /></Form.Item>
          <Form.Item name="confirmed_on" label="Confirmed on" rules={[{ required: true, message: "Choose the day" }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" disabledDate={(d) => d.isAfter(dayjs(), "day")} /></Form.Item></>}
        <Form.Item name="valid_from" label={monthly ? "From (first day of a month)" : "From"} rules={[{ required: true }]}>
          <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" disabledDate={(d) => d.isBefore(dayjs(), "day") || (monthly && d.date() !== 1)} />
        </Form.Item>
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}
