import { useState } from "react";
import { App, Button, Card, Form, Input, Modal, Skeleton, Space, Tag, Typography } from "antd";
import { useAuth } from "@/core/auth";
import { InfoTip } from "@/features/gst/points";
import { endMine, newCodes, turnOff, useLoginChange, useMyLogin } from "./api";
import { LoginsTable, PasswordForm, ProofModal, RecoveryCodes, SecondStepSetup, fmtWhen, useShowError } from "./parts";

type Open = "password" | "setup" | "off" | "codes" | null;

function NewCodes({ onDone }: { onDone: () => void }) {
  const [form] = Form.useForm();
  const [codes, setCodes] = useState<string[] | null>(null);
  const make = useLoginChange(newCodes);
  const showError = useShowError();
  if (codes) return <RecoveryCodes codes={codes} onDone={onDone} />;
  return (
    <Form form={form} layout="vertical" requiredMark={false} onFinish={async (v) => {
      try { setCodes((await make.mutateAsync({ code: v.code })).codes); } catch (e) { showError(e, form); }
    }}>
      <Form.Item name="code" label="The code your phone shows now" extra="The codes you have now stop working." rules={[{ required: true, message: "Enter the code" }]}>
        <Input autoComplete="one-time-code" maxLength={30} />
      </Form.Item>
      <Button type="primary" htmlType="submit" loading={make.isPending}>Make ten new codes</Button>
    </Form>
  );
}

/** Account menu → My login: password, second step, and where the person is logged in. */
export function MyLoginPage() {
  const { data, isLoading } = useMyLogin();
  const { user } = useAuth();
  const { message, modal } = App.useApp();
  const showError = useShowError();
  const end = useLoginChange(endMine), off = useLoginChange(turnOff);
  const [open, setOpen] = useState<Open>(null);
  if (isLoading || !data) return <Skeleton active />;
  const close = () => setOpen(null);
  const endOne = async (id: number | null) => {
    try { await end.mutateAsync(id); message.success("Logged out there"); } catch (e) { showError(e); }
  };
  return (
    <Space direction="vertical" size={16} style={{ width: "100%", maxWidth: 900 }}>
      <Typography.Title level={4} style={{ margin: 0 }}>My login: {user?.username}</Typography.Title>
      <Card size="small" title={<Space size={6}>Second step <InfoTip text="After the password you type a code from your phone. A stolen password alone then opens nothing." /></Space>}
        extra={<Tag color={data.second_step ? "green" : data.compulsory ? "red" : "default"}>{data.second_step ? "On" : "Off"}</Tag>}>
        {data.second_step ? (
          <Space direction="vertical">
            <span>On since {fmtWhen(data.since)}. Recovery codes left: <b>{data.recovery_left}</b> of 10.</span>
            <Space wrap>
              <Button onClick={() => setOpen("setup")}>Use another phone</Button>
              <Button onClick={() => setOpen("codes")}>New recovery codes</Button>
              {!data.compulsory && <Button danger onClick={() => setOpen("off")}>Turn off</Button>}
            </Space>
          </Space>
        ) : <Button type="primary" onClick={() => setOpen("setup")}>Turn on</Button>}
      </Card>
      <Card size="small" title="Password"><Button onClick={() => setOpen("password")}>Change password</Button></Card>
      <Card size="small" title="Where I am logged in" extra={data.logins.length > 1 && (
        <Button size="small" onClick={() => modal.confirm({ title: "Log out everywhere else?", content: "This computer stays logged in.", okText: "Log out", onOk: () => endOne(null) })}>Log out everywhere else</Button>)}>
        <LoginsTable rows={data.logins} loading={false} onEnd={endOne} />
      </Card>

      <Modal open={open === "password"} title="Change password" footer={null} onCancel={close} destroyOnClose>
        <PasswordForm code={data.second_step} shortest={data.shortest_password} onDone={() => { close(); message.success("Password changed. You are logged out everywhere else."); }} />
      </Modal>
      <Modal open={open === "setup"} title="Set up the phone for the second step" footer={null} onCancel={close} destroyOnClose maskClosable={false}>
        <SecondStepSetup hasOne={data.second_step} onDone={() => { close(); message.success("The second step is on"); }} />
      </Modal>
      <Modal open={open === "codes"} title="New recovery codes" footer={null} onCancel={close} destroyOnClose maskClosable={false}>
        <NewCodes onDone={close} />
      </Modal>
      {open === "off" && <ProofModal title="Turn off the second step" okText="Turn off" code onClose={close} onSend={(p) => off.mutateAsync(p)}
        text="Your password alone then opens the ERP again." />}
    </Space>
  );
}
