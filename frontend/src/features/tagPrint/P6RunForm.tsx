/** B5: one P6 test run. Every field starts empty; the server checks the numbers and works out the outcome. */
import { useEffect, useMemo, useState } from "react";
import { Alert, Button, Card, Col, Collapse, DatePicker, Input, InputNumber, Popconfirm, Radio, Row, Segmented, Select, Space, Tag, Typography } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { apiError, resumeRequest, usePhysicalAction, useTestRequests } from "./api";
import {
  emptyRun, ENVIRONMENT_FIELDS, explain, itemsOf, RESULT_LABELS, resultsFor, runBody, runProblems, startItem,
  type ItemDraft, type ItemResult, type ItemSpec, type RunContext, type RunDraft, type RunKind, type RunOut, type Spec,
} from "./p6Form";
import type { ReadinessOut, TagPrintConfig } from "./types";
import { useStoredDraft } from "./useStoredDraft";

type Values = Record<string, unknown>;

function YesNo({ value, onChange, label }: { value: unknown; onChange: (v: boolean) => void; label: string }) {
  return (
    <Radio.Group size="small" optionType="button" value={value ?? null} aria-label={label} onChange={(e) => onChange(e.target.value)}
      options={[{ label: "Yes", value: true }, { label: "No", value: false }]} />
  );
}

function Field({ spec, value, onChange, ctx }: { spec: Spec; value: unknown; onChange: (v: unknown) => void; ctx: RunContext }) {
  if (spec.t === "group") {
    return (
      <div style={{ borderLeft: "2px solid #e2e8f0", paddingLeft: 10 }}>
        <Typography.Text strong>{spec.label}</Typography.Text>
        <Fields specs={spec.fields} value={(value as Values) ?? {}} onChange={onChange} ctx={ctx} />
      </div>
    );
  }
  if (spec.t === "rows") {
    const rows = (value as Values[] | undefined) ?? [];
    const set = (i: number, v: Values) => onChange(rows.map((r, j) => (j === i ? v : r)));
    return (
      <div>
        <Typography.Text strong>{spec.label}</Typography.Text>
        {rows.map((r, i) => (
          <div key={i} style={{ display: "flex", gap: 8, alignItems: "flex-end", borderBottom: "1px solid #f1f5f9", padding: "6px 0" }}>
            <div style={{ flex: 1 }}><Fields specs={spec.fields} value={r} onChange={(v) => set(i, v)} ctx={ctx} /></div>
            <Button size="small" type="text" icon={<DeleteOutlined />} aria-label={`Remove row ${i + 1}`} onClick={() => onChange(rows.filter((_, j) => j !== i))} />
          </div>
        ))}
        <Button size="small" icon={<PlusOutlined />} style={{ marginTop: 6 }} onClick={() => onChange([...rows, {}])}>Add a row</Button>
      </div>
    );
  }
  const requests = ctx.requestIds.map((id) => ({ value: id, label: `#${id}` }));
  const options = spec.t === "pick" ? (spec.k === "field" ? ctx.fields.map((f) => ({ value: f.key as string, label: f.label })) : spec.options.map(([v, label]) => ({ value: v, label }))) : [];
  return (
    <div>
      <div style={{ fontSize: 12, color: "#64748b" }}>{spec.label}{spec.unit ? ` (${spec.unit})` : ""}</div>
      {spec.t === "yes" ? <YesNo value={value} onChange={onChange} label={spec.label} />
        : spec.t === "int" || spec.t === "num" ? <InputNumber<number> size="small" style={{ width: 110 }} value={(value as number) ?? null} precision={spec.t === "int" ? 0 : undefined} aria-label={spec.label} onChange={onChange} />
        : spec.t === "text" ? <Input size="small" value={(value as string) ?? ""} maxLength={200} aria-label={spec.label} onChange={(e) => onChange(e.target.value)} />
        : <Select size="small" allowClear style={{ minWidth: 150, width: "100%" }} value={(value as never) ?? undefined} aria-label={spec.label} placeholder="Choose"
            mode={spec.t === "requests" ? "multiple" : undefined} options={(spec.t === "pick" ? options : requests) as never} onChange={(v) => onChange(v ?? null)} />}
    </div>
  );
}

