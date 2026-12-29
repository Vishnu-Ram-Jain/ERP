import { useState } from "react";
import { Alert, App, Button, Card, Form, Input, Modal, Select, Space, Table, Tag, Tooltip } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useAddAddress, useMarkSent, useStateOptions, type TaxDocument } from "./api";
import { ddmmyyyy, DOC_STATUS } from "./gstRules";

const RELATION: Record<string, string> = { adjusts: "Against", replaces: "Replaces", added_to: "Added to" };

/** The tax documents of a bill, dealer entry or purchase, with every earlier revision (GST Phase 1B). */
export function DocumentsCard({ documents, statementOf, extra }: { documents: TaxDocument[]; statementOf?: number; extra?: React.ReactNode }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const sent = useMarkSent();
  const [address, setAddress] = useState<TaxDocument | null>(null);
  if (!documents.length) return null;
  const print = (d: TaxDocument) => window.open(`/gst/documents/${d.id}/print`, "_blank");
  return (
    <Card size="small" title="Tax documents" style={{ marginBottom: 12 }} styles={{ body: { padding: 0 } }}
      extra={<Space>{statementOf && <Tooltip title="The bill as it is today, with every change and payment. It is not a tax invoice."><Button size="small" onClick={() => window.open(`/sales/${statementOf}/print?statement=1`, "_blank")}>Bill Statement</Button></Tooltip>}{extra}</Space>}>
      <Table<TaxDocument> rowKey="id" size="small" pagination={false} dataSource={documents} scroll={{ x: "max-content" }} columns={[
        { title: "Document", render: (_v, d) => <div><b>{d.doc_no}</b>{d.revision_no > 1 ? ` · revision ${d.revision_no}` : ""}<div style={{ fontSize: 12, color: "#64748b" }}>{d.title}{d.statutory ? "" : " (internal)"}{d.links.map((l) => ` · ${RELATION[l.relation] ?? ""} ${l.no}`).join("")}</div></div> },
        { title: "Date", render: (_v, d) => ddmmyyyy(d.document_date) },
        { title: "Value", align: "right", render: (_v, d) => fmtMoney(d.taxable) },
        { title: "GST", align: "right", render: (_v, d) => fmtMoney(Number(d.cgst) + Number(d.sgst) + Number(d.igst)) },
        { title: "Total", align: "right", render: (_v, d) => fmtMoney(d.total) },
        { title: "Status", render: (_v, d) => <Space size={4} wrap>
          <Tooltip title={d.cancel_reason || d.reason}><Tag color={DOC_STATUS[d.status].color}>{DOC_STATUS[d.status].label}</Tag></Tooltip>
          {!d.gst_effective && <Tag color="orange">No GST effect</Tag>}
          {d.address_missing && <Tag color="orange">Address missing</Tag>}
          {d.sent_at && <Tag color="blue">Sent {ddmmyyyy(d.sent_at.slice(0, 10))}</Tag>}</Space> },
        { title: "", render: (_v, d) => <Space size={4}>
          <Button size="small" icon={<PrinterOutlined />} onClick={() => print(d)}>Print</Button>
          {d.address_missing && can("customer:update") && <Button size="small" onClick={() => setAddress(d)}>Add address</Button>}
          {d.to_send && can(d.sale_id ? "sale:edit" : "dealer_transaction:update") && <Tooltip title="Tick when the business buyer has the changed document"><Button size="small" loading={sent.isPending}
            onClick={() => sent.mutateAsync(d.id).catch((e) => message.error(errorMessage(e)))}>Mark sent</Button></Tooltip>}</Space> },
      ]} />
      {address && <AddressForm document={address} onClose={() => setAddress(null)} />}
    </Card>
  );
}

function AddressForm({ document: d, onClose }: { document: TaxDocument; onClose: () => void }) {
  const { message } = App.useApp();
  const add = useAddAddress();
  const states = useStateOptions();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await add.mutateAsync({ id: d.id, body: v });
      message.success("Address saved on the customer and beside the document");
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open title={`Customer address for ${d.doc_no}`} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={add.isPending}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="The number, date, amounts and month stay as issued. A reprint shows the address as added on today's date." />
      <Form form={form} layout="vertical">
        <Form.Item name="address" label="Address" rules={[{ required: true, whitespace: true, min: 3 }]}><Input.TextArea rows={2} maxLength={500} /></Form.Item>
        <Form.Item name="state_code" label="State" rules={[{ required: true }]}><Select showSearch optionFilterProp="label" options={states} /></Form.Item>
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} placeholder="e.g. Customer gave the address by phone" /></Form.Item>
      </Form>
    </Modal>
  );
}
