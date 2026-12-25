import { useState } from "react";
import { Alert, App, Button, Card, DatePicker, Form, Input, InputNumber, Modal, Select, Space, Switch, Table, Tag } from "antd";
import type { Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useTaxes, type Tax } from "@/features/products/api";
import { useDeleteTax, useNewTaxRate, useSaveTax } from "./api";
import { pct, period, PURPOSES, purposeLabel } from "./gstRules";

/** The Tax Master: the rates bills, repairs and purchases are calculated with, by date. */
export function TaxRatesTab({ edit }: { edit: boolean }) {
  const { message, modal } = App.useApp();
  const { data, isLoading } = useTaxes();
  const save = useSaveTax();
  const del = useDeleteTax();
  const [off, setOff] = useState(false);
  const [open, setOpen] = useState<"rate" | "row" | null>(null);
  const rows = (data ?? []).filter((t) => off || t.is_active);

  function toggle(t: Tax) {
    let note = t.note;
    modal.confirm({
      title: t.is_active ? `Switch off ${t.label}?` : `Switch on ${t.label}?`, okText: t.is_active ? "Switch off" : "Switch on",
      content: <div>{t.is_active ? "It can no longer be chosen. Records that use it keep it." : "It can be chosen again."}
        <Input style={{ marginTop: 8 }} placeholder="Note (why)" defaultValue={t.note} maxLength={200} onChange={(e) => { note = e.target.value; }} /></div>,
      onOk: async () => {
        try {
          await save.mutateAsync({ id: t.id, body: { label: t.label, tax_type: t.tax_type, rate: t.rate, purpose: t.purpose, is_active: !t.is_active, note } });
          message.success("Saved.");
        } catch (e) { message.error(errorMessage(e), 8); }
      },
    });
  }
  function remove(t: Tax) {
    modal.confirm({
      title: `Delete ${t.label}?`, okText: "Delete", okButtonProps: { danger: true }, content: "Only a tax nothing uses can be deleted; otherwise switch it off.",
      onOk: async () => { try { await del.mutateAsync(t.id); message.success("Deleted."); } catch (e) { message.error(errorMessage(e), 8); } },
    });
  }

  return (<>
    <Alert type="info" showIcon style={{ marginBottom: 12 }} message="When GST changes, use New rate from a date. Bills and purchases before that date, and everything already saved, keep the old rate." />
    <Card size="small" title="Tax rates" styles={{ body: { padding: 0 } }} extra={<Space>
      <span>Show switched off <Switch size="small" checked={off} onChange={setOff} /></span>
      {edit && <Button size="small" onClick={() => setOpen("row")}>Add tax</Button>}
      {edit && <Button size="small" type="primary" onClick={() => setOpen("rate")}>New rate from a date</Button>}
    </Space>}>
      <Table<Tax> rowKey="id" size="small" loading={isLoading} pagination={false} dataSource={rows} scroll={{ x: "max-content" }} columns={[
        { title: "Tax", dataIndex: "label" }, { title: "Used for", dataIndex: "purpose", render: purposeLabel },
        { title: "Part", dataIndex: "tax_type" }, { title: "Rate", dataIndex: "rate", render: (v: string) => pct(v) },
        { title: "Applies", render: (_v, t) => period(t.valid_from, t.valid_to) },
        { title: "Status", render: (_v, t) => <Tag color={t.is_active ? "green" : "default"}>{t.is_active ? "Active" : "Switched off"}</Tag> },
        { title: "Note", dataIndex: "note", render: (v: string) => v || "—" },
        ...(edit ? [{ title: "", render: (_v: unknown, t: Tax) => <Space><Button size="small" onClick={() => toggle(t)}>{t.is_active ? "Switch off" : "Switch on"}</Button><Button size="small" danger onClick={() => remove(t)}>Delete</Button></Space> }] : []),
      ]} />
    </Card>
    {open === "rate" && <NewRateForm onClose={() => setOpen(null)} />}
    {open === "row" && <TaxForm onClose={() => setOpen(null)} />}
  </>);
}

function NewRateForm({ onClose }: { onClose: () => void }) {
  const { message } = App.useApp();
  const send = useNewTaxRate();
  const [form] = Form.useForm();
  const purpose = Form.useWatch("purpose", form);
  const parts = PURPOSES.find((p) => p.value === purpose)?.parts;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await send.mutateAsync({ purpose: v.purpose, rate: String(v.rate), valid_from: (v.valid_from as Dayjs).format("YYYY-MM-DD"), reason: v.reason });
      message.success("New rate saved.");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title="New rate from a date" okText="Save" onOk={submit} onCancel={onClose} confirmLoading={send.isPending}>
      <Form form={form} layout="vertical">
        <Form.Item name="purpose" label="Used for" rules={[{ required: true }]} extra={parts ? `Creates the ${parts} lines.` : undefined}><Select options={PURPOSES} /></Form.Item>
        <Form.Item name="rate" label="Total GST %" rules={[{ required: true }]}><InputNumber style={{ width: "100%" }} min={0} max={100} precision={3} /></Form.Item>
        <Form.Item name="valid_from" label="From" rules={[{ required: true }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item>
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}

/** One more tax row (a purchase at another rate). The rate of an existing use changes with New rate from a date. */
function TaxForm({ onClose }: { onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSaveTax();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await save.mutateAsync({ id: null, body: { ...v, rate: String(v.rate), note: v.note ?? "" } });
      message.success("Tax added.");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title="Add tax" okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" initialValues={{ purpose: "Purchase" }}>
        <Form.Item name="label" label="Name" rules={[{ required: true }]}><Input maxLength={120} placeholder="e.g. CGST - 2.5 (Purchase)" /></Form.Item>
        <Form.Item name="purpose" label="Used for" rules={[{ required: true }]}><Select options={PURPOSES} /></Form.Item>
        <Form.Item name="tax_type" label="Part" rules={[{ required: true }]}><Select options={["CGST", "SGST", "IGST"].map((value) => ({ value, label: value }))} /></Form.Item>
        <Form.Item name="rate" label="Rate of this part %" rules={[{ required: true }]}><InputNumber style={{ width: "100%" }} min={0} max={100} precision={3} /></Form.Item>
        <Form.Item name="note" label="Note"><Input maxLength={200} /></Form.Item>
      </Form>
    </Modal>
  );
}
