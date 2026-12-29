import { useState } from "react";
import { Alert, App, Button, Form, Input, Modal, QRCode, Space, Steps, Table, Tag, Typography, type FormInstance } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import axios from "axios";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { codesHtml, digits, inFours } from "@/core/loginRules";
import { APP_NAME } from "@/components/BrandLogo";
import { InfoTip } from "@/features/gst/points";
import { confirmSetup, sendPassword, startSetup, useLoginChange, type LoginRow, type Setup } from "./api";

export const fmtWhen = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY hh:mm A") : "—");

/** Puts the server's answer at the field it is about, or shows it as a message. */
// eslint-disable-next-line react-refresh/only-export-components
export function useShowError() {
  const { message } = App.useApp();
  return (e: unknown, form?: FormInstance) => {
    const fields = axios.isAxiosError(e) ? (e.response?.data as { details?: { field_errors?: Record<string, string> } } | undefined)?.details?.field_errors : undefined;
    if (form && fields) form.setFields(Object.entries(fields).map(([name, text]) => ({ name, errors: [text] })));
    else message.error(errorMessage(e, "Not saved"));
  };
}

const CODE_TIP = "The 6 digits your phone app shows now. If the phone is not at hand, use one of your recovery codes.";

/** The present password and, when the second step is on, a code. */
export function ProofFields({ code }: { code: boolean }) {
  return (
    <>
      <Form.Item name="password" label="Your present password" rules={[{ required: true, message: "Enter your password" }]}>
        <Input.Password autoComplete="current-password" />
      </Form.Item>
      {code && (
        <Form.Item name="code" label={<Space size={4}>Code <InfoTip text={CODE_TIP} /></Space>} rules={[{ required: true, message: "Enter the code" }]}>
          <Input autoComplete="one-time-code" maxLength={30} />
        </Form.Item>
      )}
    </>
  );
}

export function PasswordForm({ code, shortest, onDone }: { code: boolean; shortest: number; onDone: () => void }) {
  const [form] = Form.useForm();
  const { accept } = useAuth();
  const showError = useShowError();
  const send = useLoginChange(sendPassword);
  async function save(v: { password: string; code?: string; new_password: string }) {
    try {
      accept(await send.mutateAsync({ password: v.password, code: v.code ?? "", new_password: v.new_password }));
      onDone();
    } catch (e) { showError(e, form); }
  }
  return (
    <Form form={form} layout="vertical" onFinish={save} requiredMark={false}>
      <ProofFields code={code} />
      <Form.Item name="new_password" label="New password" extra={`At least ${shortest} characters. A short sentence is fine.`}
        rules={[{ required: true, message: "Enter a new password" }, { min: shortest, message: `At least ${shortest} characters` }]}>
        <Input.Password autoComplete="new-password" />
      </Form.Item>
      <Form.Item name="again" label="New password again" dependencies={["new_password"]}
        rules={[{ required: true, message: "Enter it again" },
          ({ getFieldValue }) => ({ validator: (_, v) => (!v || v === getFieldValue("new_password") ? Promise.resolve() : Promise.reject(new Error("The two are not the same"))) })]}>
        <Input.Password autoComplete="new-password" />
      </Form.Item>
      <Button type="primary" htmlType="submit" loading={send.isPending}>Change password</Button>
    </Form>
  );
}

/** The ten codes, shown once. */
export function RecoveryCodes({ codes, onDone }: { codes: string[]; onDone: () => void }) {
  const { user } = useAuth();
  const [kept, setKept] = useState(false);
  function print() {
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.write(codesHtml(APP_NAME, user?.username ?? "", codes, dayjs().format("DD-MM-YYYY")));
    w.document.close();
    setTimeout(() => w.print(), 250);
    setKept(true);
  }
  return (
    <>
      <Alert type="warning" showIcon message="Print or write down these codes now" description="They are shown only once. Each lets you log in once without the phone. Keep them locked away." />
      <ol style={{ columns: 2, margin: "16px 0", fontFamily: "Menlo, Consolas, monospace", lineHeight: 2 }}>{codes.map((c) => <li key={c}>{c}</li>)}</ol>
      <Space wrap>
        <Button icon={<PrinterOutlined />} type={kept ? "default" : "primary"} onClick={print}>Print</Button>
        <Button type={kept ? "primary" : "default"} onClick={onDone}>I have kept them</Button>
      </Space>
    </>
  );
}

