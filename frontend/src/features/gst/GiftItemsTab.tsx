import { useState } from "react";
import { Alert, App, Button, Card, Form, Input, InputNumber, Modal, Switch, Table, Tag } from "antd";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { useGiftItems, type GiftItem } from "@/features/schemes/GiftForm";
import { pct } from "./gstRules";

/** The articles the shop buys to give away (GST Phase 1B). There is no stock count of them. */
export function GiftItemsTab({ edit }: { edit: boolean }) {
  const { can } = useAuth();
  const { data, isLoading } = useGiftItems(false);
  const [open, setOpen] = useState<GiftItem | "new" | null>(null);
  return (<>
    <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Articles bought to be given away (boxes, cups, calendars). Their cost is in Expenses from the day they are bought, so giving one away adds no cost again. Silver pieces from stock are given by their tag." />
    <Card size="small" title="Gift items" styles={{ body: { padding: 0 } }} extra={edit && <Button size="small" type="primary" onClick={() => setOpen("new")}>Add gift item</Button>}>
      <Table<GiftItem> rowKey="id" size="small" loading={isLoading} pagination={false} dataSource={data ?? []} locale={{ emptyText: "No gift items entered yet." }} columns={[
        { title: "Name", dataIndex: "name" }, { title: "HSN", dataIndex: "hsn_code" }, { title: "GST", render: (_v, g) => pct(g.gst_rate) },
        ...(can("sale:view_cost") ? [{ title: "Usual cost", align: "right" as const, render: (_v: unknown, g: GiftItem) => (g.usual_cost == null ? "Not entered" : `₹${fmtMoney(g.usual_cost)}`) }] : []),
        { title: "Status", render: (_v, g) => <Tag color={g.is_active ? "green" : "default"}>{g.is_active ? "In use" : "Not in use"}</Tag> },
        ...(edit ? [{ title: "", render: (_v: unknown, g: GiftItem) => <Button size="small" onClick={() => setOpen(g)}>Edit</Button> }] : []),
      ]} />
    </Card>
    {open && <ItemForm item={open === "new" ? null : open} onClose={() => setOpen(null)} />}
  </>);
}

function ItemForm({ item, onClose }: { item: GiftItem | null; onClose: () => void }) {
  const { message } = App.useApp();
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const save = useMutation({
    mutationFn: (body: unknown) => (item ? api.put(`/gst/gift-items/${item.id}`, body) : api.post("/gst/gift-items", body)),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["gst", "gift-items"] }),
  });
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await save.mutateAsync({ ...v, gst_rate: String(v.gst_rate), usual_cost: v.usual_cost == null ? null : String(v.usual_cost) });
      message.success("Gift item saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={item ? `Edit ${item.name}` : "Add gift item"} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" initialValues={item ? { ...item, gst_rate: Number(item.gst_rate), usual_cost: item.usual_cost == null ? null : Number(item.usual_cost) } : { is_active: true }}>
        <Form.Item name="name" label="Name" rules={[{ required: true, whitespace: true }]}><Input maxLength={120} /></Form.Item>
        <Form.Item name="hsn_code" label="HSN code" rules={[{ required: true }, { pattern: /^\d{4}(\d{2}){0,2}$/, message: "4, 6 or 8 digits" }]} extra="As on the invoice the shop bought it with."><Input maxLength={8} /></Form.Item>
        <Form.Item name="gst_rate" label="GST %" rules={[{ required: true }]}><InputNumber min={0} max={100} precision={3} style={{ width: "100%" }} /></Form.Item>
        <Form.Item name="usual_cost" label="Usual cost of one, without GST (₹)" extra="Leave it empty if it is not known."><InputNumber min={0} precision={2} style={{ width: "100%" }} /></Form.Item>
        <Form.Item name="is_active" label="In use" valuePropName="checked"><Switch /></Form.Item>
      </Form>
    </Modal>
  );
}
