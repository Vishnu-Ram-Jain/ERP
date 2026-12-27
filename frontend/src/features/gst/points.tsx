/** One line of GST → Reconciliation or of a GSTR-3B: a short title, its explanation behind ⓘ, the record it is about, and the
 *  shop's reason. */
import { type ReactNode, useState } from "react";
import { App, Button, Form, Input, Modal, Tag, Tooltip } from "antd";
import { InfoCircleOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { RecordLink } from "./gstKit";
import { POINT_HELP } from "./pointHelp";
import { POINT_STATE, shortMonth, textAfterRef } from "./returnRules";
import { type OpenPoint, useAddNotes } from "./returnsApi";

/** Opens with the mouse, the keyboard or a tap. A tap also sends hover and focus, so nothing here switches: each one only opens. */
export function InfoTip({ text }: { text: ReactNode }) {
  const [open, setOpen] = useState(false);
  const show = () => setOpen(true), hide = () => setOpen(false);
  return (
    <Tooltip title={text} open={open} trigger="click" onOpenChange={(v) => { if (!v) hide(); }} overlayStyle={{ maxWidth: "min(360px, 90vw)" }}>
      <Button type="text" size="small" aria-label="What does this mean?" icon={<InfoCircleOutlined />} style={{ color: "#64748b" }} className="no-print"
        onClick={show} onMouseEnter={show} onMouseLeave={hide} onFocus={show} onBlur={hide} />
    </Tooltip>
  );
}

export function PointText({ point: p }: { point: OpenPoint }) {
  const rest = textAfterRef(p.ref, p.text);
  return (
    <>
      <b>{p.title}</b>{POINT_HELP[p.code] && <InfoTip text={POINT_HELP[p.code]} />}
      <div style={{ fontSize: 12 }}>{rest === null ? p.text : <><RecordLink type={p.open_type} id={p.open_id}>{p.ref}</RecordLink>{rest && ` · ${rest}`}</>}</div>
      {p.carried && <Tag color="purple">from {shortMonth(p.period)}</Tag>}
    </>
  );
}

/** Whether a reason was written, and which. What only is to know, and what must be corrected, waits for none. */
export function PointState({ point: p }: { point: OpenPoint }) {
  return (
    <>
      {p.type === "to_explain" && <Tag color={POINT_STATE[p.state].color}>{POINT_STATE[p.state].label}</Tag>}
      {p.note && <div style={{ fontSize: 12, maxWidth: 320 }}>{p.note}</div>}
    </>
  );
}

export function NoteForm({ period, points, onClose }: { period: string; points: OpenPoint[]; onClose: (done: boolean) => void }) {
  const { message } = App.useApp();
  const add = useAddNotes();
  const [form] = Form.useForm();
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try {
      await add.mutateAsync({ period, body: { keys: points.map((p) => p.key), note: v.note } });
      message.success("Reason saved");
      onClose(true);
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Modal open title={points.length === 1 ? points[0].title : `One reason for ${points.length} lines`} okText="Save" onOk={submit} confirmLoading={add.isPending} onCancel={() => onClose(false)}>
      <Form form={form} layout="vertical">
        <Form.Item name="note" label="Reason" rules={[{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }]}
          extra="It is kept with your name and the time. The line stays visible, but no longer holds up the month."><Input.TextArea rows={3} maxLength={500} /></Form.Item>
      </Form>
    </Modal>
  );
}
