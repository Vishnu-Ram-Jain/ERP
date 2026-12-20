/**
 * Settings -> Tag Print Approval (B4 / B5): the steps from a measured tag to real printing, in order.
 * P0 confirmation, P6 test runs, the owner's decisions, the acceptance and the pilot. Every record is made by the
 * server, which checks it again; this page only collects what it needs and shows what is recorded.
 */
import { useMemo, useState, type ReactNode } from "react";
import { Alert, App, Button, Card, Checkbox, Col, DatePicker, Descriptions, Input, Modal, Row, Space, Spin, Switch, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { Link } from "react-router-dom";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { usePhysicalAction, usePhysicalHistory, useTagPrintConfig, useTagPrintReadiness } from "./api";
import { OwnerPassphrase, ownerBlocked, ownerReady } from "./OwnerPassphrase";
import { GEOMETRY_LABELS, measurementText, ReadinessPanel } from "./PhysicalPanels";
import { P6RunForm } from "./P6RunForm";
import {
  acceptanceNeeds, EVIDENCE, ITEMS, passedRun, RESULT_LABELS, usableRisk, type AcceptanceOut, type ConfirmationOut, type PhysicalHistory, type RiskOut, type RunOut,
} from "./p6Form";
import { PilotInspection } from "./PilotInspection";
import { FIELD_KEYS, GEOMETRY_MEASUREMENT_KEYS, type FieldKey, type ReadinessOut, type TagPrintConfig } from "./types";
import { useStoredDraft } from "./useStoredDraft";

const when = (s: string) => new Date(s).toLocaleString();
const PERM_CONFIRM = "tag_print_physical:confirm";
const PERM_ACCEPT = "tag_print_physical:accept";
const OUTCOME: Record<string, { color: string; text: string }> = {
  passed_full: { color: "green", text: "Passed" }, passed_limited: { color: "gold", text: "Passed, limited" },
  failed: { color: "red", text: "Failed" }, incomplete: { color: "default", text: "Incomplete" },
};
const ACCEPTANCE: Record<AcceptanceOut["status"], { color: string; text: string }> = {
  active: { color: "green", text: "Active" }, revoked: { color: "red", text: "Withdrawn" },
  risk_revoked: { color: "red", text: "Ended: an owner decision was withdrawn" }, not_current: { color: "default", text: "Ended: the layout or measurements changed" },
};
const CONFIRMATION: Record<ConfirmationOut["status"], { color: string; text: string }> = {
  head: { color: "green", text: "Valid" }, superseded: { color: "default", text: "Replaced" }, revoked: { color: "red", text: "Withdrawn" }, lineage_revoked: { color: "default", text: "Ended" },
};

interface DialogSpec {
  title: string;
  body: ReactNode;
  /** Exact texts the person agrees to; the server compares them. */
  agree?: string[];
  text?: { label: string; min: number; max: number };
  owner?: boolean;
  ok: string;
  danger?: boolean;
  send: (text: string) => { path: string; body: unknown };
  done: string;
}

function ActionDialog({ spec, authority, onClose }: { spec: DialogSpec; authority: ReadinessOut["owner_authority"]; onClose: () => void }) {
  const { message } = App.useApp();
  const [text, setText] = useState("");
  const [agreed, setAgreed] = useState<boolean[]>([]);
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const action = usePhysicalAction();
  const n = text.trim().length;
  const ready = (spec.agree ?? []).every((_, i) => agreed[i]) && (!spec.text || (n >= spec.text.min && n <= spec.text.max)) && (!spec.owner || ownerReady(authority, passphrase));

  async function submit() {
    const given = passphrase;
    setPassphrase("");
    setError(null);
    try {
      await action.mutateAsync({ ...spec.send(text.trim()), ownerPassphrase: spec.owner ? given : undefined });
      message.success(spec.done);
      onClose();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <Modal open title={spec.title} onCancel={onClose} onOk={submit} okText={spec.ok} maskClosable={false} width={680} confirmLoading={action.isPending}
      okButtonProps={{ disabled: !ready, danger: spec.danger }}>
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        {spec.body}
        {spec.text && (
          <div><Typography.Text strong>{spec.text.label}</Typography.Text>
            <Input.TextArea rows={3} value={text} maxLength={spec.text.max} aria-label={spec.text.label} onChange={(e) => setText(e.target.value)} />
            {spec.text.min > 0 && <Typography.Text type="secondary" style={{ fontSize: 12 }}>At least {spec.text.min} characters.</Typography.Text>}</div>
        )}
        {(spec.agree ?? []).map((a, i) => (
          <Checkbox key={a} checked={agreed[i] ?? false} onChange={(e) => setAgreed((x) => { const y = [...x]; y[i] = e.target.checked; return y; })}>{a}</Checkbox>
        ))}
        {spec.owner && <OwnerPassphrase authority={authority} value={passphrase} onChange={setPassphrase} disabled={action.isPending} />}
        {error && <Alert type="error" showIcon message="The server refused this" description={error} />}
      </Space>
    </Modal>
  );
}

const withdraw = (title: string, body: string, path: string, done: string): DialogSpec => ({
  title, body: <Alert type="warning" showIcon message={body} />, text: { label: "Reason", min: 10, max: 500 }, ok: "Withdraw", danger: true,
  send: (reason) => ({ path, body: { reason } }), done });

interface Evidence { items: Record<string, { reference: string; note: string }>; clarified: boolean; clarification: { reference: string; statement: string; date: string | null } }

function AcceptanceForm({ readiness, history, config, userId, onClose }: {
  readiness: ReadinessOut; history: PhysicalHistory; config: TagPrintConfig; userId: number; onClose: () => void;
}) {
  const { message } = App.useApp();
  const [d, setD, clear] = useStoredDraft<Evidence>(`silvix.tagPrint.p6evidence.${userId}`, () => ({ items: {}, clarified: false, clarification: { reference: "", statement: "", date: null } }));
  const [agreed, setAgreed] = useState({ main: false, layout: false });
  const [passphrase, setPassphrase] = useState("");
  const [error, setError] = useState<string | null>(null);
  const action = usePhysicalAction<AcceptanceOut>();
  const run = passedRun(history);
  const needs = acceptanceNeeds(readiness, history, config, d.clarified);
  const scope = run?.outcome === "passed_full" ? "full" : "limited";
  const acks = readiness.p6_acknowledgements;
  const missing = EVIDENCE.filter(([k]) => !d.items[k]?.reference.trim()).length;
  const c = d.clarification;
  const clarificationReady = !d.clarified || (Boolean(c.reference.trim()) && c.statement.trim().length >= 10 && Boolean(c.date) && ownerReady(readiness.owner_authority, passphrase));
  const item = (k: string, patch: Partial<{ reference: string; note: string }>) =>
    setD((x) => ({ ...x, items: { ...x.items, [k]: { ...(x.items[k] ?? { reference: "", note: "" }), ...patch } } }));
  const clarify = (patch: Partial<Evidence["clarification"]>) => setD((x) => ({ ...x, clarification: { ...x.clarification, ...patch } }));

  async function submit() {
    if (!run) return;
    const given = passphrase;
    setPassphrase("");
    setError(null);
    const risks = [d.clarified ? null : usableRisk(history, "O-8", run, config), scope === "limited" ? usableRisk(history, "O-9", run, config) : null];
    try {
      await action.mutateAsync({ path: "acceptances", ownerPassphrase: d.clarified ? given : undefined, body: {
        config_version: readiness.config_version, f2: readiness.f2, test_run_id: run.id,
        evidence: Object.fromEntries(EVIDENCE.map(([k]) => [k, { reference: d.items[k].reference.trim(), note: d.items[k].note.trim() || null }])),
        manufacturer_clarification: d.clarified ? { reference: c.reference.trim(), statement: c.statement.trim(), statement_date: c.date } : null,
        risk_acceptance_ids: risks.flatMap((r) => (r ? [r.id] : [])), acknowledgement: acks[scope], layout_acknowledgement: acks.layout } });
      clear();
      message.success(scope === "limited" ? "P6 is accepted, limited. Up to 20 pilot labels can now be printed." : "P6 is accepted. Real tags can now be printed.");
      onClose();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <Modal open title="Accept physical printing (P6)" width={860} maskClosable={false} onCancel={onClose} okText="Accept P6" onOk={submit} confirmLoading={action.isPending}
      okButtonProps={{ danger: true, disabled: needs.length > 0 || missing > 0 || !agreed.main || !agreed.layout || !clarificationReady }}>
      <Space direction="vertical" size={12} style={{ width: "100%" }}>
        <Alert type="warning" showIcon message={scope === "limited" ? "This allows real inventory tags: at first only 20 pilot labels, kept for inspection." : "This allows real inventory tags to be printed."} />
        {needs.length > 0 && <Alert type="error" showIcon message="Still missing" description={<ul style={{ margin: 0, paddingLeft: 18 }}>{needs.map((n) => <li key={n}>{n}</li>)}</ul>} />}
        <Typography.Text strong>Evidence: the file or photo name of each, kept by the shop ({EVIDENCE.length - missing} of {EVIDENCE.length})</Typography.Text>
        <Table size="small" rowKey={(r) => r[0]} pagination={false} dataSource={EVIDENCE} columns={[
          { title: "Item", width: 290, render: (_, [, label]) => label },
          { title: "File or photo", render: (_, [k, label]) => <Input size="small" maxLength={500} value={d.items[k]?.reference ?? ""} aria-label={label} onChange={(e) => item(k, { reference: e.target.value })} /> },
          { title: "Note", width: 200, render: (_, [k, label]) => <Input size="small" maxLength={500} value={d.items[k]?.note ?? ""} aria-label={`Note: ${label}`} onChange={(e) => item(k, { note: e.target.value })} /> },
        ]} />
        <Space><Switch checked={d.clarified} onChange={(clarified) => setD((x) => ({ ...x, clarified }))} aria-label="TVS-E has answered in writing" />
          <span>TVS-E has answered in writing about dimension b (used instead of the owner's O-8 decision)</span></Space>
        {d.clarified && (
          <Space direction="vertical" style={{ width: "100%" }}>
            <Row gutter={10}>
              <Col xs={24} md={16}><Input placeholder="Letter or e-mail reference" maxLength={500} value={c.reference} aria-label="Letter or e-mail reference" onChange={(e) => clarify({ reference: e.target.value })} /></Col>
              <Col xs={24} md={8}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" placeholder="Date of the answer" value={c.date ? dayjs(c.date) : null} onChange={(x) => clarify({ date: x ? x.format("YYYY-MM-DD") : null })} /></Col>
            </Row>
            <Input.TextArea rows={2} placeholder="TVS-E's answer, word for word" maxLength={2000} value={c.statement} aria-label="TVS-E's answer" onChange={(e) => clarify({ statement: e.target.value })} />
            <OwnerPassphrase authority={readiness.owner_authority} value={passphrase} onChange={setPassphrase} disabled={action.isPending} />
          </Space>
        )}
        <Checkbox checked={agreed.main} onChange={(e) => setAgreed((a) => ({ ...a, main: e.target.checked }))}>{acks[scope]}</Checkbox>
        <Checkbox checked={agreed.layout} onChange={(e) => setAgreed((a) => ({ ...a, layout: e.target.checked }))}>{acks.layout}</Checkbox>
        {error && <Alert type="error" showIcon message="The server refused this" description={error} />}
      </Space>
    </Modal>
  );
}

const title = (n: number, text: string, done: boolean) => <Space>{`${n}. ${text}`}{done ? <Tag color="green">Done</Tag> : <Tag>To do</Tag>}</Space>;

export function TagPrintApprovalPage() {
  const { user, can } = useAuth();
  const { message } = App.useApp();
  const readiness = useTagPrintReadiness();
  const history = usePhysicalHistory();
  const config = useTagPrintConfig();
  const [dialog, setDialog] = useState<DialogSpec | null>(null);
  const [open, setOpen] = useState<"run" | "accept" | "pilot" | null>(null);
  const cfg = config.data?.config;
  const labels = useMemo(() => Object.fromEntries((config.data?.catalog ?? []).map((c) => [c.key, c.label])) as Record<FieldKey, string>, [config.data]);
  const runContext = useMemo(() => {
    const on = cfg ? FIELD_KEYS.filter((k) => k !== "qr_code" && cfg.template.fields[k].enabled) : [];
    return { fields: on.map((key) => ({ key, label: labels[key] ?? key })),
      fonts: Array.from(new Set(on.map((k) => (cfg!.template.fields[k] as { font: string }).font))) };
  }, [cfg, labels]);

  const failed = readiness.error ?? history.error ?? config.error;
  if (failed) return <Alert type="error" showIcon message="The approval records could not be loaded" description={errorMessage(failed)} />;
  if (!readiness.data || !history.data || !cfg || !user) return <Spin style={{ display: "block", margin: 60 }} />;
  const r = readiness.data;
  const h = history.data;
  const run = passedRun(h);
  const active = h.acceptances.find((a) => a.status === "active") ?? null;
  const accept = can(PERM_ACCEPT);
  const mayOwn = ownerBlocked(r.owner_authority) === null;
  const basis = r.estimated_fields.length ? "owner_baseline" : "measured";

  const confirmP0 = (): DialogSpec => ({
    title: "Confirm the tag measurements (P0)", ok: "Confirm the measurements", done: "The measurements are confirmed.",
    body: <Descriptions size="small" bordered column={2} items={GEOMETRY_MEASUREMENT_KEYS.filter((k) => cfg.physical.geometry[k] !== null)
      .map((k) => ({ key: k, label: GEOMETRY_LABELS[k], children: measurementText(cfg.physical.geometry[k]) }))} />,
    agree: [r.acknowledgements[basis]], text: { label: "Notes (optional)", min: 0, max: 500 },
    send: (notes) => ({ path: "confirmations", body: { config_version: r.config_version, f1e: r.f1e, basis, decision_ref: basis === "owner_baseline" ? "D8" : null,
      acknowledgement: r.acknowledgements[basis], notes: notes || null } }),
  });
  const risk = (ref: "O-8" | "O-9", forRun: RunOut): DialogSpec => ({
    title: `${ref}: ${r.owner_risk_decisions[ref].title}`, ok: "Record the owner's decision", done: `${ref} is recorded.`, owner: true, danger: true,
    body: <Alert type="warning" showIcon message="What is not proven" description={<>{r.owner_risk_decisions[ref].discrepancy}
      <div>{ref === "O-8" ? `For printer ${cfg.physical.printer.printer_model ?? "(model not saved)"}, serial ${cfg.physical.printer.printer_serial ?? "(not saved)"}. ` : "For one acceptance only. "}Based on test run #{forRun.id}.</div></>} />,
    text: { label: "The owner's reason", min: 10, max: 2000 }, agree: [r.owner_risk_decisions[ref].acknowledgement],
    send: (rationale) => ({ path: "owner-risk-acceptances", body: { decision_ref: ref, config_version: r.config_version, f2: r.f2, test_run_id: forRun.id, rationale,
      acknowledgement: r.owner_risk_decisions[ref].acknowledgement } }),
  });

  const riskRow = (ref: "O-8" | "O-9") => {
    const found = usableRisk(h, ref, run, cfg);
    const needed = ref === "O-8" || run?.outcome === "passed_limited";
    return (
      <div key={ref} style={{ display: "flex", justifyContent: "space-between", gap: 12, padding: "6px 0" }}>
        <Space wrap><strong>{ref}</strong>{r.owner_risk_decisions[ref].title}
          {found ? <Tag color="green">Recorded by the owner</Tag> : needed && !active ? <Tag color="gold">Not recorded</Tag> : null}</Space>
        {accept && !found && needed && !active && <Button size="small" disabled={!run || !mayOwn} title={!run ? "A full test run must pass first" : ownerBlocked(r.owner_authority) ?? undefined}
          onClick={() => run && setDialog(risk(ref, run))}>Record</Button>}
      </div>
    );
  };

  return (
    <div style={{ padding: 16, maxWidth: 1200 }}>
      <Typography.Title level={3} style={{ marginTop: 0 }}>Tag Print Approval</Typography.Title>
      <Typography.Paragraph type="secondary">The steps before real inventory tags can be printed. The margins and the printer are set in <Link to="/settings/tag-print">Tag Print Configuration</Link>.</Typography.Paragraph>
      <ReadinessPanel readiness={r} loading={false} error={null} />
      {!r.p6_required && <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Real tags do not wait for the printer acceptance (P6)"
        description="Owner decision of 21-12-2026. Step 1, the confirmed tag measurements, is still required. To carry out the formal P6 with its 20-label pilot, first set TAG_PRINT_REQUIRE_P6=true on the server: real tags then stop until P6 is accepted." />}
      {accept && !mayOwn && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="Owner decisions are not available" description={ownerBlocked(r.owner_authority)} />}

      <Card size="small" style={{ marginBottom: 12 }} title={title(1, "Confirm the tag measurements (P0)", r.confirmation !== null)}
        extra={can(PERM_CONFIRM) && !r.confirmation ? <Button size="small" type="primary" disabled={!r.configured || !r.f1e} onClick={() => setDialog(confirmP0())}>Confirm</Button> : null}>
        <Table<ConfirmationOut> size="small" rowKey="id" pagination={false} dataSource={h.confirmations} locale={{ emptyText: "Nothing is confirmed yet." }} columns={[
          { title: "#", dataIndex: "id", width: 60 }, { title: "Confirmed", render: (_, c) => `${when(c.confirmed_at)}, version ${c.config_version}` },
          { title: "Basis", render: (_, c) => (c.basis === "owner_baseline" ? `Owner baseline ${c.decision_ref} (${c.estimated_keys.length} estimated values)` : "Measured") },
          { title: "Status", render: (_, c) => <Tag color={CONFIRMATION[c.status].color}>{CONFIRMATION[c.status].text}</Tag> },
          { title: "", width: 100, render: (_, c) => (c.status === "head" && can(PERM_CONFIRM) ? <Button size="small" onClick={() => setDialog(withdraw("Withdraw the confirmation", "All printing stops, TEST ONLY labels included, until the measurements are confirmed again. A P6 acceptance ends too.", `confirmations/${c.id}/revoke`, "The confirmation is withdrawn."))}>Withdraw</Button> : null) },
        ]} />
      </Card>

      <Card size="small" style={{ marginBottom: 12 }} title={title(2, "Test the printer and the scanner (P6)", run !== null)}
        extra={accept ? <Button size="small" type="primary" disabled={!r.confirmation || !r.f2} title={r.confirmation ? undefined : "Confirm the measurements first"} onClick={() => setOpen("run")}>Enter a test run</Button> : null}>
        <Table<RunOut> size="small" rowKey="id" pagination={h.test_runs.length > 10 ? { pageSize: 10 } : false} dataSource={h.test_runs} locale={{ emptyText: "No test run is recorded yet." }}
          columns={[
            { title: "#", dataIndex: "id", width: 60 }, { title: "Recorded", render: (_, x) => `${when(x.recorded_at)}, version ${x.config_version}` },
            { title: "Kind", render: (_, x) => (x.kind === "full" ? "Full" : "Spot check") },
            { title: "Outcome", render: (_, x) => <Space><Tag color={OUTCOME[x.outcome]?.color}>{OUTCOME[x.outcome]?.text ?? x.outcome}</Tag>{!x.matches_current && <Tag>Older layout</Tag>}</Space> },
            { title: "Not fully passed", render: (_, x) => x.open_items.map((i) => i.item).join(", ") || "None" },
          ]}
          expandable={{ expandedRowRender: (x) => (
            <Space direction="vertical" size={4}>{x.checklist.map((i) => {
              const about = x.open_items.find((o) => o.item === i.item);
              return <div key={i.item}><strong>{i.item}</strong> {ITEMS.find((s) => s.key === i.item)?.title}: {RESULT_LABELS[i.result]}
                {about ? <Typography.Text type="secondary"> {[about.scope_missing, about.blocked_by, ...about.below_minimum, i.note].filter(Boolean).join("; ")}</Typography.Text> : null}</div>;
            })}</Space>) }} />
      </Card>

      <Card size="small" style={{ marginBottom: 12 }} title={title(3, "The owner's decisions", active !== null || (run !== null && Boolean(usableRisk(h, "O-8", run, cfg)) && (run.outcome !== "passed_limited" || Boolean(usableRisk(h, "O-9", run, cfg)))))}>
        {(["O-8", "O-9"] as const).map(riskRow)}
        {h.owner_risk_acceptances.length > 0 && (
          <Table<RiskOut> size="small" rowKey="id" pagination={false} dataSource={h.owner_risk_acceptances} columns={[
            { title: "#", dataIndex: "id", width: 60 }, { title: "Decision", dataIndex: "decision_ref" }, { title: "Recorded", render: (_, x) => `${when(x.approved_at)} by ${x.approver.full_name}` },
            { title: "Reason", dataIndex: "rationale" }, { title: "Status", render: (_, x) => (x.status === "revoked" ? <Tag color="red">Withdrawn</Tag> : <Tag color="green">Recorded</Tag>) },
            { title: "", width: 100, render: (_, x) => (x.status === "recorded" && accept ? <Button size="small" onClick={() => setDialog(withdraw(`Withdraw ${x.decision_ref}`, "An acceptance that relies on this decision ends at once.", `owner-risk-acceptances/${x.id}/revoke`, "The decision is withdrawn."))}>Withdraw</Button> : null) },
          ]} />
        )}
      </Card>

      <Card size="small" style={{ marginBottom: 12 }} title={title(4, "Accept physical printing (P6)", active !== null)}
        extra={accept && !active ? <Button size="small" type="primary" disabled={!run} title={run ? undefined : "A full test run must pass first"} onClick={() => setOpen("accept")}>Prepare the acceptance</Button> : null}>
        {!active && <ul style={{ margin: "0 0 8px", paddingLeft: 18 }}>{acceptanceNeeds(r, h, cfg, false).map((n) => <li key={n}>{n}</li>)}</ul>}
        <Table<AcceptanceOut> size="small" rowKey="id" pagination={false} dataSource={h.acceptances} locale={{ emptyText: r.p6_required ? "Nothing is accepted. Real tags cannot be printed." : "Nothing is accepted." }} columns={[
          { title: "#", dataIndex: "id", width: 60 }, { title: "Accepted", render: (_, a) => `${when(a.accepted_at)}, test run #${a.test_run_id}` },
          { title: "Scope", render: (_, a) => (a.scope === "limited" ? "Limited" : "Full") }, { title: "Status", render: (_, a) => <Tag color={ACCEPTANCE[a.status].color}>{ACCEPTANCE[a.status].text}</Tag> },
          { title: "", width: 100, render: (_, a) => (a.status === "active" && accept ? <Button size="small" danger onClick={() => setDialog(withdraw("Stop real printing", "Real tags stop at once. Printing them again needs new TEST ONLY labels, a new full test run, and the owner's decisions.", `acceptances/${a.id}/revoke`, "The acceptance is withdrawn. Real printing is stopped."))}>Withdraw</Button> : null) },
        ]} />
      </Card>

      {(active?.pilot || h.verifications.length > 0 || h.acceptances.some((a) => a.pilot?.status === "ended")) && (
        <Card size="small" title={title(5, "Inspect the first 20 real labels (pilot)", active?.pilot?.status === "passed")}
          extra={accept && active?.pilot && active.pilot.status !== "passed" ? <Button size="small" type="primary" disabled={!active.pilot.requested} onClick={() => setOpen("pilot")}>Enter the inspection</Button> : null}>
          {active?.pilot && <div>{active.pilot.requested} of {active.pilot.limit} pilot labels are used.</div>}
          {h.acceptances.filter((a) => a.pilot?.status === "ended").map((a) => (
            <div key={`ended-${a.id}`}>Acceptance #{a.id}: the pilot ended. Its {a.pilot!.requested} used label{a.pilot!.requested === 1 ? "" : "s"} must not be released.</div>
          ))}
          {h.verifications.map((v) => (
            <div key={v.id}>{when(v.recorded_at)}: acceptance #{v.acceptance_id}, <Tag color={v.outcome === "passed" ? "green" : "red"}>{v.outcome === "passed" ? "Passed" : "Failed"}</Tag>
              {v.outcome === "failed" && `${v.results.filter((x) => x.result === "fail").map((x) => x.tag_number).join(", ")}. ${v.root_cause ?? ""}`}</div>
          ))}
        </Card>
      )}
      {h.revocations.length > 0 && (
        <Card size="small" style={{ marginTop: 12 }} title="Withdrawn records">
          {h.revocations.map((v) => <div key={v.id}>{when(v.revoked_at)}: {v.confirmation_id ? `confirmation #${v.confirmation_id}` : v.acceptance_id ? `acceptance #${v.acceptance_id}` : v.risk_acceptance_id ? `owner decision #${v.risk_acceptance_id}` : "record"}. {v.reason}</div>)}
        </Card>
      )}

      {dialog && <ActionDialog key={dialog.title} spec={dialog} authority={r.owner_authority} onClose={() => setDialog(null)} />}
      {open === "accept" && <AcceptanceForm readiness={r} history={h} config={cfg} userId={user.id} onClose={() => setOpen(null)} />}
      <Modal open={open === "run"} title="P6 test run" width={1080} footer={null} maskClosable={false} destroyOnClose onCancel={() => setOpen(null)}>
        {open === "run" && <P6RunForm userId={user.id} userName={user.full_name} readiness={r} config={cfg} ctx={runContext}
          onDone={(x) => { setOpen(null); if (x) message.info(`Test run #${x.id} is recorded: ${(OUTCOME[x.outcome]?.text ?? x.outcome).toLowerCase()}.`); }} />}
      </Modal>
      <Modal open={open === "pilot"} title="Pilot inspection" width={1000} footer={null} maskClosable={false} destroyOnClose onCancel={() => setOpen(null)}>
        {open === "pilot" && active?.pilot && <PilotInspection acceptanceId={active.id} limit={active.pilot.limit} unresolved={active.pilot.unresolved_requests} userId={user.id} userName={user.full_name} labels={labels}
          authority={r.owner_authority} onDone={(m) => { setOpen(null); if (m) message.info(m, 8); }} />}
      </Modal>
    </div>
  );
}
