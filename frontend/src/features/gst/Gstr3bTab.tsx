/** GST → Returns → GSTR-3B: what the ERP works out, what the portal shows and what was filed; the credit that pays the tax, the
 *  balances of the portal, the payments, and every point that keeps the return from being ready. */
import { type ReactNode, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Button, Card, DatePicker, Form, Input, InputNumber, Modal, Select, Space, Table, Tag, Tooltip, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { newIdempotencyKey } from "@/features/inventory/api";
import { Section } from "@/features/reports/reportKit";
import { MONEY_MODES } from "@/features/sales/saleRules";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { day, money } from "./gstKit";
import { NoteForm } from "./GstReconciliationPage";
import { HEAD_NAME, HEADS, type Heads, headsTotal, holdsUp, interestOf, lateFeeSteps, type Line3b, sameHeads, WAY_LIST, WAYS } from "./gstr3bRules";
import { monthName, POINT_STATE, POINT_TYPE } from "./returnRules";
import { type BridgeLine, type CreditLine, type GstPayment, type Gstr3b, type Ledger, type MissedInterest, type MissingItem, type OpenPoint, type PlaceRow, useCancelGstPayment, useGstPayments, useGstr3b, usePayGst, useSetBalance } from "./returnsApi";

const muted = { fontSize: 12, color: "#64748b" };
const headColumns = <T extends object>(of: (r: T) => Heads | null | undefined) => HEADS.map((h) => ({
  title: HEAD_NAME[h], key: h, align: "right" as const, render: (_v: unknown, r: T) => { const x = of(r); return x ? money(x[h]) : ""; },
}));
const headExport = <T extends object>(who: string, of: (r: T) => Heads | null | undefined) => HEADS.map((h) => ({
  key: who + h, title: [who, HEAD_NAME[h]].filter(Boolean).join(" "), kind: "money" as const, value: (r: T) => of(r)?.[h] ?? null,
}));

export function Gstr3bTab({ period }: { period: string }) {
  const { data, error } = useGstr3b(period);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!data) return null;
  const f = data.filed;
  const open = data.points.filter(holdsUp).length;
  return (
    <>
      <Alert showIcon style={{ marginBottom: 12 }} type={data.state === "provisional" ? "warning" : "success"} message={data.heading}
        description={data.state === "filed" ? `ARN ${data.arn}, filed on ${day(data.filed_on)}. Nothing here changes any more.`
          : data.state === "ready" ? "The accountant can file it on the portal. Then the Admin records it in Periods."
            : `${open} point${open === 1 ? "" : "s"} below keep${open === 1 ? "s" : ""} it from being ready.`} />
      <SummaryStrip items={[{ label: "GST on sales", value: fmtMoney(headsTotal(f?.outward ?? data.outward)) },
        ...(data.complete ? [{ label: "Paid with credit", value: fmtMoney(WAY_LIST.reduce((t, w) => t + Number((f?.use ?? data.use)[w]), 0).toFixed(2)) },
          { label: "Reverse charge, in cash", value: fmtMoney(headsTotal(f?.reverse ?? data.cash_reverse)) }] : []),
        ...(data.complete && !f ? [{ label: "Tax in cash", value: fmtMoney((Number(headsTotal(data.cash)) + Number(headsTotal(data.cash_reverse))).toFixed(2)) },
          { label: "Interest and late fee", value: data.interest_known && data.late_fee_known ? fmtMoney((Number(headsTotal(interestOf(data))) + Number(headsTotal(data.late_fee))).toFixed(2)) : "Not known yet" },
          { label: "To pay in all", value: fmtMoney(data.total_cash) }] : [])]} />
      {!data.complete && <Alert type="info" showIcon style={{ marginTop: 12 }} message="This return was recorded before the ERP worked out the input credit. Only its sales part is kept here." />}
      {data.points.length > 0 && <Points data={data} />}
      {data.complete && <Lines data={data} />}
      {data.complete && <Payment data={data} />}
      {data.missed_sales.length > 0 && <Missed rows={data.missed_sales} period={period} paid={data.state === "filed" || Boolean(data.tax_paid_on)} />}
      {data.late_fee_work && <Card size="small" title="How the late fee is worked out" style={{ marginTop: 12 }}>{lateFeeSteps(data.late_fee_work, fmtMoney).map((x) => <div key={x}>{x}</div>)}</Card>}
      {data.complete && <Balances data={data} />}
      <Payments period={period} />
      {(data.credit?.bridge.length ?? 0) > 0 && <Section<BridgeLine> title="Why 4(A)(5) is not the figure of the GSTR-2B" name={`GSTR-3B ${period} GSTR-2B differences`}
        rows={data.credit!.bridge.map((x, i) => ({ ...x, key: i }))} rowKey="key" note="A line without a decision keeps the return from being ready."
        columns={[{ title: "Reason", render: (_v, r) => <>{r.text} {r.open && <Tag color="red">To decide</Tag>}</> }, { title: "Supplier", dataIndex: "supplier_name" }, { title: "Invoice", dataIndex: "doc_no" }, ...headColumns<BridgeLine>((r) => r)]}
        exportColumns={[{ key: "text", title: "Reason", kind: "text", value: (r) => r.text }, { key: "s", title: "Supplier", kind: "text", value: (r) => r.supplier_name },
          { key: "no", title: "Invoice", kind: "text", value: (r) => r.doc_no }, ...headExport<BridgeLine>("", (r) => r)]} />}
      {data.other_states.length > 0 && <Section<PlaceRow> title="3.2 Consumers of other States" name={`GSTR-3B ${period} other States`} rows={data.other_states} rowKey="place_of_supply"
        columns={[{ title: "Place of supply", dataIndex: "place_of_supply" }, { title: "Taxable", align: "right", render: (_v, r) => money(r.taxable) }, { title: "IGST", align: "right", render: (_v, r) => money(r.igst) }]}
        exportColumns={[{ key: "place", title: "Place of supply", kind: "text", value: (r) => r.place_of_supply }, { key: "taxable", title: "Taxable", kind: "money", value: (r) => r.taxable }, { key: "igst", title: "IGST", kind: "money", value: (r) => r.igst }]} />}
      <LookAt rows={data.missing.filter((x) => x.count)} />
    </>
  );
}

