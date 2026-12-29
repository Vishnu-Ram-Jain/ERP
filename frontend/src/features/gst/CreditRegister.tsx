/** GST → Registers → Input credit: every record whose GST may be claimed, where it stands, and the Admin's decisions. */
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, App, Button, DatePicker, Descriptions, Drawer, Form, Input, InputNumber, Modal, Select, Space, Spin, Table, Tag, Tooltip, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import type { DataColumn } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { dateCol, moneyCol, PagedTable, textCol, usePaged } from "@/features/reports/reportKit";
import { type CreditDetail, type CreditEntry, type CreditRow, fetchCredit, useConfirmMany, useCredit, useCreditDetail, useCreditStep, useMonthCredit } from "./creditApi";
import { actionsOf, BLOCK_CAUSES, CREDIT_STATE, HOLD_CAUSES, NEXT_STEP, partProblem, RESULT_2B, SOURCE_NAME, type TagText, type TaxParts } from "./creditRules";
import { ddmmyyyy } from "./gstRules";
import { day, money, RecordLink } from "./gstKit";
import { shortMonth } from "./returnRules";
import { EarlierPurchases } from "./UnpaidTab";

const muted = { fontSize: 12, color: "#64748b" };
export const TextTag = ({ of, more }: { of?: TagText; more?: string }) => (of ? <Tooltip title={of.help}><Tag color={of.color}>{of.label}{more}</Tag></Tooltip> : null);
const parts = (t: TaxParts) => (Number(t.igst) ? `IGST ${money(t.igst)}` : `CGST ${money(t.cgst)} + SGST ${money(t.sgst)}`);

const VIEWS = [
  { value: "", label: "All" }, { value: "ready", label: "Ready to confirm" }, { value: "waiting", label: "Waiting" }, { value: "decide", label: "To decide" },
  { value: "eligible", label: "Eligible, not claimed yet" }, { value: "claimed", label: "Claimed" }, { value: "blocked", label: "Blocked" },
  { value: "temporary", label: "Given back for now" }, { value: "permanent", label: "Given back for good" }, { value: "lost", label: "Can never be claimed" },
];

