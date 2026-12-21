/** B5: the owner's inspection of the 20 pilot labels of a limited acceptance. */
import { useState } from "react";
import { Alert, Button, Col, Collapse, DatePicker, Input, InputNumber, Popconfirm, Radio, Row, Space, Spin, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { apiError, usePhysicalAction, usePilotLabels } from "./api";
import { OwnerPassphrase, ownerReady } from "./OwnerPassphrase";
import { emptyPilot, pilotBlocked, pilotKey, pilotResults, type PilotDraft, type PilotLabel } from "./p6Form";
import type { FieldKey, ReadinessOut } from "./types";
import { useStoredDraft } from "./useStoredDraft";

type Check = "first_attempt" | "inside_boxes" | "legible" | "rupee_rendered";

export function PilotInspection({ acceptanceId, limit, unresolved, userId, userName, labels, authority, onDone }: {
  acceptanceId: number; limit: number; unresolved: number[]; userId: number; userName: string; labels: Record<FieldKey, string>;
  authority: ReadinessOut["owner_authority"]; onDone: (message: string | null) => void;
}) {
  const query = usePilotLabels(acceptanceId);
  const [drafts, setDrafts, clear] = useStoredDraft<Record<string, PilotDraft>>(`silvix.tagPrint.pilot.${userId}.${acceptanceId}`, () => ({}));
  const [rootCause, setRootCause] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [refused, setRefused] = useState<{ message: string; labels: Record<string, string[]> } | null>(null);
  const send = usePhysicalAction<{ outcome: "passed" | "failed" }>();
  if (query.isLoading) return <Spin />;
  if (!query.data) return <Alert type="error" showIcon message={errorMessage(query.error)} />;

  const all = query.data.labels;
  const blocked = pilotBlocked(all, drafts, limit, unresolved);
  const failed = all.filter((l) => drafts[pilotKey(l)]?.result === "fail");
  const set = (l: PilotLabel, patch: Partial<PilotDraft>) =>
    setDrafts((d) => ({ ...d, [pilotKey(l)]: { ...(d[pilotKey(l)] ?? emptyPilot(userName, new Date())), ...patch } }));

  async function submit() {
    setRefused(null);
    const given = passphrase;
    setPassphrase("");
    try {
      const out = await send.mutateAsync({ path: `acceptances/${acceptanceId}/verification`, ownerPassphrase: given,
        body: { results: pilotResults(all, drafts), root_cause: failed.length ? rootCause : null } });
      clear();
      onDone(out.outcome === "passed" ? "The pilot passed. The 20-label limit has ended."
        : "The pilot failed. The acceptance has ended and real tags are stopped. Do not release any label of this pilot.");
    } catch (e) {
      const { body } = apiError(e);
      setRefused({ message: body.message ?? "The server did not answer. Check the acceptance before sending again.", labels: (body.details?.labels as Record<string, string[]>) ?? {} });
    }
  }

  const check = (l: PilotLabel, d: PilotDraft | undefined, k: Check, label: string) => (
    <Col xs={12} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>{label}</div>
      <Radio.Group size="small" optionType="button" value={d?.[k] ?? null} aria-label={`${label}, ${l.tag_number}`} onChange={(e) => set(l, { [k]: e.target.value })}
        options={[{ label: "Yes", value: true }, { label: "No", value: false }]} /></Col>
  );

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Alert type="warning" showIcon message={`${all.length} of the ${limit} pilot labels are printed. Keep them together until the result is recorded.`}
        description="Scan each printed label, measure the two texts named, and check it by eye. One failed label ends the acceptance." />
      <Collapse size="small" items={all.map((l, i) => {
        const d = drafts[pilotKey(l)];
        return {
          key: pilotKey(l),
          label: <Space wrap><strong>{i + 1}.</strong>{l.tag_number}<Typography.Text type="secondary">request #{l.request_id}</Typography.Text>
            {d?.result ? <Tag color={d.result === "pass" ? "green" : "red"}>{d.result === "pass" ? "Good" : "Failed"}</Tag> : <Tag>Not inspected</Tag>}
            {refused?.labels[l.tag_number] ? <Tag color="red">Refused</Tag> : null}</Space>,
          children: (
            <Space direction="vertical" size={10} style={{ width: "100%" }}>
              {refused?.labels[l.tag_number] && <Alert type="error" showIcon message={refused.labels[l.tag_number].join(" ")} />}
              <Radio.Group size="small" optionType="button" value={d?.result ?? null} aria-label={`Result of ${l.tag_number}`} onChange={(e) => set(l, { result: e.target.value })}
                options={[{ label: "Good", value: "pass" }, { label: "Failed", value: "fail" }]} />
              <Row gutter={[10, 8]}>
                <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Scan the label here</div>
                  <Input size="small" value={d?.scanned_text ?? ""} maxLength={200} aria-label={`Scanned text of ${l.tag_number}`} onChange={(e) => set(l, { scanned_text: e.target.value })} /></Col>
                {check(l, d, "first_attempt", "Read at the first attempt")}
                {check(l, d, "inside_boxes", "Everything inside the tag's areas")}
                {check(l, d, "legible", "Readable")}
                {l.rupee && check(l, d, "rupee_rendered", "₹ sign printed correctly")}
                {l.measure_widths.map((k) => (
                  <Col key={k} xs={12} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Width of {labels[k] ?? k} “{l.values[k]}” (mm)</div>
                    <InputNumber<number> size="small" min={0} value={d?.widths[k] ?? null} aria-label={`Width of ${labels[k] ?? k}, ${l.tag_number}`}
                      onChange={(v) => set(l, { widths: { ...(d?.widths ?? {}), [k]: v } })} /></Col>
                ))}
                <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Inspector</div>
                  <Input size="small" value={d?.inspector ?? ""} maxLength={64} aria-label={`Inspector of ${l.tag_number}`} onChange={(e) => set(l, { inspector: e.target.value })} /></Col>
                <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Inspected at</div>
                  <DatePicker size="small" showTime format="DD-MM-YYYY HH:mm" value={d?.inspected_at ? dayjs(d.inspected_at) : null} onChange={(x) => set(l, { inspected_at: x ? x.toISOString() : null })} /></Col>
                <Col xs={24} md={12}><div style={{ fontSize: 12, color: "#64748b" }}>Note (for a failed label: what is wrong)</div>
                  <Input size="small" value={d?.note ?? ""} maxLength={500} aria-label={`Note for ${l.tag_number}`} onChange={(e) => set(l, { note: e.target.value })} /></Col>
              </Row>
            </Space>
          ),
        };
      })} />
      {failed.length > 0 && (
        <div><Typography.Text strong>Why the pilot failed</Typography.Text>
          <Input.TextArea value={rootCause} maxLength={2000} rows={2} aria-label="Why the pilot failed" onChange={(e) => setRootCause(e.target.value)} /></div>
      )}
      <OwnerPassphrase authority={authority} value={passphrase} onChange={setPassphrase} disabled={send.isPending} />
      {blocked && <Alert type="info" showIcon message={blocked} />}
      {refused && <Alert type="error" showIcon message={refused.message} />}
      <Space>
        <Popconfirm title={failed.length ? "Record a failed pilot? The acceptance ends at once." : `Record that all ${limit} labels are good?`} onConfirm={submit}
          disabled={Boolean(blocked) || !ownerReady(authority, passphrase)}>
          <Button type="primary" danger={failed.length > 0} loading={send.isPending} disabled={Boolean(blocked) || !ownerReady(authority, passphrase) || (failed.length > 0 && rootCause.trim().length < 10)}>
            {failed.length ? "Record the failed pilot" : "Record the inspection"}</Button>
        </Popconfirm>
        <Button onClick={() => onDone(null)}>Close and keep the draft</Button>
      </Space>
    </Space>
  );
}
