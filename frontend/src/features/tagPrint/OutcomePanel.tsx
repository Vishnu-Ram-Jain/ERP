/**
 * The requests that must be answered before this page can print: what came out of the printer? The list comes from the
 * server, so it is the same after a reload, in another browser and on another computer.
 */
import { useState } from "react";
import { Alert, Button, Input, Popconfirm, Segmented, Space, Typography } from "antd";
import { apiError, reportOutcome, type OutcomeAnswer } from "./api";
import { allOf, endsPilot, outcomeBody, RESULT_TEXT, type LabelResult, type OpenRequest } from "./openRequests.ts";

const PILOT_ENDS = "This ends the pilot: real tags stop at once, none of its labels may be used, and a new pilot needs a new test run and a new owner decision.";
const OPTIONS = (Object.keys(RESULT_TEXT) as LabelResult[]).map((value) => ({ value, label: RESULT_TEXT[value] }));

function OpenRequestCard({ r, busy, ready, onOpen, onReported }: {
  r: OpenRequest; busy: boolean; ready: boolean;
  onOpen: (r: OpenRequest) => void; onReported: (a: OutcomeAnswer, allPrinted: boolean) => void;
}) {
  const [results, setResults] = useState<Partial<Record<number, LabelResult>>>({});
  const [detail, setDetail] = useState(false);
  const [reason, setReason] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const n = r.labels.length;
  const what = r.kind === "test" ? "a TEST ONLY label" : `${n} tag${n === 1 ? "" : "s"}`;
  const who = r.mine ? "you" : r.user_name ?? `user ${r.user_id}`;
  const opened = r.state === "awaiting_outcome";
  const given = opened ? results : allOf(r, "not_printed");
  const body = outcomeBody(r, given, reason);

  async function send(answers: Partial<Record<number, LabelResult>>) {
    const out = outcomeBody(r, answers, reason);
    if (typeof out === "string") { setError(out); return; }
    setSending(true);
    setError(null);
    try {
      onReported(await reportOutcome(r.request_id, out), out.results.every((x) => x.result === "printed"));
    } catch (e) {
      setError(apiError(e).body.message ?? "The server did not answer. Wait a moment: if the report was recorded, this request disappears from the list.");
    } finally {
      setSending(false);
    }
  }

  const lost = (
    <>
      <Input.TextArea rows={2} maxLength={500} value={reason} aria-label={`What happened to request ${r.request_id}`}
        placeholder="What happened? (for example: the print window was cancelled)" onChange={(e) => setReason(e.target.value)} />
      {r.pilot && endsPilot(r, given) ? <Alert type="error" showIcon message={PILOT_ENDS} /> : null}
      <Popconfirm title="Record this?" description="It is final and cannot be changed later." onConfirm={() => send(given)} disabled={typeof body === "string"}>
        <Button size="small" type="primary" danger loading={sending} disabled={typeof body === "string"}>
          {opened ? "Record what came out" : "Close it: nothing is printed"}</Button>
      </Popconfirm>
    </>
  );

  return (
    <Alert type="warning" showIcon style={{ marginBottom: 12 }}
      message={opened ? `Request #${r.request_id}: what came out of the printer?` : `Request #${r.request_id} is recorded, but its print window never opened`}
      description={
        <Space direction="vertical" size={8} style={{ width: "100%" }}>
          <div>For {what}, requested by {who} on {new Date(r.requested_at).toLocaleString()}{r.pilot ? " (pilot labels)" : ""}.
            {" "}{opened ? "Nothing more can be printed for it until this is answered, on any computer." : "Nothing was printed."}</div>
          {r.kind === "labels" && (!opened || !detail) ? <Typography.Text type="secondary">{r.labels.map((l) => l.tag_number).join(", ")}</Typography.Text> : null}
          {!r.can_report ? <div>Only {who}, or someone who may reprint tags, can answer this.</div> : opened ? (
            <>
              <Space wrap>
                <Button size="small" type="primary" loading={sending} disabled={detail} onClick={() => send(allOf(r, "printed"))}>
                  {n === 1 ? "The label came out" : `All ${n} labels came out`}</Button>
                <Button size="small" disabled={sending} onClick={() => { setDetail(!detail); setResults(detail || n > 1 ? {} : allOf(r, "not_printed")); }}>
                  {detail ? "Back" : n === 1 ? "It did not, or I do not know" : "Some or all did not"}</Button>
              </Space>
              {detail ? (
                <>
                  {r.labels.map((l) => (
                    <Space key={l.position} wrap><span style={{ display: "inline-block", minWidth: 110 }}>{l.tag_number}</span>
                      <Segmented<LabelResult | ""> size="small" options={OPTIONS} value={results[l.position] ?? ""} aria-label={`Label ${l.tag_number}`}
                        onChange={(v) => setResults((x) => ({ ...x, [l.position]: v as LabelResult }))} /></Space>
                  ))}
                  {lost}
                </>
              ) : null}
            </>
          ) : (
            <>
              {r.mine ? <Button size="small" type="primary" disabled={!ready} loading={busy} onClick={() => onOpen(r)}>Open the print window</Button> : null}
              {detail ? lost : <Button size="small" onClick={() => setDetail(true)}>Do not print it</Button>}
            </>
          )}
          {error ? <Typography.Text type="danger">{error}</Typography.Text> : null}
        </Space>
      } />
  );
}

export function OutcomePanel({ requests, ...rest }: {
  requests: OpenRequest[]; busy: boolean; ready: boolean;
  onOpen: (r: OpenRequest) => void; onReported: (a: OutcomeAnswer, allPrinted: boolean) => void;
}) {
  return <>{requests.map((r) => <OpenRequestCard key={r.request_id} r={r} {...rest} />)}</>;
}