export function CreditRegister({ period }: { period: string }) {
  const [sp, setSp] = useSearchParams();
  const { can } = useAuth();
  const { message } = App.useApp();
  const paged = usePaged();
  const [every, setEvery] = useState(sp.get("all") === "1");
  const [earlier, setEarlier] = useState(false);
  const [state, setState] = useState(sp.get("state") ?? "");
  const [source, setSource] = useState(sp.get("source") ?? "");
  // More filters of a card of the Overview; the tag above the table removes them.
  const more = { supplier: sp.get("supplier") ?? "", place: sp.get("place") ?? "", result: sp.get("result") ?? "", claimed_in: (sp.get("claimed_in") ?? "").split(",").filter(Boolean) };
  const moreText = [more.supplier && `supplier “${more.supplier}”`, more.place && `state ${more.place}`, more.result && (more.result === "none" ? "not in a GSTR-2B" : `GSTR-2B: ${RESULT_2B[more.result]?.label}`),
    more.claimed_in.length > 0 && `claimed in ${more.claimed_in.map(shortMonth).join(", ")}`].filter(Boolean).join(" · ");
  const clearMore = () => setSp((prev) => { const n = new URLSearchParams(prev); ["supplier", "place", "result", "claimed_in", "state", "source", "all"].forEach((k) => n.delete(k)); return n; }, { replace: true });
  const open = Number(sp.get("credit")) || null;
  const setOpen = (id: number | null) => setSp((prev) => { const n = new URLSearchParams(prev); if (id) n.set("credit", String(id)); else n.delete("credit"); return n; }, { replace: true });
  const params = { ...(every ? {} : { period }), state: state || undefined, source: source || undefined,
    ...(moreText ? { supplier: more.supplier || undefined, place: more.place || undefined, result: more.result || undefined, claimed_in: more.claimed_in } : {}) };
  const { data, isFetching, error } = useCredit({ ...params, ...paged.params });
  const month = useMonthCredit(period).data;
  const many = useConfirmMany();
  const sure = (data?.items ?? []).filter((r) => r.state === "ready" && r.match_result !== "difference" && r.match_result !== "probable");
  const s = { sorter: true };
  const m = (key: "taxable" | "tax" | "pending" | "eligible" | "claimed" | "blocked", title: string) => moneyCol<CreditRow>(key, title, (r) => r[key], fmtMoney, s);
  const reset = () => paged.setQuery({ ...paged.query, page: 1 });
  const columns: DataColumn<CreditRow>[] = [
    { ...textCol<CreditRow>("ref", "Record", (r) => r.ref, s), alwaysVisible: true,
      render: (r) => <><a onClick={() => setOpen(r.id)}>{r.ref}</a><div style={muted}>{SOURCE_NAME[r.source]}{r.route === "reverse_charge" ? ", reverse charge" : ""}</div></> },
    dateCol<CreditRow>("entry_date", "Entered for", (r) => r.entry_date, ddmmyyyy, s),
    textCol<CreditRow>("supplier_name", "Supplier", (r) => r.supplier_name, s), textCol<CreditRow>("supplier_gstin", "GSTIN", (r) => r.supplier_gstin, s),
    { ...textCol<CreditRow>("doc_no", "Invoice", (r) => r.doc_no, s), render: (r) => <>{r.doc_no || "—"}<div style={muted}>{r.doc_date ? ddmmyyyy(r.doc_date) : ""}</div></> },
    m("taxable", "Taxable"), m("tax", "GST"), m("pending", "Pending"), m("eligible", "Eligible"), m("claimed", "Claimed"), m("blocked", "Blocked"),
    moneyCol<CreditRow>("temporary", "Given back", (r) => (Number(r.temporary) + Number(r.permanent)).toFixed(2), fmtMoney, s),
    { ...textCol<CreditRow>("match_result", "GSTR-2B", (r) => (r.route === "reverse_charge" ? "Not needed" : r.match_result ? RESULT_2B[r.match_result]?.label : "Not found"), s),
      render: (r) => (r.route === "reverse_charge" ? <span style={muted}>Not needed</span> : r.match_result ? <TextTag of={RESULT_2B[r.match_result]} more={r.match_period ? ` · ${shortMonth(r.match_period)}` : ""} />
        : <span style={muted}>Not found</span>) },
    { ...textCol<CreditRow>("state", "Next step", (r) => [NEXT_STEP[r.state].label, r.waiting_for].filter(Boolean).join(": "), s),
      render: (r) => <><TextTag of={NEXT_STEP[r.state]} />{r.waiting_for && <div style={{ ...muted, maxWidth: 260 }}>{r.waiting_for}</div>}</> },
  ];
  async function confirmAll() {
    try { message.success(`${await many.mutateAsync(sure.map((r) => r.id))} record(s) confirmed`); } catch (e) { message.error(errorMessage(e), 8); }
  }
  const t = data?.totals;
  return (
    <>
      {error ? <Alert type="error" showIcon message={errorMessage(error, "Could not load the register.")} style={{ marginBottom: 8 }} /> : null}
      {t && <SummaryStrip items={[{ label: "Records", value: data!.total }, { label: "GST", value: fmtMoney(t.tax) }, { label: "Pending", value: fmtMoney(t.pending) },
        { label: "Eligible", value: fmtMoney(t.eligible) }, { label: "Claimed", value: fmtMoney(t.claimed), tone: "emerald" }, { label: "Blocked", value: fmtMoney(t.blocked) },
        { label: "Given back for now", value: fmtMoney(t.temporary) }, { label: "Given back for good", value: fmtMoney(t.permanent) }]} />}
      {month && <Typography.Paragraph type="secondary" style={{ margin: "8px 0" }}>
        In the GSTR-3B of {shortMonth(period)}{month.planned ? " (not recorded yet)" : ""}: claimed {money(month.claimed.total)}, given back {money(month.reversed.total)}, claimed again {money(month.reclaimed.total)}, given back for good {money(month.lost.total)}.
      </Typography.Paragraph>}
      <Space wrap className="no-print" style={{ margin: "4px 0 12px" }}>
        <Select aria-label="Entries of" style={{ width: 210 }} value={every} onChange={(v) => { setEvery(v); reset(); }}
          options={[{ value: false, label: `Entries of ${shortMonth(period)}` }, { value: true, label: "Entries of every month" }]} />
        <Select aria-label="State" style={{ width: 210 }} value={state} onChange={(v) => { setState(v); reset(); }} options={VIEWS} />
        <Select aria-label="Source" style={{ width: 170 }} value={source} onChange={(v) => { setSource(v); reset(); }}
          options={[{ value: "", label: "Every source" }, ...Object.entries(SOURCE_NAME).filter(([k]) => k !== "note").map(([value, label]) => ({ value, label }))]} />
        {moreText && <Tag closable color="blue" onClose={(e) => { e.preventDefault(); clearMore(); reset(); }}>Only {moreText}</Tag>}
        {can("gst:itc") && <Tooltip title="Only records that agree with the GSTR-2B. A difference is confirmed one by one, with a reason.">
          <Button type="primary" disabled={!sure.length} loading={many.isPending} onClick={confirmAll}>Confirm all that agree on this page ({sure.length})</Button></Tooltip>}
        {can("gst:itc") && <Button onClick={() => setEarlier(true)}>Earlier purchases</Button>}
      </Space>
      <PagedTable<CreditRow> name="Input credit" rowKey="id" columns={columns} rows={data?.items ?? []} total={data?.total ?? 0} loading={isFetching} paged={paged}
        idOf={(r) => r.id} searchPlaceholder="Record, supplier, GSTIN or invoice…" fetchPage={(page, size) => fetchCredit({ ...params, ...paged.params, page, page_size: size })} />
      {open && <CreditDrawer id={open} onClose={() => setOpen(null)} />}
      {earlier && <EarlierPurchases onClose={() => setEarlier(false)} />}
    </>
  );
}

