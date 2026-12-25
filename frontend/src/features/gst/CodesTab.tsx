import { useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Form, Input, InputNumber, Modal, Row, Select, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { useComparison, useGstRates, useSaveRate, type ComparisonRow, type GstRate } from "./api";
import { ddmmyyyy, pct, period, RESULT } from "./gstRules";

const UNITS = ["GMS", "PCS", "NOS", "KGS"].map((value) => ({ value, label: value }));
const TREATMENTS = [{ value: "taxable", label: "Taxable" }, { value: "nil", label: "Nil rated" }, { value: "exempt", label: "Exempt" }, { value: "non_gst", label: "Outside GST" }];

export function CodesTab({ edit }: { edit: boolean }) {
  const { data, isLoading } = useGstRates();
  const [day, setDay] = useState<Dayjs>(dayjs());
  const cmp = useComparison(day.format("YYYY-MM-DD"));
  const [open, setOpen] = useState<GstRate | "new" | null>(null);
  const differs = (cmp.data ?? []).filter((r) => r.result !== "same").length;
  return (<>
    <Alert type="info" showIcon style={{ marginBottom: 12 }} message="This list is the reference from the GST notifications. Bills are calculated with the Tax rates tab; the comparison below shows where the two differ and changes nothing." />
    <Card size="small" title="Codes and rates by date" style={{ marginBottom: 12 }} styles={{ body: { padding: 0 } }}
      extra={edit && <Button size="small" type="primary" onClick={() => setOpen("new")}>Add code or new rate</Button>}>
      <Table<GstRate> rowKey="id" size="small" loading={isLoading} pagination={false} dataSource={data ?? []} scroll={{ x: "max-content" }} columns={[
        { title: "Code", render: (_v, r) => <b>{r.code}{r.variant ? ` (${r.variant})` : ""}</b> },
        { title: "Kind", render: (_v, r) => (r.kind === "SAC" ? "Service" : "Goods") },
        { title: "Description", dataIndex: "description" },
        { title: "Rate", render: (_v, r) => (r.treatment === "taxable" ? pct(r.rate) : TREATMENTS.find((t) => t.value === r.treatment)?.label) },
        { title: "Unit", dataIndex: "unit_code", render: (v: string) => v || "—" },
        { title: "Applies", render: (_v, r) => period(r.valid_from, r.valid_to) },
        { title: "Notified from", dataIndex: "statutory_from", render: (v: string | null) => ddmmyyyy(v) || <Tag color="orange">Not confirmed</Tag> },
        { title: "Notification", dataIndex: "reference", render: (v: string) => v || "—" },
        ...(edit ? [{ title: "", render: (_v: unknown, r: GstRate) => <Button size="small" onClick={() => setOpen(r)}>Edit</Button> }] : []),
      ]} />
    </Card>
    <Card size="small" title="Comparison with the tax rates" styles={{ body: { padding: 0 } }}
      extra={<DatePicker size="small" allowClear={false} format="DD-MM-YYYY" value={day} onChange={(v) => v && setDay(v)} />}>
      {cmp.data && <Typography.Paragraph style={{ margin: "8px 12px" }}>{differs ? <Typography.Text type="danger">{differs} of {cmp.data.length} uses differ or are missing.</Typography.Text> : "Every use matches."}</Typography.Paragraph>}
      <Table<ComparisonRow> rowKey={(r) => `${r.code} ${r.use} ${r.tax_master_rate}`} size="small" loading={cmp.isLoading} pagination={false} dataSource={cmp.data ?? []} scroll={{ x: "max-content" }} columns={[
        { title: "Code", dataIndex: "code" }, { title: "Used for", dataIndex: "use" },
        { title: "Reference", render: (_v, r) => pct(r.reference_rate) }, { title: "Tax rates tab", render: (_v, r) => pct(r.tax_master_rate) },
        { title: "Result", render: (_v, r) => <Tag color={RESULT[r.result].color}>{RESULT[r.result].label}</Tag> },
      ]} />
    </Card>
    {open && <RateForm row={open === "new" ? null : open} onClose={() => setOpen(null)} />}
  </>);
}

function RateForm({ row, onClose }: { row: GstRate | null; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSaveRate();
  const [form] = Form.useForm();
  const treatment = Form.useWatch("treatment", form);
  const date = (d?: Dayjs | null) => d?.format("YYYY-MM-DD") ?? null;

  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const shared = { description: v.description, unit_code: v.unit_code ?? "", statutory_from: date(v.statutory_from), reference: v.reference ?? "", reason: v.reason };
    try {
      await save.mutateAsync({
        id: row?.id ?? null,
        body: row ? { ...shared, valid_to: date(v.valid_to) } : {
          ...shared, code: v.code, variant: v.variant ?? "", kind: String(v.code).startsWith("99") ? "SAC" : "HSN",
          treatment: v.treatment, rate: v.treatment === "taxable" ? String(v.rate) : "0", valid_from: date(v.valid_from),
        },
      });
      message.success("Saved.");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }

  return (
    <Modal open title={row ? `Edit ${row.code}` : "Add a code, or a new rate of a code"} okText="Save" width={680} onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Typography.Paragraph type="secondary">
        {row ? "The code, rate and start date never change; a new rate is added as a new line." : "For a code already in the list, the present rate ends the day before the new one starts."}
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={row ? {
        ...row, statutory_from: row.statutory_from ? dayjs(row.statutory_from) : null, valid_to: row.valid_to ? dayjs(row.valid_to) : null,
      } : { treatment: "taxable" }}>
        <Row gutter={12}>
          {!row && <>
            <Col span={8}><Form.Item name="code" label="Code" rules={[{ required: true, pattern: /^(\d{4}|\d{6}|\d{8})$/, message: "4, 6 or 8 digits" }]}><Input maxLength={8} /></Form.Item></Col>
            <Col span={8}><Form.Item name="treatment" label="Treatment"><Select options={TREATMENTS} /></Form.Item></Col>
            <Col span={8}><Form.Item name="rate" label="Total GST %" rules={[{ required: treatment === "taxable" }]}><InputNumber style={{ width: "100%" }} min={0} max={100} precision={3} disabled={treatment !== "taxable"} /></Form.Item></Col>
            <Col span={8}><Form.Item name="valid_from" label="Applies from" rules={[{ required: true }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
            <Col span={16}><Form.Item name="variant" label="Kind of goods (only when one code has two rates)"><Input maxLength={30} /></Form.Item></Col>
          </>}
          <Col span={16}><Form.Item name="description" label="Description" rules={[{ required: true }]}><Input maxLength={200} /></Form.Item></Col>
          <Col span={8}><Form.Item name="unit_code" label="Unit"><Select allowClear options={UNITS} /></Form.Item></Col>
          <Col span={8}><Form.Item name="statutory_from" label="Notified from" extra="Leave empty until confirmed"><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
          <Col span={16}><Form.Item name="reference" label="Notification"><Input maxLength={200} /></Form.Item></Col>
          {row && <Col span={8}><Form.Item name="valid_to" label="Ends on"><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>}
          <Col span={row ? 16 : 24}><Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item></Col>
        </Row>
      </Form>
    </Modal>
  );
}
