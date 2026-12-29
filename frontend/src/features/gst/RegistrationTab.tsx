import { useState } from "react";
import { Alert, App, Button, Card, Col, DatePicker, Descriptions, Form, Input, Modal, Row, Select, Space, Table, Tag, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { errorMessage } from "@/core/api";
import { gstinProblem, normaliseGstin } from "@/core/gstin";
import { useRegistrations, useSaveRegistration, type Registration } from "./api";
import { ddmmyyyy, period } from "./gstRules";

const STATUS_COLOR: Record<string, string> = { active: "green", suspended: "orange", cancelled: "red" };
const cap = (v: string) => v.charAt(0).toUpperCase() + v.slice(1);
const options = (...v: string[]) => v.map((value) => ({ value, label: cap(value) }));

/** What the form does: enter the first details, new details from a date, or correct a mistake in the current ones. */
type Action = "first" | "change" | "correct";
const TITLE: Record<Action, string> = {
  first: "Enter the shop's GST registration", change: "New details from a date", correct: "Correct a mistake",
};

export function RegistrationTab({ edit }: { edit: boolean }) {
  const { data, isLoading } = useRegistrations();
  const [action, setAction] = useState<Action | null>(null);
  const current = data?.find((r) => !r.valid_to);
  if (isLoading || !data) return <Card loading />;
  return (<>
    {!data.length && (
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="The shop's GST registration is not entered yet"
        description="Until it is entered, bills print the GSTIN of the Bill Print Configuration, as before. Once it is entered, every new bill copies the registered trade name, GSTIN and address, and a bill date without an active registration is refused."
        action={edit && <Button type="primary" onClick={() => setAction("first")}>Enter details</Button>} />
    )}
    {current && (
      <Card size="small" title="Current registration" style={{ marginBottom: 12 }}
        extra={edit && <Space><Button size="small" onClick={() => setAction("correct")}>Correct a mistake</Button><Button size="small" type="primary" onClick={() => setAction("change")}>New details from a date</Button></Space>}>
        <Descriptions size="small" column={{ xs: 1, md: 2 }}>
          <Descriptions.Item label="Trade name">{current.trade_name}</Descriptions.Item>
          <Descriptions.Item label="Legal name">{current.legal_name}</Descriptions.Item>
          <Descriptions.Item label="GSTIN">{current.gstin}</Descriptions.Item>
          <Descriptions.Item label="State">{current.state} ({current.state_code})</Descriptions.Item>
          <Descriptions.Item label="Registered address">{current.address}, {current.pincode}</Descriptions.Item>
          <Descriptions.Item label="Status"><Tag color={STATUS_COLOR[current.status]}>{cap(current.status)}</Tag></Descriptions.Item>
          <Descriptions.Item label="Type and returns">{cap(current.registration_type)}, {current.filing_frequency}</Descriptions.Item>
          <Descriptions.Item label="Registered on">{ddmmyyyy(current.registered_on)}</Descriptions.Item>
        </Descriptions>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          New bills copy the trade name, GSTIN and address. Bills already saved keep their own copy. The shop's brand on the bill is set in the Bill Print Configuration.
        </Typography.Text>
      </Card>
    )}
    {data.length > 0 && (
      <Card size="small" title="History" styles={{ body: { padding: 0 } }}>
        <Table<Registration> rowKey="id" size="small" pagination={false} dataSource={data} scroll={{ x: "max-content" }} columns={[
          { title: "Applies", render: (_v, r) => period(r.valid_from, r.valid_to) },
          { title: "Trade name", dataIndex: "trade_name" },
          { title: "GSTIN", dataIndex: "gstin" },
          { title: "Address", render: (_v, r) => `${r.address}, ${r.pincode}` },
          { title: "Status", dataIndex: "status", render: (v: string) => <Tag color={STATUS_COLOR[v]}>{cap(v)}</Tag> },
          { title: "Reason", dataIndex: "change_reason", render: (v: string) => v || "—" },
          { title: "Last changed", render: (_v, r) => `${dayjs(r.updated_at).format("DD-MM-YYYY HH:mm")}${r.changed_by ? ` by ${r.changed_by}` : ""}` },
        ]} />
      </Card>
    )}
    {action && <RegistrationForm action={action} current={current} onClose={() => setAction(null)} />}
  </>);
}

function RegistrationForm({ action, current, onClose }: { action: Action; current?: Registration; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSaveRegistration();
  const [form] = Form.useForm();
  const required = [{ required: true }];
  const initial = current
    ? { ...current, registered_on: dayjs(current.registered_on), valid_from: action === "change" ? null : dayjs(current.valid_from), reason: "" }
    : { registration_type: "regular", filing_frequency: "monthly", status: "active" };

  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const day = (d: Dayjs) => d.format("YYYY-MM-DD");
    const body = {
      legal_name: v.legal_name, trade_name: v.trade_name, gstin: v.gstin, address: v.address, pincode: v.pincode,
      registration_type: v.registration_type, filing_frequency: v.filing_frequency, status: v.status,
      registered_on: day(v.registered_on), valid_from: day(v.valid_from), reason: v.reason ?? "",
    };
    try {
      await save.mutateAsync({ id: action === "correct" ? current!.id : null, body });
      message.success("GST registration saved. New bills use it; saved bills keep their own copy.");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }

  return (
    <Modal open title={TITLE[action]} width={760} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Typography.Paragraph type="secondary">
        {action === "correct" ? "The current details are replaced; the change is kept in the audit log. Bills already saved do not change."
          : action === "change" ? "The present details end the day before the new ones start." : "Enter the details exactly as on the registration certificate."}
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={initial}>
        <Row gutter={12}>
          <Col span={12}><Form.Item name="trade_name" label="Trade name (printed on bills)" rules={required}><Input maxLength={150} /></Form.Item></Col>
          <Col span={12}><Form.Item name="legal_name" label="Legal name" rules={required}><Input maxLength={150} /></Form.Item></Col>
          <Col span={12}>
            <Form.Item name="gstin" label="GSTIN" normalize={(x: string) => normaliseGstin(x ?? "")}
              rules={[{ required: true }, { validator: (_r, x: string) => { const why = gstinProblem(x); return why ? Promise.reject(new Error(why)) : Promise.resolve(); } }]}>
              <Input maxLength={15} />
            </Form.Item>
          </Col>
          <Col span={12}><Form.Item name="pincode" label="Pincode" rules={[{ required: true, pattern: /^[1-9]\d{5}$/, message: "Enter a 6-digit pincode" }]}><Input maxLength={6} /></Form.Item></Col>
          <Col span={24}><Form.Item name="address" label="Address of the principal place of business (without the State and pincode)" rules={required}><Input.TextArea rows={2} maxLength={500} /></Form.Item></Col>
          <Col span={8}><Form.Item name="registration_type" label="Registration type"><Select options={options("regular", "composition")} /></Form.Item></Col>
          <Col span={8}><Form.Item name="filing_frequency" label="Returns"><Select options={options("monthly", "quarterly")} /></Form.Item></Col>
          <Col span={8}><Form.Item name="status" label="Status"><Select options={options("active", "suspended", "cancelled")} /></Form.Item></Col>
          <Col span={12}><Form.Item name="registered_on" label="Registered on (certificate)" rules={required}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
          <Col span={12}>
            <Form.Item name="valid_from" label="These details apply from" rules={required}
              extra={action === "first" ? "Normally the registration date, so that earlier bill dates are covered." : undefined}>
              <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
            </Form.Item>
          </Col>
          {action !== "first" && <Col span={24}><Form.Item name="reason" label="Reason for the change" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item></Col>}
        </Row>
      </Form>
    </Modal>
  );
}
