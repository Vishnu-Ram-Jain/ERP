import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, Col, Form, Input, InputNumber, Modal, Row, Select, Space, Table, Tag, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useStateOptions } from "@/features/gst/api";
import { InfoTip } from "@/features/gst/points";
import { fmtDate } from "@/features/sales/SalesListPage";
import { useBranchChange, useBranchList, type BranchDetail } from "./api";

const STATUS = {
  prepared: { text: "Not open yet", color: "blue" },
  open: { text: "Open", color: "green" },
  paused: { text: "Paused", color: "orange" },
  closed: { text: "Closed", color: "default" },
} as const;

const PAPER = [
  { value: "shop", label: "As in Bill Print Configuration" },
  { value: "letterhead", label: "Pre-printed letterhead" },
  { value: "plain", label: "Plain paper" },
];

type Step = "open" | "paused" | "closed";
const STEPS: Record<BranchDetail["status"], Step[]> = { prepared: ["open"], open: ["paused", "closed"], paused: ["open", "closed"], closed: ["open"] };
const STEP: Record<Step, { button: string; ask: string }> = {
  open: { button: "Open", ask: "Its employees can work there from now on." },
  paused: { button: "Pause", ask: "No new bills, orders or purchases. Work that has begun can be finished." },
  closed: { button: "Close", ask: "Nothing can be saved there any more. Its bills stay visible, and customers can still pay or collect at another branch." },
};

/** Settings → Branches: the shop's branches, their address and phone, and who works there. */
export function BranchesPage() {
  const { data, isLoading } = useBranchList();
  const { user } = useAuth();
  const { modal, message } = App.useApp();
  const change = useBranchChange();
  const openBranches = (data?.items ?? []).filter((b) => b.status === "open").length;      // the last one stays open
  const [form, setForm] = useState<BranchDetail | "new" | null>(null);

  function ask(b: BranchDetail, title: string, content: string, run: () => Promise<unknown>) {
    modal.confirm({
      title: `${title} ${b.name}?`, content, okText: title,
      onOk: async () => {
        try {
          await run();
          message.success("Saved");
        } catch (e) { modal.error({ title: "Not possible yet", content: errorMessage(e) }); }
      },
    });
  }

  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      {data?.tags_warning && <Alert type="warning" showIcon message={`Only ${data.tags_left.toLocaleString("en-IN")} Tag Numbers are left. A new range has to be prepared before they run out.`} />}
      {(data?.items.length ?? 0) > 1 && data!.logins_without_branch.length > 0 && (
        <Alert type="warning" showIcon message="These logins have no branch yet" description={(<>
          {data!.logins_without_branch.map((u) => <div key={u.username}>{u.full_name || u.username} ({u.username}): {u.reason}</div>)}
        </>)} />
      )}
      <Card title={<Space>Branches<InfoTip text="With one branch, nobody is asked for a branch. A second branch can open when every login is linked to an employee with a branch." /></Space>}
        extra={<Button type="primary" onClick={() => setForm("new")}>Add branch</Button>} styles={{ body: { padding: 0 } }}>
        <Table<BranchDetail> rowKey="id" loading={isLoading} pagination={false} dataSource={data?.items ?? []} scroll={{ x: "max-content" }} columns={[
          { title: "Branch", render: (_v, b) => (<><b>{b.name}</b><br /><Typography.Text type="secondary">Number part {b.number_code}</Typography.Text></>) },
          { title: "Address and phone", render: (_v, b) => (
            b.address_line1 || b.phone
              ? <>{[b.address_line1, b.address_line2, b.city, b.pincode].filter(Boolean).join(", ")}<br />{b.phone}</>
              : <Typography.Text type="secondary">As in Bill Print Configuration</Typography.Text>) },
          { title: "Employees", render: (_v, b) => (b.employees.length
            ? <div style={{ maxWidth: 260 }}>{b.employees.map((e, i) => <span key={e.id}>{i > 0 && ", "}<Link to={`/employees/${e.id}/edit`}>{e.name}</Link></span>)}</div>
            : "None") },
          { title: "Opened on", render: (_v, b) => (b.opened_on ? fmtDate(b.opened_on) : "") },
          { title: "Status", render: (_v, b) => <Tag color={STATUS[b.status].color}>{STATUS[b.status].text}</Tag> },
          { title: "", align: "right", render: (_v, b) => (
            <Space wrap>
              <Button size="small" onClick={() => setForm(b)}>Edit</Button>
              {STEPS[b.status].filter((s) => s === "open" || ((s !== "closed" || user?.is_superuser) && (b.status !== "open" || openBranches > 1))).map((s) => (
                <Button key={s} size="small" onClick={() => ask(b, STEP[s].button, STEP[s].ask, () => change.mutateAsync({ id: b.id, action: "status", body: { status: s } }))}>{STEP[s].button}</Button>
              ))}
              {b.status === "prepared" && <Button size="small" danger onClick={() => ask(b, "Remove", "It was never open.", () => change.mutateAsync({ id: b.id, action: "remove" }))}>Remove</Button>}
            </Space>) },
        ]} />
      </Card>
      {form && <BranchForm branch={form === "new" ? null : form} state={data?.items.find((b) => b.state_code)?.state_code} onClose={() => setForm(null)} />}
    </Space>
  );
}

function BranchForm({ branch, state, onClose }: { branch: BranchDetail | null; state: string | undefined; onClose: () => void }) {
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const change = useBranchChange();
  const states = useStateOptions();
  async function submit() {
    const body = await form.validateFields().catch(() => null);
    if (!body) return;
    try {
      await change.mutateAsync({ id: branch?.id, action: "save", body });
      message.success("Branch saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open width={680} title={branch ? `Edit ${branch.name}` : "Add branch"} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={change.isPending}>
      <Form form={form} layout="vertical" initialValues={branch ? { ...branch, state_code: branch.state_code || state } : { transit_alert_days: 2, invoice_paper: "shop", state_code: state }}>
        <Row gutter={12}>
          <Col xs={24} md={12}><Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true }]}><Input maxLength={80} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="phone" label="Phone" rules={[{ required: !branch }]}><Input maxLength={20} /></Form.Item></Col>
          <Col span={24}><Form.Item name="address_line1" label="Address" rules={[{ required: !branch }]} tooltip="Printed on new bills of this branch. Saved bills keep the address they were printed with."><Input maxLength={200} /></Form.Item></Col>
          <Col span={24}><Form.Item name="address_line2" label="Address, second line"><Input maxLength={200} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="city" label="City"><Input maxLength={80} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="pincode" label="Pincode" rules={[{ pattern: /^\d{6}$/, message: "6 digits" }]}><Input maxLength={6} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="state_code" label="State" rules={[{ required: true }]} tooltip="The State of the GST registration. A branch in another State would need its own registration."><Select showSearch optionFilterProp="label" options={states} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="email" label="Email" rules={[{ type: "email" }]}><Input maxLength={120} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="invoice_paper" label="Invoices are printed on" tooltip="Choose plain paper when the pre-printed letterhead shows another branch's address."><Select options={PAPER} /></Form.Item></Col>
          <Col xs={24} md={12}><Form.Item name="transit_alert_days" label="Remind about goods on the way after (days)" rules={[{ required: true }]}><InputNumber min={1} max={60} precision={0} style={{ width: "100%" }} /></Form.Item></Col>
        </Row>
      </Form>
    </Modal>
  );
}
