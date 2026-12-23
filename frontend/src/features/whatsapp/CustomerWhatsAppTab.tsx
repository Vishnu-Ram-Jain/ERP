import { useState } from "react";
import { Alert, App, Button, Descriptions, Empty, Input, Space, Spin, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { type NumberRow, useChangeCustomerNumber, useCustomerNumber } from "./api";
import { endLabel, sourceLabel } from "./numberRules";
import { displayNumber, INVALID_NUMBER, parseWhatsAppNumber } from "./phoneRules";

const when = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");
const shown = (r: NumberRow) => (r.no_whatsapp ? <Tag>No WhatsApp</Tag> : r.display);

/** Customer profile → WhatsApp (D6, D16, correction 4): the current number, its source, changes and the history. */
export function CustomerWhatsAppTab({ customerId }: { customerId: number }) {
  const { message, modal } = App.useApp();
  const { data, error, isLoading } = useCustomerNumber(customerId);
  const change = useChangeCustomerNumber(customerId);
  const [editing, setEditing] = useState(false);
  const [typed, setTyped] = useState("");
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (isLoading || !data) return <Spin />;
  const cur = data.current;
  const expected = cur?.id ?? null;
  const parsed = parseWhatsAppNumber(typed);
  const run = (body: Parameters<typeof change.mutate>[0], done: string) =>
    change.mutate(body, {
      onSuccess: () => { message.success(done); setEditing(false); setTyped(""); },
      onError: (e) => message.error(errorMessage(e)),
    });
  const confirm = (title: string, content: string, onOk: () => void) =>
    modal.confirm({ title, content, okText: "Yes", cancelText: "No", onOk });

  return (
    <div>
      <Descriptions bordered size="middle" column={1} style={{ marginBottom: 16 }} labelStyle={{ width: 220 }}>
        <Descriptions.Item label="WhatsApp number">
          {cur ? (
            <Space direction="vertical" size={2}>
              <span style={{ fontSize: 16 }}>{shown(cur)}</span>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {cur.no_whatsapp ? "Marked" : "Saved"} {when(cur.set_at)} by {cur.set_by_name || "—"}, {sourceLabel(cur.source)}
              </Typography.Text>
            </Space>
          ) : data.suggestion ? (
            <Space direction="vertical" size={2}>
              <span>None saved</span>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                The registered mobile {data.suggestion.display} will be suggested when sending a bill. It is not saved as a WhatsApp number.
              </Typography.Text>
            </Space>
          ) : "None saved"}
        </Descriptions.Item>
      </Descriptions>

      {data.can_change && !editing && (
        <Space style={{ marginBottom: 16 }} wrap>
          <Button type="primary" onClick={() => { setEditing(true); setTyped(""); }}>{cur && !cur.no_whatsapp ? "Change number" : "Save a number"}</Button>
          {!cur?.no_whatsapp && (
            <Button onClick={() => confirm("Mark this customer No WhatsApp?",
              "Invoices will not be suggested for WhatsApp. An employee can still enter a number when sending if the customer asks.",
              () => run({ action: "no_whatsapp", source: "customer_profile", expected_current_id: expected }, "Marked No WhatsApp."))}>
              No WhatsApp
            </Button>
          )}
          {cur && (
            <Button danger onClick={() => confirm("Remove the saved entry?", "The history is kept.",
              () => run({ action: "remove", source: "customer_profile", expected_current_id: expected }, "Removed."))}>
              Remove
            </Button>
          )}
        </Space>
      )}
      {editing && (
        <Space direction="vertical" style={{ marginBottom: 16, width: "100%", maxWidth: 420 }}>
          <Input autoFocus aria-label="New WhatsApp number" placeholder="10-digit mobile, or + and country code" maxLength={25}
            value={typed} onChange={(e) => setTyped(e.target.value)} status={typed && !parsed ? "error" : undefined} />
          {typed && !parsed && <Typography.Text type="danger" style={{ fontSize: 12 }}>{INVALID_NUMBER}</Typography.Text>}
          {cur && !cur.no_whatsapp && parsed && <Typography.Text>{cur.display} → <b>{displayNumber(parsed)}</b></Typography.Text>}
          <Space>
            <Button type="primary" disabled={!parsed} loading={change.isPending}
              onClick={() => parsed && run({ action: "set", number: parsed, source: "customer_profile", expected_current_id: expected }, "WhatsApp number saved.")}>
              Save
            </Button>
            <Button onClick={() => setEditing(false)}>Cancel</Button>
          </Space>
        </Space>
      )}

      <Typography.Title level={5}>History</Typography.Title>
      {data.history.length === 0 ? <Empty description="Nothing recorded yet" /> : (
        <Table size="small" rowKey="id" pagination={false} dataSource={data.history} columns={[
          { title: "Number", render: (_, r) => shown(r) },
          { title: "Saved", render: (_, r) => `${when(r.set_at)} · ${r.set_by_name || "—"}` },
          { title: "Where", render: (_, r) => sourceLabel(r.source) },
          { title: "Status", render: (_, r) => (r.is_current ? <Tag color="green">Current</Tag>
            : <span>{endLabel(r.end_reason)} {when(r.ended_at)} · {r.ended_by_name || "—"}</span>) },
        ]} />
      )}
    </div>
  );
}