function LookAt({ rows }: { rows: MissingItem[] }) {
  if (!rows.length) return null;
  return (
    <Card size="small" title="Not part of this return, but worth a look" style={{ marginTop: 12 }}>
      <Table<MissingItem> size="small" rowKey="code" pagination={false} dataSource={rows} columns={[{ title: "Item", dataIndex: "text" }, { title: "Count", align: "right", dataIndex: "count" },
        { title: "Value", align: "right", render: (_v, r) => money(r.value) }, { title: "GST", align: "right", render: (_v, r) => money(r.tax) }]} />
    </Card>
  );
}

// ------------------------------------------------------------------ open points
const OPENS: Record<string, (p: OpenPoint) => string> = {
  itc_document: (p) => `/gst/registers?month=${p.period}&tab=input-credit&all=1&credit=${p.open_id}`, gstr2b: (p) => `/gst/reconciliation?month=${p.period}&tab=gstr2b`,
};
function Points({ data }: { data: Gstr3b }) {
  const { can } = useAuth();
  const [picked, setPicked] = useState<string[]>([]);
  const [writing, setWriting] = useState(false);
  const may = can("gst:close") && data.state !== "filed";
  const explainable = data.points.filter((p) => p.type === "to_explain");
  return (
    <Card size="small" title="Open points of this return" style={{ marginTop: 12 }}
      extra={may && explainable.length > 0 && <Button size="small" disabled={!picked.length} onClick={() => setWriting(true)}>Explain{picked.length ? ` (${picked.length})` : ""}</Button>}>
      <Table<OpenPoint> size="small" rowKey="key" dataSource={data.points} scroll={{ x: true }} pagination={data.points.length > 20 ? { pageSize: 20 } : false}
        rowSelection={may && explainable.length > 0 ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]), getCheckboxProps: (p) => ({ disabled: p.type !== "to_explain" }) } : undefined}
        columns={[{ title: "Type", render: (_v, p) => <Tooltip title={p.type === "blocking" ? "The return cannot be ready before this is done. A note does not settle it." : POINT_TYPE[p.type].help}><Tag color={POINT_TYPE[p.type].color}>{POINT_TYPE[p.type].label}</Tag></Tooltip> },
          { title: "Point", render: (_v, p) => <><b>{p.title}</b><div style={{ fontSize: 12 }}>{p.text}</div></> },
          { title: "", render: (_v, p) => (OPENS[p.open_type] && data.state !== "filed" ? <Link to={OPENS[p.open_type](p)}>Open</Link> : null) },
          { title: "State", render: (_v, p) => (p.type === "blocking" && !p.note ? null : <><Tag color={POINT_STATE[p.state].color}>{POINT_STATE[p.state].label}</Tag>{p.note && <div style={{ fontSize: 12, maxWidth: 320 }}>{p.note}</div>}</>) }]} />
      {writing && <NoteForm period={data.period} points={data.points.filter((p) => picked.includes(p.key))} onClose={(done) => { setWriting(false); if (done) setPicked([]); }} />}
    </Card>
  );
}

