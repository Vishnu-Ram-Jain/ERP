import { useRef } from "react";
import { App, Form, Input, InputNumber, Modal, Radio, Select } from "antd";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { EXPENSE_MODES } from "@/features/expenses/expenseRules";
import { useSaveTransfer, type Transfer, type TransferLine } from "./api";

interface Fields { paid: boolean; amount?: string; mode: string; reference: string; reason: string }

/** A customer's lost repair item: what was paid to the customer (an expense of this branch), or why nothing was. */
export function SettleRepair({ t, line, more, onClose }: { t: Transfer; line: TransferLine; more: boolean; onClose: () => void }) {
  const { message, modal } = App.useApp();
  const save = useSaveTransfer();
  const key = useRef(newIdempotencyKey());
  const [form] = Form.useForm<Fields>();
  const paid = Form.useWatch("paid", form) ?? true;
  return (
    <Modal open title={more ? "One more payment to the customer" : "Settle a lost repair item"} okText="Save" confirmLoading={save.isPending} onCancel={onClose} onOk={form.submit}>
      <p>{line.item_name} ({line.purchase_ref}) belongs to the customer. {more ? "" : "Tell the customer first, then enter what was agreed."}</p>
      <Form form={form} layout="vertical" initialValues={{ paid: true, mode: "Cash", reference: "", reason: "" }} onFinish={async (v) => {
        try {
          await save.mutateAsync({ what: "step", id: t.id, step: "settle-repair", key: key.current, body: {
            version: t.version, line_id: line.id, reason: v.reason ?? "",
            compensation: v.paid || more ? { amount: v.amount!, mode: v.mode, reference: v.reference ?? "" } : null } });
          message.success("Saved");
          onClose();
        } catch (e) { key.current = newIdempotencyKey(); modal.error({ title: "Not saved", content: errorMessage(e) }); }
      }}>
        {!more && <Form.Item name="paid"><Radio.Group options={[{ value: true, label: "Compensation paid" }, { value: false, label: "No compensation" }]} /></Form.Item>}
        {(paid || more) ? <>
          <Form.Item name="amount" label="Amount paid ₹" rules={[{ required: true, message: "Enter the amount" }]}
            tooltip="Saved as an expense of this branch in the category Customer compensation. It appears once in the Day Book and in Profit & Loss.">
            <InputNumber<string> stringMode min="0.01" precision={2} style={{ width: 200 }} /></Form.Item>
          <Form.Item name="mode" label="Paid by"><Select style={{ width: 200 }} options={EXPENSE_MODES.map((m) => ({ value: m, label: m }))} /></Form.Item>
          <Form.Item name="reference" label="Reference"><Input maxLength={60} /></Form.Item>
          <Form.Item name="reason" label="Remark"><Input.TextArea rows={2} maxLength={500} /></Form.Item>
        </> : <Form.Item name="reason" label="Why nothing was paid" rules={[{ required: true, min: 5, whitespace: true, message: "Enter the reason (at least 5 characters)" }]}>
          <Input.TextArea rows={2} maxLength={500} /></Form.Item>}
      </Form>
    </Modal>
  );
}