const linkOf = (r: CreditRow): [string, number | null] => (r.source === "purchase" ? ["purchase", r.source_id] : r.source === "silver" ? ["dealer_transaction", r.source_id] : ["", null]);

export function CreditDrawer({ id, onClose }: { id: number; onClose: () => void }) {
  const { data, error } = useCreditDetail(id);
  return (
    <Drawer open width={820} onClose={onClose} title={data ? `Input credit of ${data.row.ref}` : "Input credit"}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : !data ? <Spin /> : <CreditBody d={data} />}
    </Drawer>
  );
}

type Step = "confirm" | "take-back" | "block" | "give-up" | "unblock" | "reverse" | { end: CreditDetail["open_reasons"][number] };

function CreditBody({ d }: { d: CreditDetail }) {
  const { can } = useAuth();
  const [step, setStep] = useState<Step | null>(null);
  const r = d.row, may = actionsOf(d.states, d.filed, d.can_confirm.total, r.eligible);
  const [type, link] = linkOf(r);
  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <Space wrap><TextTag of={NEXT_STEP[r.state]} />{r.waiting_for && <span>{r.waiting_for}</span>}{r.status === "cancelled" && <Tag color="red">Entry cancelled</Tag>}</Space>
      <Descriptions size="small" bordered column={{ xs: 1, md: 2 }}>
        <Descriptions.Item label={SOURCE_NAME[r.source]}><RecordLink type={type} id={link}>{r.ref}</RecordLink>, {day(r.entry_date)}</Descriptions.Item>
        <Descriptions.Item label="Supplier">{r.supplier_name}{r.supplier_gstin && <div style={muted}>{r.supplier_gstin}</div>}</Descriptions.Item>
        <Descriptions.Item label="Invoice">{r.doc_no || "—"}{r.doc_date ? ` of ${day(r.doc_date)}` : ""}</Descriptions.Item>
        <Descriptions.Item label="Taxable + GST">{money(r.taxable)} + {money(r.tax)}<div style={muted}>{parts(d.recorded)}</div></Descriptions.Item>
        {r.liability_period && <Descriptions.Item label="Reverse charge tax">due in {shortMonth(r.liability_period)}, {r.discharged ? "paid with that return" : "return not recorded yet"}</Descriptions.Item>}
        {r.claim_limit && <Descriptions.Item label="Can be claimed until">{day(r.claim_limit)}</Descriptions.Item>}
      </Descriptions>
      <Table size="small" pagination={false} rowKey="k" title={() => <b>Where the GST stands</b>}
        dataSource={Object.keys(CREDIT_STATE).filter((k) => Number(d.states[k]?.total) || Number(d.filed[k]?.total)).map((k) => ({ k, now: d.states[k], filed: d.filed[k] }))}
        columns={[{ title: "State", render: (_v, x) => <TextTag of={CREDIT_STATE[x.k]} /> }, { title: "GST", align: "right", render: (_v, x) => <b>{money(x.now.total)}</b> },
          { title: "Parts", render: (_v, x) => <span style={muted}>{parts(x.now)}</span> },
          { title: <Tooltip title="What the returns already recorded contain">In recorded returns</Tooltip>, align: "right", render: (_v, x) => (["pending", "eligible", "blocked"].includes(x.k) ? "" : money(x.filed.total)) }]} />
      {d.line && <Alert type={d.needs_reason ? "warning" : "success"} showIcon message={<>GSTR-2B of {shortMonth(d.line.period)}: {d.line.doc_no} of {day(d.line.doc_date)}, {money(d.line.taxable)} + {money(d.line.tax)}
        {d.line.original_no && ` (amends ${d.line.original_no})`}</>}
        description={d.needs_reason ? `Differs from our record: ${Object.entries(d.differences).filter(([, v]) => Number(v)).map(([k, v]) => `${k === "diff_taxable" ? "taxable" : k.slice(5).toUpperCase()} ${Number(v) > 0 ? "+" : ""}${v}`).join(", ") || "number, date or GSTIN"}.` : undefined} />}
      {d.checks.length > 0 && <div><b>What is checked</b>{d.checks.map((c) => <div key={c.code} style={{ color: c.ok ? undefined : "#b91c1c" }}>{c.ok ? "✓" : "✗"} {c.text}</div>)}</div>}
      {d.open_reasons.map((x) => (
        <Alert key={x.entry_id} type="warning" showIcon message={`${x.cause_name}: ${money(x.amount.total)} cannot be claimed`} description={<>{x.reason}<div style={muted}>since {shortMonth(x.period)}</div></>}
          action={can("gst:itc") && <Button size="small" onClick={() => setStep({ end: x })}>The reason has ended</Button>} />))}
      {can("gst:itc") && <Space wrap>
        {may.confirm && <Button type="primary" onClick={() => setStep("confirm")}>Confirm {money(d.can_confirm.total)}</Button>}
        {may.takeBack && <Button onClick={() => setStep("take-back")}>Take the confirmation back</Button>}
        {may.reverse && <Button onClick={() => setStep("reverse")}>Give back for now</Button>}
        {may.block && <Button danger onClick={() => setStep("block")}>Never claimable</Button>}
        {may.giveUp && <Button danger onClick={() => setStep("give-up")}>Give up what was given back</Button>}
        {may.unblock && <Button onClick={() => setStep("unblock")}>Claimable after all</Button>}
      </Space>}
      <Table<CreditEntry> size="small" rowKey="id" title={() => <b>History</b>} pagination={d.entries.length > 20 ? { pageSize: 20 } : false} dataSource={[...d.entries].reverse()} scroll={{ x: true }} columns={[
        { title: "Date", render: (_v, e) => <>{day(e.created_at)}<div style={muted}>{e.created_by_name}</div></> },
        { title: "Step", render: (_v, e) => <>{e.cause_name}<div style={muted}>{e.kind === "reason" ? "reason recorded" : [e.from_state, e.to_state].map((k) => (k ? CREDIT_STATE[k]?.label ?? "Taken out" : "New")).join(" → ")}</div></> },
        { title: "GST", align: "right", render: (_v, e) => money(e.amount.total) }, { title: "Month", render: (_v, e) => shortMonth(e.period) },
        { title: "", render: (_v, e) => (e.status === "posted" ? null : <Tag color={e.status === "planned" ? "blue" : "default"}>{e.status === "planned" ? "Until the return is recorded" : "Withdrawn"}</Tag>) },
        { title: "Reason", dataIndex: "reason" }]} />
      {step && <StepForm d={d} step={step} onClose={() => setStep(null)} />}
    </Space>
  );
}