// ------------------------------------------------------------------ the three figures
function Lines({ data }: { data: Gstr3b }) {
  const { modal } = App.useApp();
  const filed = data.state === "filed";
  const shown = (r: Line3b, x: Line3b["portal"]) => x && <span style={{ color: sameHeads(x, r.calculated) ? undefined : "#b45309" }}>{fmtMoney(headsTotal(x))}</span>;
  function details(r: Line3b) {
    const rows: CreditLine[] = r.table === "3.1d" ? (data.credit?.liabilities ?? []).map((x) => ({ ...x, table: "3.1d", kind: "", text: "Reverse charge", doc_no: "" }))
      : (data.credit?.rows ?? []).filter((x) => x.table === r.table);
    if (!rows.length) return null;
    return <Button size="small" className="no-print" onClick={() => modal.info({ title: `${r.title} · ${monthName(data.period)}`, width: 1000, icon: null, okText: "Close",
      content: <Table<CreditLine> size="small" rowKey={(x) => `${x.kind}${x.document_id}${x.doc_no}`} dataSource={rows} scroll={{ x: true }} pagination={rows.length > 50 ? { pageSize: 50 } : false}
        columns={[{ title: "Why", dataIndex: "text" }, { title: "Record", dataIndex: "ref" }, { title: "Supplier", dataIndex: "supplier_name" }, { title: "Invoice", dataIndex: "doc_no" }, ...headColumns<CreditLine>((x) => x)]} /> })}>Details</Button>;
  }
  return (
    <Section<Line3b> title="Tables" name={`GSTR-3B ${data.period} tables`} rows={data.lines} rowKey="table"
      note="4(B) and 4(D) are written above zero, as the return shows them. The portal's figures come from the recorded GSTR-1 and the uploaded GSTR-2B. An amount in orange differs from the calculation."
      columns={[{ title: "Table", render: (_v, r) => <b>{r.title}</b> }, { title: "Taxable", align: "right", render: (_v, r) => (r.table.startsWith("3.") ? money(r.calculated.taxable) : "") },
        ...headColumns<Line3b>((r) => r.calculated), { title: "Calculated GST", align: "right", render: (_v, r) => <b>{fmtMoney(headsTotal(r.calculated))}</b> },
        { title: "Portal", align: "right", render: (_v, r) => shown(r, r.portal) }, ...(filed ? [{ title: "Filed", align: "right" as const, render: (_v: unknown, r: Line3b) => shown(r, r.filed) }] : []),
        { title: "", render: (_v, r) => details(r) }]}
      exportColumns={[{ key: "t", title: "Table", kind: "text", value: (r) => r.title }, { key: "v", title: "Taxable", kind: "money", value: (r) => r.calculated.taxable }, ...headExport<Line3b>("Calculated", (r) => r.calculated),
        ...headExport<Line3b>("Portal", (r) => r.portal), ...headExport<Line3b>("Filed", (r) => r.filed)]} />
  );
}