/** Password, then the QR code, then the recovery codes. */
export function SecondStepSetup({ hasOne, onDone }: { hasOne: boolean; onDone: () => void }) {
  const [form] = Form.useForm();
  const [codeForm] = Form.useForm();
  const showError = useShowError();
  const start = useLoginChange(startSetup), confirm = useLoginChange(confirmSetup);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [codes, setCodes] = useState<string[] | null>(null);
  const step = codes ? 2 : setup ? 1 : 0;
  return (
    <>
      <Steps size="small" current={step} style={{ marginBottom: 20 }} items={[{ title: "Password" }, { title: "Phone" }, { title: "Recovery codes" }]} />
      {step === 0 && (
        <Form form={form} layout="vertical" requiredMark={false} onFinish={async (v) => {
          try { setSetup(await start.mutateAsync({ password: v.password, code: v.code ?? "" })); } catch (e) { showError(e, form); }
        }}>
          <ProofFields code={hasOne} />
          <Button type="primary" htmlType="submit" loading={start.isPending}>Next</Button>
        </Form>
      )}
      {step === 1 && setup && (
        <Form form={codeForm} layout="vertical" requiredMark={false} onFinish={async (v) => {
          try { setCodes((await confirm.mutateAsync({ setup: setup.setup, code: digits(v.code) })).codes); } catch (e) { showError(e, codeForm); }
        }}>
          <Typography.Paragraph>Open an authenticator app on your phone (Google Authenticator, Microsoft Authenticator or another) and scan this:</Typography.Paragraph>
          <QRCode value={setup.address} size={200} errorLevel="M" />
          <Typography.Paragraph style={{ marginTop: 12 }} type="secondary">
            Cannot scan? Type this key into the app: <Typography.Text copyable={{ text: setup.secret }} code>{inFours(setup.secret)}</Typography.Text>
          </Typography.Paragraph>
          <Form.Item name="code" label="The 6 digits the app shows now" rules={[{ required: true, message: "Enter the code" }]}>
            <Input inputMode="numeric" autoComplete="one-time-code" maxLength={7} style={{ maxWidth: 160 }} autoFocus />
          </Form.Item>
          <Button type="primary" htmlType="submit" loading={confirm.isPending}>Turn on</Button>
        </Form>
      )}
      {step === 2 && codes && <RecoveryCodes codes={codes} onDone={onDone} />}
    </>
  );
}

/** Asks for the password and, when needed, a code before one change. */
export function ProofModal({ title, text, code, okText, onSend, onClose }: {
  title: string; text: string; code: boolean; okText: string; onSend: (p: { password: string; code: string }) => Promise<unknown>; onClose: () => void;
}) {
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const showError = useShowError();
  return (
    <Modal open title={title} okText={okText} confirmLoading={busy} onCancel={onClose} onOk={() => form.submit()} destroyOnClose>
      <Typography.Paragraph>{text}</Typography.Paragraph>
      <Form form={form} layout="vertical" requiredMark={false} onFinish={async (v) => {
        setBusy(true);
        try { await onSend({ password: v.password, code: v.code ?? "" }); onClose(); } catch (e) { showError(e, form); } finally { setBusy(false); }
      }}>
        <ProofFields code={code} />
      </Form>
    </Modal>
  );
}

export function LoginsTable({ rows, loading, onEnd }: { rows: LoginRow[]; loading: boolean; onEnd: (id: number) => void }) {
  return (
    <Table size="small" rowKey="id" loading={loading} dataSource={rows} pagination={false} scroll={{ x: true }}
      columns={[
        { title: "Computer or phone", render: (_, r) => <Space>{r.device}{r.this_one && <Tag color="green">This one</Tag>}</Space> },
        { title: "Address", dataIndex: "address" },
        { title: "Logged in", render: (_, r) => fmtWhen(r.since) },
        { title: "Last used", render: (_, r) => fmtWhen(r.last_used) },
        { title: "", align: "right", render: (_, r) => !r.this_one && <Button size="small" onClick={() => onEnd(r.id)}>Log out</Button> },
      ]} />
  );
}