function Fields({ specs, value, onChange, ctx }: { specs: Spec[]; value: Values; onChange: (v: Values) => void; ctx: RunContext }) {
  return (
    <Row gutter={[10, 8]}>
      {specs.map((s) => (
        <Col key={s.k} xs={24} sm={s.t === "group" || s.t === "rows" ? 24 : 12} md={s.t === "group" || s.t === "rows" ? 24 : 6}>
          <Field spec={s} value={value[s.k]} onChange={(v) => onChange({ ...value, [s.k]: v })} ctx={ctx} />
        </Col>
      ))}
    </Row>
  );
}

/** PT12: asks the server for the labels of an earlier test request again. Nothing is printed, whatever it answers. */
function SendAgain({ ctx, onCode }: { ctx: RunContext; onCode: (code: string) => void }) {
  const [id, setId] = useState<number | null>(null);
  const [answer, setAnswer] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  async function send() {
    setBusy(true);
    try {
      await resumeRequest(id!);
      setAnswer({ ok: false, text: "It was NOT refused. Save the changed layout first, then try again." });
    } catch (e) {
      const { body } = apiError(e);
      const ok = body.code === "print_request_layout_stale";
      setAnswer({ ok, text: body.message ?? "The server did not answer." });
      if (ok) onCode(body.code!);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Space direction="vertical" size={6}>
      <Space wrap>
        <Select size="small" style={{ minWidth: 130 }} placeholder="Request" aria-label="Request to send again" value={id ?? undefined}
          options={ctx.requestIds.map((value) => ({ value, label: `#${value}` }))} onChange={setId} />
        <Button size="small" disabled={id === null} loading={busy} onClick={send}>Send it again (must be refused)</Button>
      </Space>
      {answer ? <Alert type={answer.ok ? "success" : "warning"} showIcon message={answer.text} /> : null}
    </Space>
  );
}

function ItemForm({ spec, draft, onChange, ctx, problems }: {
  spec: ItemSpec; draft: ItemDraft; onChange: (d: ItemDraft) => void; ctx: RunContext; problems?: string[];
}) {
  const set = (patch: Partial<ItemDraft>) => onChange({ ...draft, ...patch });
  const line = (k: "scope_performed" | "scope_missing" | "blocked_by" | "na_reason" | "note", label: string) => (
    <Col xs={24} md={12}><div style={{ fontSize: 12, color: "#64748b" }}>{label}</div>
      <Input size="small" maxLength={500} value={draft[k]} aria-label={label} onChange={(e) => set({ [k]: e.target.value })} /></Col>
  );
  const r = draft.result;
  return (
    <Space direction="vertical" size={10} style={{ width: "100%" }}>
      {problems?.length ? <Alert type="error" showIcon message="The server refused this result" description={<ul style={{ margin: 0, paddingLeft: 18 }}>{problems.map((p) => <li key={p}>{explain(spec, p)}</li>)}</ul>} /> : null}
      {r !== "BLOCKED" && <Fields specs={r === "NOT_APPLICABLE" ? spec.fields.filter((f) => f.k === "q1") : spec.fields} value={draft.measurements} onChange={(measurements) => set({ measurements })} ctx={ctx} />}
      {spec.key === "PT12" && r !== "BLOCKED" && <SendAgain ctx={ctx} onCode={(replay_refusal_code) => set({ measurements: { ...draft.measurements, replay_refusal_code } })} />}
      <Row gutter={[10, 8]}>
        {r === "PARTIAL" && line("scope_performed", "What was tested")}
        {(r === "PARTIAL" || r === "BLOCKED") && line("scope_missing", "What was not tested")}
        {r === "BLOCKED" && line("blocked_by", "What prevented it")}
        {r === "NOT_APPLICABLE" && line("na_reason", "Why it does not apply")}
        {line("note", "Note")}
        <Col xs={24} md={12}><div style={{ fontSize: 12, color: "#64748b" }}>Evidence (photo or file names, one per line)</div>
          <Input.TextArea size="small" autoSize={{ minRows: 1, maxRows: 6 }} value={draft.evidence} aria-label="Evidence" onChange={(e) => set({ evidence: e.target.value })} /></Col>
        <Col xs={24} md={12}><div style={{ fontSize: 12, color: "#64748b" }}>Tested by</div>
          <Input size="small" maxLength={64} value={draft.tested_by} aria-label="Tested by" onChange={(e) => set({ tested_by: e.target.value })} /></Col>
        <Col xs={24} md={12}><div style={{ fontSize: 12, color: "#64748b" }}>Tested at</div>
          <DatePicker size="small" showTime format="DD-MM-YYYY HH:mm" value={draft.tested_at ? dayjs(draft.tested_at) : null} onChange={(d) => set({ tested_at: d ? d.toISOString() : null })} /></Col>
      </Row>
    </Space>
  );
}

type UaData = { getHighEntropyValues?: (h: string[]) => Promise<{ fullVersionList?: { brand: string; version: string }[] }> };
const BROWSERS = ["Google Chrome", "Microsoft Edge"];

export function P6RunForm({ userId, userName, readiness, config, ctx, onDone }: {
  userId: number; userName: string; readiness: ReadinessOut; config: TagPrintConfig;
  ctx: Omit<RunContext, "requestIds">; onDone: (run: RunOut | null) => void;
}) {
  const [draft, setDraft, clear] = useStoredDraft<RunDraft>(`silvix.tagPrint.p6run.${userId}`, () => emptyRun(readiness.f2));
  const [refused, setRefused] = useState<{ message: string; items: Record<string, string[]> } | null>(null);
  const requests = useTestRequests();
  const send = usePhysicalAction<RunOut>();
  const context = useMemo<RunContext>(() => ({ ...ctx, requestIds: draft.requestIds }), [ctx, draft.requestIds]);
  const specs = itemsOf(draft.kind);
  const problems = runProblems(draft, readiness.f2);
  const done = specs.filter((s) => draft.items[s.key]?.result).length;
  const set = (patch: Partial<RunDraft>) => setDraft((d) => ({ ...d, ...patch }));
  const env = (k: string, v: string) => setDraft((d) => ({ ...d, environment: { ...d.environment, [k]: v } }));

  useEffect(() => {
    if (draft.environment.browser_version) return;
    (navigator as { userAgentData?: UaData }).userAgentData?.getHighEntropyValues?.(["fullVersionList"]).then((u) => {
      const b = u.fullVersionList?.find((x) => BROWSERS.includes(x.brand));
      if (b) setDraft((d) => (d.environment.browser_version ? d : { ...d, environment: { ...d.environment, browser: b.brand, browser_version: b.version } }));
    }).catch(() => undefined);
    // Once, when the form opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function choose(spec: ItemSpec, result: ItemResult | null) {
    setDraft((d) => {
      const items = { ...d.items };
      if (result === null) delete items[spec.key];
      else items[spec.key] = items[spec.key] ? { ...items[spec.key], result } : startItem(spec, result, context, userName, new Date());
      return { ...d, items };
    });
  }

  async function submit() {
    setRefused(null);
    const newest = requests.data?.items.find((r) => r.request_id === Math.max(...draft.requestIds));
    try {
      const run = await send.mutateAsync({ path: "test-runs",
        body: runBody(draft, newest?.config_version ?? readiness.config_version, config.physical.printer.printer_serial) });
      clear();
      onDone(run);
    } catch (e) {
      const { body } = apiError(e);
      setRefused({ message: body.message ?? "The server did not answer. Check the list of test runs before sending again.",
        items: (body.details?.items as Record<string, string[]>) ?? {} });
    }
  }

  return (
    <Space direction="vertical" size={12} style={{ width: "100%" }}>
      <Alert type="info" showIcon message="Enter only what was really measured on printed TEST ONLY labels."
        description="A test that was not done stays empty. This form is kept in this browser until you record it or clear it. A test run never allows real tags by itself." />
      <Card size="small" title="The run">
        <Row gutter={[12, 10]}>
          <Col span={24}>
            <Segmented value={draft.kind} onChange={(v) => set({ kind: v as RunKind })}
              options={[{ value: "full", label: "Full run (22 tests)" }, { value: "spot_check", label: "Spot check (3 tests)" }]} />
          </Col>
          <Col xs={24} md={12}>
            <div style={{ fontSize: 12, color: "#64748b" }}>TEST ONLY requests printed for this run</div>
            <Select mode="multiple" style={{ width: "100%" }} value={draft.requestIds} aria-label="TEST ONLY requests" loading={requests.isLoading}
              status={requests.isError ? "error" : undefined} placeholder={requests.isError ? "The requests could not be loaded" : "Choose"}
              options={(requests.data?.items ?? []).map((r) => ({ value: r.request_id, label: `#${r.request_id} · version ${r.config_version} · ${new Date(r.requested_at).toLocaleString()}` }))}
              onChange={(requestIds) => set({ requestIds })} />
          </Col>
          <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Printer serial number</div>
            {config.physical.printer.printer_serial ?? <Typography.Text type="danger">Not saved in the printer settings</Typography.Text>}</Col>
          <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Scanner serial number</div>
            <Input value={draft.scannerSerial} maxLength={64} aria-label="Scanner serial number" onChange={(e) => set({ scannerSerial: e.target.value })} /></Col>
        </Row>
      </Card>
      <Card size="small" title="Computer and printer used">
        <Row gutter={[12, 10]}>
          <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Browser *</div>
            <Select style={{ width: "100%" }} value={draft.environment.browser || undefined} aria-label="Browser" placeholder="Choose" options={BROWSERS.map((value) => ({ value }))} onChange={(v) => env("browser", v)} /></Col>
          <Col xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>Browser version *</div>
            <Input value={draft.environment.browser_version ?? ""} placeholder="143.0.0.0" aria-label="Browser version" onChange={(e) => env("browser_version", e.target.value.trim())} /></Col>
          {ENVIRONMENT_FIELDS.map((f) => (
            <Col key={f.k} xs={24} md={6}><div style={{ fontSize: 12, color: "#64748b" }}>{f.label}{"required" in f ? " *" : ""}</div>
              <Input value={draft.environment[f.k] ?? ""} maxLength={f.k === "dialog_settings" ? 500 : 64} aria-label={f.label} onChange={(e) => env(f.k, e.target.value)} /></Col>
          ))}
        </Row>
      </Card>
      <Card size="small" title={`Tests: ${done} of ${specs.length} entered`}>
        <Collapse size="small" items={specs.map((s) => {
          const item = draft.items[s.key];
          return {
            key: s.key,
            label: <Space wrap><strong>{s.key}</strong>{s.title}
              {item?.result ? <Tag color={item.result === "FULL_PASS" ? "green" : item.result === "FAIL" ? "red" : "gold"}>{RESULT_LABELS[item.result]}</Tag> : <Tag>Not done</Tag>}
              {refused?.items[s.key] ? <Tag color="red">Refused</Tag> : null}</Space>,
            children: (
              <Space direction="vertical" size={10} style={{ width: "100%" }}>
                <Typography.Text type="secondary">{s.how}</Typography.Text>
                <Space wrap>
                  <Radio.Group size="small" optionType="button" value={item?.result ?? null} aria-label={`Result of ${s.key}`} onChange={(e) => choose(s, e.target.value)}
                    options={resultsFor(s.key).map((value) => ({ value, label: RESULT_LABELS[value] }))} />
                  {item && <Popconfirm title={`Clear everything entered for ${s.key}?`} onConfirm={() => choose(s, null)}><Button size="small">Clear</Button></Popconfirm>}
                </Space>
                {item?.result && <ItemForm spec={s} draft={item} ctx={context} problems={refused?.items[s.key]} onChange={(d) => setDraft((x) => ({ ...x, items: { ...x.items, [s.key]: d } }))} />}
              </Space>
            ),
          };
        })} />
      </Card>
      {problems.map((p) => <Alert key={p} type="warning" showIcon message={p} />)}
      {refused && <Alert type="error" showIcon message={refused.message} />}
      <Space>
        <Button type="primary" disabled={problems.length > 0} loading={send.isPending} onClick={submit}>Record the test run</Button>
        <Button onClick={() => onDone(null)}>Close and keep the draft</Button>
        <Popconfirm title="Clear the whole draft?" onConfirm={() => { clear(); setRefused(null); }}><Button danger>Clear the draft</Button></Popconfirm>
      </Space>
    </Space>
  );
}