const STEPS: Record<string, { title: string; ok: string; help: string }> = {
  confirm: { title: "Confirm this GST as eligible", ok: "Confirm", help: "It is planned for the month below and claimed when that month's GSTR-3B is recorded. Until then it can be taken back." },
  "take-back": { title: "Take the confirmation back", ok: "Take back", help: "The GST is pending again." },
  block: { title: "This GST can never be claimed", ok: "Save", help: "What is not claimed yet is blocked. What is claimed is given back in the month below, for good." },
  "give-up": { title: "Give up GST that was given back", ok: "Save", help: "This part can never be claimed again." },
  unblock: { title: "Claimable after all", ok: "Save", help: "The GST is pending again and is checked like any other." },
  reverse: { title: "Give the credit back for now", ok: "Give back", help: "The same GST is never given back twice: a second reason only keeps it back until both have ended." },
  end: { title: "The reason has ended", ok: "Save", help: "What no other reason holds back is claimed again in the month below." },
};

function StepForm({ d, step, onClose }: { d: CreditDetail; step: Step; onClose: () => void }) {
  const { message } = App.useApp();
  const run = useCreditStep();
  const [form] = Form.useForm();
  const key = typeof step === "string" ? step : "end";
  const text = STEPS[key];
  const st = d.states, zero = { cgst: "0.00", sgst: "0.00", igst: "0.00", total: "0.00" };
  const add = (a: TaxParts, b: TaxParts) => ({ cgst: (Number(a.cgst) + Number(b.cgst)).toFixed(2), sgst: (Number(a.sgst) + Number(b.sgst)).toFixed(2), igst: (Number(a.igst) + Number(b.igst)).toFixed(2) });
  const most: TaxParts | null = key === "block" ? [st.pending, st.eligible, st.claimed].reduce<TaxParts>((a, b) => add(a, b ?? zero), zero) : key === "unblock" ? st.blocked
    : key === "give-up" ? st.temporarily_reversed : key === "reverse" ? add(st.claimed ?? zero, st.temporarily_reversed ?? zero) : null;
  const causes = key === "reverse" ? HOLD_CAUSES : key === "block" || key === "give-up" ? BLOCK_CAUSES : null;
  const inter = Number(d.recorded.igst) > 0;
  const needsReason = key !== "confirm" || d.needs_reason;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    const amount = most && (inter ? { cgst: "0", sgst: "0", igst: String(v.igst) } : { cgst: String(v.half), sgst: String(v.half), igst: "0" });
    const bad = amount && partProblem(amount, most);
    if (bad) { form.setFields([{ name: inter ? "igst" : "half", errors: [bad] }]); return; }
    const body = {
      ...(key === "take-back" ? {} : { period: v.month ? (v.month as Dayjs).format("YYYY-MM") : undefined }), ...(needsReason ? { reason: v.reason } : {}), ...(causes ? { cause: v.cause } : {}), ...(amount ? { amount } : {}),
      ...(key === "confirm" ? { amount: { cgst: d.can_confirm.cgst, sgst: d.can_confirm.sgst, igst: d.can_confirm.igst } } : {}),
      ...(key === "give-up" ? { given_back: true } : {}), ...(typeof step === "string" ? {} : { entry_id: step.end.entry_id }),
    };
    try {
      await run.mutateAsync({ id: d.row.id, what: key === "end" ? "end-reason" : key === "give-up" ? "block" : key, body });
      message.success("Saved");
      onClose();
    } catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={text.title} okText={text.ok} onOk={submit} onCancel={onClose} confirmLoading={run.isPending} okButtonProps={{ danger: key === "block" || key === "give-up" }}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message={text.help} />
      {key === "confirm" && <Typography.Paragraph>GST <b>{money(d.can_confirm.total)}</b> ({parts(d.can_confirm)}){d.needs_reason && ". The GSTR-2B differs from our record, so the lower amount is taken."}</Typography.Paragraph>}
      <Form form={form} layout="vertical" initialValues={{ half: most ? Number(most.cgst) : undefined, igst: most ? Number(most.igst) : undefined,
        month: key === "confirm" && d.row.claim_month ? dayjs(`${d.row.claim_month}-01`) : null }}>
        {causes && <Form.Item name="cause" label="Why" rules={[{ required: true, message: "Choose why" }]}><Select options={causes} /></Form.Item>}
        {most && <Form.Item name={inter ? "igst" : "half"} label={inter ? `IGST (at most ${money(most.igst)})` : `CGST and SGST, each (at most ${money(most.cgst)})`} rules={[{ required: true, message: "Enter the amount" }]}>
          <InputNumber min={0} precision={2} style={{ width: "100%" }} /></Form.Item>}
        {key !== "take-back" && <Form.Item name="month" label="Return of" extra="Empty: the first month whose return is not recorded yet."><DatePicker picker="month" format="MMM YYYY" style={{ width: "100%" }} /></Form.Item>}
        {needsReason && <Form.Item name="reason" label="Reason" rules={[{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }]}><Input.TextArea rows={2} maxLength={500} /></Form.Item>}
      </Form>
    </Modal>
  );
}
