import { useState, type ReactNode } from "react";
import { Alert, App, Form, Modal, type FormInstance } from "antd";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useCashSave, type CashSave } from "./api";

export const REASON_RULE = { required: true, min: 5, whitespace: true, message: "Enter a reason (at least 5 characters)" };
export const amountRule = (zero = false) => ({ required: true, validator: (_: unknown, v: number | null | undefined) => (v !== null && v !== undefined && (zero ? v >= 0 : v > 0)
  ? Promise.resolve() : Promise.reject(new Error("Enter the amount"))) });
export const rupees = (v: number | null | undefined) => (v ?? 0).toFixed(2);

/** A short form in a window that is saved once, however often Save is pressed. */
export function CashForm<V extends object>({ title, okText = "Save", danger, form, focus, initial, save, done = "Saved", onClose, onSaved, children }: {
  title: ReactNode; okText?: string; danger?: boolean; form?: FormInstance<V>;
  /** The field that has the cursor when the window opens. */
  focus?: string; initial?: Partial<V>; save: (v: V) => CashSave; done?: string;
  onClose: () => void; onSaved?: (r: { id?: number }) => void; children: ReactNode;
}) {
  const [own] = Form.useForm<V>();
  const f = form ?? own;
  const [key] = useState(newIdempotencyKey);
  const [problem, setProblem] = useState("");
  const send = useCashSave();
  const { message } = App.useApp();
  return (
    <Modal open title={title} okText={okText} okButtonProps={{ danger }} cancelText="Not now" confirmLoading={send.isPending} onCancel={onClose} onOk={f.submit}
      afterOpenChange={(o) => { if (o && focus) (f.getFieldInstance(focus as never) as { focus?: () => void } | undefined)?.focus?.(); }}>
      <Form<V> form={f} layout="vertical" initialValues={initial as object} onValuesChange={() => setProblem("")} onFinish={async (v) => {
        try {
          const saved = await send.mutateAsync({ ...save(v), key });
          message.success(done);
          onClose();
          onSaved?.(saved);
        } catch (e) { setProblem(errorMessage(e)); }
      }}>
        {children}
        {problem && <Alert type="error" showIcon message={problem} />}
      </Form>
    </Modal>
  );
}
