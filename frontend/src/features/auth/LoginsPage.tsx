import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, Modal, Space, Table, Tag, Typography } from "antd";
import { useAuth } from "@/core/auth";
import { InfoTip } from "@/features/gst/points";
import { endTheirs, endWait, resetSecondStep, useLoginChange, useLoginOverview, useMyLogin, usePersonLogins, type PersonLogin } from "./api";
import { LoginsTable, ProofModal, fmtWhen, useShowError } from "./parts";

function PersonLogins({ person, onClose }: { person: PersonLogin; onClose: () => void }) {
  const { data, isLoading } = usePersonLogins(person.user_id);
  const end = useLoginChange(endTheirs);
  const showError = useShowError();
  const run = async (login: number | null) => { try { await end.mutateAsync({ user: person.user_id, login }); } catch (e) { showError(e); } };
  return (
    <Modal open width={860} title={`Where ${person.username} is logged in`} onCancel={onClose}
      footer={<Button danger disabled={!data?.length} loading={end.isPending} onClick={() => void run(null)}>Log out everywhere</Button>}>
      <LoginsTable rows={data ?? []} loading={isLoading} onEnd={(id) => void run(id)} />
    </Modal>
  );
}

/** Settings → Logins: who is logged in, wrong tries, and help for a lost phone. */
export function LoginsPage() {
  const { data, isLoading } = useLoginOverview();
  const { data: mine } = useMyLogin();
  const { user } = useAuth();
  const { message } = App.useApp();
  const showError = useShowError();
  const wait = useLoginChange(endWait), reset = useLoginChange(resetSecondStep);
  const [seen, setSeen] = useState<PersonLogin | null>(null);
  const [lost, setLost] = useState<PersonLogin | null>(null);
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Typography.Title level={4} style={{ margin: 0 }}>Logins</Typography.Title>
      {data?.alerts.map((a) => <Alert key={a} type="warning" showIcon message={a} />)}
      <Card size="small">
        <Table size="small" rowKey="user_id" loading={isLoading} dataSource={data?.people} pagination={false} scroll={{ x: true }}
          columns={[
            { title: "User name", render: (_, r) => <Space direction="vertical" size={0}><b>{r.username}</b><Typography.Text type="secondary">{r.full_name}</Typography.Text></Space> },
            { title: "Second step", render: (_, r) => <Tag color={r.second_step ? "green" : r.compulsory ? "red" : "default"}>{r.second_step ? "On" : r.compulsory ? "Missing" : "Off"}</Tag> },
            { title: "Logged in", render: (_, r) => (r.open_logins ? <Button type="link" size="small" style={{ padding: 0 }} onClick={() => setSeen(r)}>{r.open_logins === 1 ? "1 place" : `${r.open_logins} places`}</Button> : "—") },
            { title: "Last used", render: (_, r) => fmtWhen(r.last_used) },
            { title: <Space size={4}>Wrong tries, 24 hours <InfoTip text="The first five cost nothing. After that each further wrong try makes the person wait, 15 minutes at most. A computer where they have logged in before has its own count." /></Space>,
              render: (_, r) => <Space>{r.wrong_today || "—"}{r.waiting && <Tag color="orange">Waiting</Tag>}</Space> },
            { title: "", align: "right", render: (_, r) => (
              <Space>
                {r.waiting && <Button size="small" onClick={async () => { try { await wait.mutateAsync(r.user_id); message.success("They can try again now"); } catch (e) { showError(e); } }}>End the wait</Button>}
                {r.second_step && user?.is_superuser && r.user_id !== user.id && <Button size="small" onClick={() => setLost(r)}>Lost phone</Button>}
              </Space>) },
          ]} />
      </Card>
      {!!data?.unknown.length && (
        <Card size="small" title={<Space size={4}>Names that do not exist <InfoTip text="Only the address is kept, not what was typed: people sometimes type their password there." /></Space>}>
          <Table size="small" rowKey="address" dataSource={data.unknown} pagination={false}
            columns={[{ title: "Address", dataIndex: "address" }, { title: "Wrong tries, 24 hours", dataIndex: "tries", align: "right" }, { title: "Last", render: (_, r) => fmtWhen(r.last) }]} />
        </Card>
      )}
      <Typography.Text type="secondary">New logins, passwords and permissions: <Link to="/employees">Employee Details</Link></Typography.Text>
      {seen && <PersonLogins person={seen} onClose={() => setSeen(null)} />}
      {lost && <ProofModal title={`Lost phone: ${lost.username}`} okText="Reset the second step" code={Boolean(mine?.second_step)} onClose={() => setLost(null)}
        text={`Make sure that it is really ${lost.full_name || lost.username} who asks. Their second step is taken away and they are logged out everywhere. Prove who you are:`}
        onSend={async (p) => { await reset.mutateAsync({ ...p, user: lost.user_id }); message.success("Reset. They log in with the password alone and set up the new phone."); }} />}
    </Space>
  );
}

/** On the dashboard, for those who manage logins: only when somebody keeps guessing. */
export function LoginAlert() {
  const { can } = useAuth();
  const { data } = useLoginOverview(can("user:manage"));
  if (!data?.alerts.length) return null;
  return <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="Many wrong tries to log in" description={data.alerts.join(". ")}
    action={<Link to="/settings/logins"><Button size="small">Open Logins</Button></Link>} />;
}