function Payment({ data }: { data: Gstr3b }) {
  const use = data.filed?.use ?? data.use;
  const opening = data.ledgers.find((x) => x.ledger === "credit")!;
  const paidWith = (credit: string): Heads => Object.fromEntries(HEADS.map((h) => [h, WAY_LIST.filter((w) => WAYS[w][0] === credit && WAYS[w][1] === h).reduce((t, w) => t + Number(use[w]), 0).toFixed(2)])) as unknown as Heads;
  type R = { key: string; name: ReactNode; h: Heads; strong?: boolean };
  const rows: R[] = [
    { key: "o", name: <>Credit at the start{!opening.known && <> <Tag color="orange">Not entered</Tag></>}</>, h: opening.opening }, { key: "a", name: "Credit that can be used", h: data.available },
    { key: "d", name: <>Tax that credit may pay{Number(headsTotal(data.added)) > 0 && <div style={muted}>With {fmtMoney(headsTotal(data.added))} given back above the credit there was</div>}</>, h: data.due },
    ...HEADS.map((h) => ({ key: h, name: `Paid with ${HEAD_NAME[h]} credit`, h: paidWith(h) })),
    ...(data.filed ? [] : [{ key: "c", name: "Left to pay in cash", h: data.cash, strong: true }, { key: "r", name: "Reverse charge, always in cash", h: data.cash_reverse, strong: true },
      { key: "i", name: "Interest", h: interestOf(data) },
      { key: "l", name: "Late fee", h: data.late_fee }, { key: "p", name: "Still missing in the cash ledger (tax)", h: data.to_pay, strong: true }]),
  ];
  return (
    <Card size="small" title={data.filed ? "Credit used, as filed" : "How the tax is paid (proposal)"} style={{ marginTop: 12 }}>
      <Table<R> size="small" rowKey="key" pagination={false} dataSource={rows} scroll={{ x: true }} columns={[{ title: "", render: (_v, r) => (r.strong ? <b>{r.name}</b> : r.name) }, ...headColumns<R>((r) => r.h),
        { title: "Total", align: "right", render: (_v, r) => <b>{fmtMoney(headsTotal(r.h))}</b> }]} />
      <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>IGST credit is used up first. CGST credit never pays SGST, and SGST credit never pays CGST. The proposal needs the least cash; the accountant may split IGST credit in another way.</Typography.Paragraph>
    </Card>
  );
}

function Missed({ rows, period, paid }: { rows: MissedInterest[]; period: string; paid: boolean }) {
  return (
    <Section<MissedInterest> title="Interest on missed sales" name={`GSTR-3B ${period} missed sales interest`} rows={rows} rowKey="document_id"
      note={`On the whole GST of the sale, also when credit pays it: GST × rate × days ÷ 365, from the day after the due date to the day the tax is paid. It is part of table 5.1.${paid ? "" : " The payment day is not entered yet: the likely day of filing stands in for it."}`}
      columns={[{ title: "Invoice", render: (_v, r) => <Link to={`/sales/${r.sale_id}`}>{r.doc_no}</Link> }, { title: "Sold on", render: (_v, r) => day(r.sold_on) },
        { title: "Belongs to", render: (_v, r) => monthName(r.period) }, { title: "GST was due on", render: (_v, r) => day(r.due_on) }, { title: paid ? "Tax paid on" : "Worked out to", render: (_v, r) => day(r.paid_on) },
        { title: "Days late", align: "right", dataIndex: "days" }, { title: "Rate", align: "right", render: (_v, r) => `${Number(r.rate)}% a year` },
        { title: "GST of the sale", align: "right", render: (_v, r) => money(headsTotal(r.tax)) }, { title: "Interest", align: "right", render: (_v, r) => <b>{money(headsTotal(r.interest))}</b> }]}
      exportColumns={[{ key: "no", title: "Invoice", kind: "text", value: (r) => r.doc_no }, { key: "sold", title: "Sold on", kind: "date", value: (r) => r.sold_on }, { key: "due", title: "GST was due on", kind: "date", value: (r) => r.due_on },
        { key: "paid", title: paid ? "Tax paid on" : "Worked out to", kind: "date", value: (r) => r.paid_on }, { key: "days", title: "Days late", kind: "int", value: (r) => r.days }, { key: "rate", title: "Rate %", kind: "number", value: (r) => r.rate },
        { key: "tax", title: "GST of the sale", kind: "money", value: (r) => headsTotal(r.tax) }, { key: "i", title: "Interest", kind: "money", value: (r) => headsTotal(r.interest) }]} />
  );
}

// ------------------------------------------------------------------ balances of the portal
const LEDGER_HELP: Record<Ledger["ledger"], string> = {
  credit: "Electronic Credit Ledger", cash: "Electronic Cash Ledger, only its tax columns", reclaim: "Electronic Credit Reversal and Re-claimed Statement", reverse_charge: "RCM Liability / ITC Statement",
};
function Balances({ data }: { data: Gstr3b }) {
  const { can } = useAuth();
  const [editing, setEditing] = useState<{ ledger: Ledger; kind: "opening" | "closing" } | null>(null);
  const cell = (l: Ledger, kind: "opening" | "closing") => {
    const typed = kind === "opening" ? l.typed_opening : l.typed_closing;
    const calculated = kind === "opening" ? l.previous : l.closing;
    return <>{typed ? <b>{fmtMoney(headsTotal(typed))}</b> : <span style={muted}>Not entered</span>}
      {calculated && <div style={{ ...muted, color: typed && !sameHeads(typed, calculated) ? "#b45309" : muted.color }}>{kind === "opening" ? "Month before ended with" : "Calculated"} {fmtMoney(headsTotal(calculated))}</div>}
      {can("gst:close") && !(kind === "opening" && data.state === "filed") && <a className="no-print" onClick={() => setEditing({ ledger: l, kind })}>{typed ? "Change" : "Enter"}</a>}</>;
  };
  return (
    <Card size="small" title="Balances on the portal" style={{ marginTop: 12 }}>
      <Table<Ledger> size="small" rowKey="ledger" pagination={false} dataSource={data.ledgers} scroll={{ x: true }} columns={[
        { title: "Statement", render: (_v, l) => <><b>{l.name}</b><div style={muted}>{LEDGER_HELP[l.ledger]}</div></> }, { title: "At the start of the month", render: (_v, l) => cell(l, "opening") },
        { title: "After this return", render: (_v, l) => cell(l, "closing") }]} />
      <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>Copy the figures from the portal. A starting balance is never counted as new credit or as a payment.</Typography.Paragraph>
      {editing && <BalanceForm period={data.period} {...editing} onClose={() => setEditing(null)} />}
    </Card>
  );
}

function AmountFields({ negative }: { negative?: boolean }) {
  return <Space wrap align="start">{HEADS.map((h) => <Form.Item key={h} name={h} label={HEAD_NAME[h]} rules={[{ required: true, message: "Enter the amount" }]}><InputNumber style={{ width: 130 }} precision={2} stringMode min={negative ? undefined : "0"} /></Form.Item>)}</Space>;
}

function BalanceForm({ period, ledger, kind, onClose }: { period: string; ledger: Ledger; kind: "opening" | "closing"; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSetBalance();
  const [form] = Form.useForm();
  const typed = kind === "opening" ? ledger.typed_opening : ledger.typed_closing;
  async function submit() {
    const v = await form.validateFields().catch(() => null);
    if (!v) return;
    try { await save.mutateAsync({ period, body: { ledger: ledger.ledger, kind, igst: v.igst, cgst: v.cgst, sgst: v.sgst, version: typed?.version ?? 0, reason: v.reason ?? "" } }); message.success("Balance saved"); onClose(); }
    catch (e) { message.error(errorMessage(e), 8); }
  }
  return (
    <Modal open title={`${ledger.name}: ${kind === "opening" ? `start of ${monthName(period)}` : `after the return of ${monthName(period)}`}`} okText="Save" onOk={submit} onCancel={onClose} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" initialValues={typed ?? { igst: "0.00", cgst: "0.00", sgst: "0.00" }}>
        <AmountFields negative={ledger.ledger === "reverse_charge"} />
        {typed && <Form.Item name="reason" label="Why the figure changes" initialValue="" rules={[{ required: true, whitespace: true, min: 5, message: "At least 5 characters" }]}><Input maxLength={500} /></Form.Item>}
      </Form>
    </Modal>
  );
}

// ------------------------------------------------------------------ GST payments
function Payments({ period }: { period: string }) {
  const { can } = useAuth();
  const { message, modal } = App.useApp();
  const { data } = useGstPayments(period);
  const cancel = useCancelGstPayment();
  const [adding, setAdding] = useState(false);
  const may = can("gst:close");
  function ask(p: GstPayment) {
    let reason = "";
    modal.confirm({ title: `Cancel the payment ${p.reference}?`, okText: "Cancel the payment", cancelText: "Keep it",
      content: <Input aria-label="Reason" placeholder="Reason (at least 5 characters)" maxLength={500} onChange={(e) => { reason = e.target.value; }} />,
      onOk: async () => {
        if (reason.trim().length < 5) { message.error("Enter the reason (at least 5 characters)."); throw new Error("reason"); }
        try { await cancel.mutateAsync({ id: p.id, reason }); message.success("Payment cancelled"); } catch (e) { message.error(errorMessage(e)); throw e; }
      } });
  }
  const m = (title: string, of: (p: GstPayment) => string) => ({ title, align: "right" as const, render: (_v: unknown, p: GstPayment) => money(of(p)) });
  return (
    <Card size="small" title={`GST paid for ${monthName(period)}`} style={{ marginTop: 12 }} extra={may && <Button size="small" onClick={() => setAdding(true)}>Enter a payment</Button>}>
      <Table<GstPayment> size="small" rowKey="id" pagination={false} dataSource={data ?? []} scroll={{ x: true }} locale={{ emptyText: "No payment is entered for this month." }} columns={[
        { title: "Paid on", render: (_v, p) => day(p.paid_on) }, { title: "Challan", render: (_v, p) => <>{p.reference}<div style={muted}>{p.mode}</div></> }, m("IGST", (p) => p.igst), m("CGST", (p) => p.cgst), m("SGST", (p) => p.sgst),
        m("Interest", (p) => p.interest), m("Late fee", (p) => p.late_fee), { title: "Total", align: "right", render: (_v, p) => <b>{money(p.total)}</b> },
        { title: "", render: (_v, p) => (p.status === "cancelled" ? <Tooltip title={p.cancel_reason}><Tag>Cancelled</Tag></Tooltip> : may && <Button size="small" className="no-print" onClick={() => ask(p)}>Cancel</Button>) }]} />
      <Typography.Paragraph type="secondary" style={{ margin: "8px 0 0" }}>Only money that really left the shop. It is in the Day Book as “GST paid”. Using a balance that is already on the portal is not a payment.</Typography.Paragraph>
      {adding && <PaymentForm period={period} onClose={() => setAdding(false)} />}
    </Card>
  );
}

function PaymentForm({ period, onClose }: { period: string; onClose: () => void }) {
  const { message } = App.useApp();
  const pay = usePayGst();
  const [key, setKey] = useState(newIdempotencyKey);
  const [form] = Form.useForm();
  const v = Form.useWatch([], form) as Record<string, string | null> | undefined;
  const total = ["igst", "cgst", "sgst", "interest", "late_fee"].reduce((t, k) => t + Math.round(Number(v?.[k] ?? 0) * 100), 0) / 100;
  async function submit() {
    const x = await form.validateFields().catch(() => null);
    if (!x) return;
    try {
      await pay.mutateAsync({ key, body: { period, paid_on: (x.paid_on as Dayjs).format("YYYY-MM-DD"), mode: x.mode, reference: x.reference.trim(), igst: x.igst, cgst: x.cgst, sgst: x.sgst, interest: x.interest, late_fee: x.late_fee } });
      message.success("Payment saved");
      onClose();
    } catch (e) {
      if ((e as { response?: unknown }).response) setKey(newIdempotencyKey());   // answered: a new request; no answer: the same one again
      message.error(errorMessage(e), 8);
    }
  }
  return (
    <Modal open title={`GST paid for ${monthName(period)}`} okText={`Save ${fmtMoney(total.toFixed(2))}`} okButtonProps={{ disabled: total <= 0 }} onOk={submit} onCancel={onClose} confirmLoading={pay.isPending}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }} message="Enter what the challan shows, after it was paid. The ERP pays nothing." />
      <Form form={form} layout="vertical" initialValues={{ igst: "0.00", cgst: "0.00", sgst: "0.00", interest: "0.00", late_fee: "0.00", mode: "Bank Transfer" }}>
        <Space wrap align="start">
          <Form.Item name="paid_on" label="Paid on" rules={[{ required: true, message: "Choose the day" }]}><DatePicker format="DD-MM-YYYY" disabledDate={(d) => d.isAfter(dayjs(), "day") || d.format("YYYY-MM") < period} /></Form.Item>
          <Form.Item name="mode" label="Paid by" rules={[{ required: true }]}><Select style={{ width: 150 }} options={MONEY_MODES.map((x) => ({ value: x, label: x }))} /></Form.Item>
          <Form.Item name="reference" label="Challan number" rules={[{ required: true, whitespace: true, min: 3, message: "Enter the number of the challan" }]}><Input maxLength={100} /></Form.Item>
        </Space>
        <AmountFields />
        <Space wrap>{([["interest", "Interest"], ["late_fee", "Late fee"]] as const).map(([k, label]) => <Form.Item key={k} name={k} label={label} rules={[{ required: true, message: "Enter the amount" }]}><InputNumber style={{ width: 130 }} precision={2} stringMode min="0" /></Form.Item>)}</Space>
      </Form>
    </Modal>
  );
}
