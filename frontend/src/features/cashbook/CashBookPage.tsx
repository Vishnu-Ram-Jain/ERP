import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Col, DatePicker, Form, Input, InputNumber, Row, Select, Space, Table, Tag, Tooltip, Typography } from "antd";
import dayjs, { type Dayjs } from "dayjs";
import { GoldButton } from "@/components/GoldButton";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useAuth } from "@/core/auth";
import { InfoTip } from "@/features/gst/points";
import { PeriodBar, ReportCard, useRange } from "@/features/reports/reportKit";
import { DOC_LINK } from "@/features/reports/docLinks";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useCashBook, useCashDay, type CashBook, type CashCount, type CashDay, type CashEntry, type CashMove } from "./api";
import { amountRule, CashForm, REASON_RULE, rupees } from "./CashForm";
import { COUNT_STATE, countDifference, differenceText, ENTRY_KINDS, ENTRY_LABEL, type EntryKind } from "./cashRules";

const GREY = { color: "#64748b", fontSize: 12 };
const money = (v: string) => (Number(v) ? <span style={{ whiteSpace: "nowrap", color: Number(v) < 0 ? "#cf1322" : undefined }}>{fmtMoney(v)}</span> : "—");
const when = (at: string) => dayjs(at).format("DD-MM-YYYY HH:mm");
type Open = { what: "opening" | "entry" | "count" } | { what: "accept"; count: CashCount } | { what: "reverse"; entry: CashEntry };

// ------------------------------------------------------------------ the forms
function OpeningForm({ b, onClose }: { b: CashBook; onClose: () => void }) {
  const again = b.opening_day !== null;
  return (
    <CashForm<{ day: Dayjs; amount: number; reason?: string }> title={again ? "Correct the opening cash" : `Opening cash of ${b.branch}`} onClose={onClose}
      initial={{ day: dayjs(b.opening_day ?? undefined), amount: again ? Number(b.opening_amount) : undefined }}
      save={(v) => ({ path: "/cash-book/opening", body: { day: v.day.format("YYYY-MM-DD"), amount: rupees(v.amount), reason: v.reason ?? "" } })}>
      <Form.Item name="day" label="Day" rules={[{ required: true, message: "Choose the day" }]}
        tooltip="The Cash Book starts on this day. Every payment from this day on is counted.">
        <DatePicker format="DD-MM-YYYY" allowClear={false} disabledDate={(d) => d.isAfter(dayjs(), "day")} style={{ width: "100%" }} />
      </Form.Item>
      <Form.Item name="amount" label="Cash in the drawer that morning, before the first payment" rules={[amountRule(true)]}>
        <InputNumber min={0} precision={2} prefix="₹" style={{ width: "100%" }} />
      </Form.Item>
      {again && <Form.Item name="reason" label="Reason for the correction" rules={[REASON_RULE]}><Input maxLength={500} /></Form.Item>}
    </CashForm>
  );
}

function EntryForm({ b, onClose }: { b: CashBook; onClose: () => void }) {
  return (
    <CashForm<{ kind: EntryKind; day: Dayjs; amount: number; reference?: string; reason?: string }> title="Bank or owner's money" onClose={onClose}
      initial={{ day: dayjs() }} save={(v) => ({ path: "/cash-book/entries", body: {
        kind: v.kind, day: v.day.format("YYYY-MM-DD"), amount: rupees(v.amount), reference: v.reference ?? "", reason: v.reason ?? "" } })}>
      <Form.Item name="kind" label="What happened" rules={[{ required: true, message: "Choose one" }]}><Select options={ENTRY_KINDS} /></Form.Item>
      <Form.Item name="amount" label="Amount" rules={[amountRule()]}><InputNumber min={0} precision={2} prefix="₹" style={{ width: "100%" }} /></Form.Item>
      <Form.Item name="day" label="Day" rules={[{ required: true, message: "Choose the day" }]}>
        <DatePicker format="DD-MM-YYYY" allowClear={false} style={{ width: "100%" }}
          disabledDate={(d) => d.isAfter(dayjs(), "day") || d.isBefore(dayjs(b.opening_day), "day")} />
      </Form.Item>
      <Form.Item name="reference" label="Reference"><Input maxLength={60} placeholder="Slip or cheque number" /></Form.Item>
      <Form.Item name="reason" label="Note"><Input maxLength={500} /></Form.Item>
    </CashForm>
  );
}

function CountForm({ b, onClose }: { b: CashBook; onClose: () => void }) {
  const [form] = Form.useForm<{ counted: number; reason?: string }>();
  const difference = countDifference(Form.useWatch("counted", form), b.cash);
  return (
    <CashForm title="Count the drawer" form={form} focus="counted" onClose={onClose}
      save={(v: { counted: number; reason?: string }) => ({ path: "/cash-book/counts", body: { counted: rupees(v.counted), reason: v.reason ?? "" } })}>
      <Typography.Paragraph>The ERP shows <b>{fmtMoney(b.cash ?? 0)}</b> now.</Typography.Paragraph>
      <Form.Item name="counted" label="Counted" rules={[amountRule(true)]}><InputNumber min={0} precision={2} prefix="₹" style={{ width: "100%" }} /></Form.Item>
      {difference !== null && <Alert style={{ marginBottom: 16 }} type={difference ? "warning" : "success"} showIcon message={differenceText(difference, fmtMoney)} />}
      {Boolean(difference) && <Form.Item name="reason" label="Reason" rules={[REASON_RULE]}><Input maxLength={500} placeholder="What could it be?" /></Form.Item>}
    </CashForm>
  );
}

function AcceptForm({ count, onClose }: { count: CashCount; onClose: () => void }) {
  const difference = count.difference_now ?? count.difference;
  return (
    <CashForm<{ reason: string }> title="Accept the difference?" okText="Accept" onClose={onClose}
      save={(v) => ({ path: `/cash-book/counts/${count.id}/accept`, body: { difference, reason: v.reason } })}>
      <Typography.Paragraph>
        {fmtMoney(count.counted)} was counted on {fmtDate(count.day)}, {differenceText(difference, fmtMoney)}. The balance is corrected once, to what was
        counted. This is not a gain or loss in Profit &amp; Loss.
      </Typography.Paragraph>
      <Form.Item name="reason" label="Reason" rules={[REASON_RULE]}><Input maxLength={500} /></Form.Item>
    </CashForm>
  );
}

function ReverseForm({ entry, onClose }: { entry: CashEntry; onClose: () => void }) {
  return (
    <CashForm<{ reason: string }> title="Take this entry back?" okText="Take back" danger onClose={onClose}
      save={(v) => ({ path: `/cash-book/entries/${entry.id}/reverse`, body: { reason: v.reason } })}>
      <Typography.Paragraph>{ENTRY_LABEL[entry.kind]}, {fmtMoney(entry.amount)}, {fmtDate(entry.day)}. Both entries stay in the Cash Book.</Typography.Paragraph>
      <Form.Item name="reason" label="Reason" rules={[REASON_RULE]}><Input maxLength={500} /></Form.Item>
    </CashForm>
  );
}

// ------------------------------------------------------------------ one day
function DayRows({ day }: { day: string }) {
  const { data, isLoading } = useCashDay(day);
  const document = (r: CashMove) => (r.doc_id && DOC_LINK[r.source] && r.source !== "expense" ? <Link to={DOC_LINK[r.source](r.doc_id)}>{r.doc_no}</Link> : r.doc_no);
  return (
    <Table<CashMove> size="small" rowKey="key" loading={isLoading} dataSource={(data ?? []).filter((r) => r.mode === "Cash")} pagination={false} scroll={{ x: true }}
      columns={[
        { title: "Transaction", render: (_, r) => <>{r.txn_type}{r.hidden && <Tooltip title="You may not open these records, so only the amount is shown."><Tag style={{ marginLeft: 6 }}>Amount only</Tag></Tooltip>}</> },
        { title: "Document", render: (_, r) => document(r) }, { title: "Party or note", render: (_, r) => r.party },
        { title: "In", align: "right", render: (_, r) => money(r.money_in) }, { title: "Out", align: "right", render: (_, r) => money(r.money_out) },
        { title: "Entered by", render: (_, r) => r.user },
      ]} />
  );
}

// ------------------------------------------------------------------ the page
/** The cash drawer of the branch of this tab. */
export function CashBookPage() {
  const { can } = useAuth();
  const [range, setRange, ok] = useRange("thisMonth");
  const { data: b, error, isFetching } = useCashBook(range, ok);
  const [open, setOpen] = useState<Open>();
  const close = () => setOpen(undefined);
  const mayCount = can("cash_book:count"), maySettle = can("cash_book:settle");
  const started = Boolean(b?.opening_day);
  const last = b?.counts[0];
  const t = b?.totals;
  const seen = (rows: { title: string; key: keyof CashDay }[]) => rows.filter((c) => c.key !== "transfers" || b?.several_branches);

  return (
    <ReportCard title={b?.several_branches ? `Cash Book: ${b.branch}` : "Cash Book"} error={error}>
      <PeriodBar range={range} onChange={setRange} />
      {b && <Space direction="vertical" size={12} style={{ width: "100%" }}>
        {!started && <Alert type="info" showIcon message="No opening cash" description="There is no cash balance until the opening cash of this branch is entered once."
          action={maySettle && <GoldButton onClick={() => setOpen({ what: "opening" })}>Enter opening cash</GoldButton>} />}
        {b.below_zero && <Alert type="warning" showIcon message={`Cash is below zero: ${fmtMoney(b.cash ?? 0)}`}
          description="More went out than came in. Look for a missing receipt, bank withdrawal or owner's money, or a wrong payment mode." />}
        {last?.state === "open" && <Alert type="warning" showIcon
          message={`Count of ${fmtDate(last.day)}: ${differenceText(last.difference_now ?? last.difference, fmtMoney)}`}
          description={last.count_again ? "Entries of that day changed after the count. Count the drawer again."
            : last.difference_now !== null ? `Entries were added for that day after the count. The ERP now shows ${fmtMoney(last.expected_now ?? 0)}.` : last.reason}
          action={!last.count_again && maySettle && <Button size="small" onClick={() => setOpen({ what: "accept", count: last })}>Accept</Button>} />}
        {started && <Space wrap className="no-print">
          {mayCount && <GoldButton onClick={() => setOpen({ what: "count" })}>Count the drawer</GoldButton>}
          {mayCount && <Button onClick={() => setOpen({ what: "entry" })}>Bank or owner&apos;s money</Button>}
          {maySettle && <Button type="text" onClick={() => setOpen({ what: "opening" })}>Correct the opening cash</Button>}
        </Space>}
        {started && <SummaryStrip items={[
          { label: "Now", value: fmtMoney(b.cash ?? 0), tone: "gold" },
          ...(t ? [{ label: "At the start", value: fmtMoney(t.opening) }, { label: "Received", value: fmtMoney(t.received), tone: "emerald" as const },
            { label: "Paid", value: fmtMoney(t.paid) }, ...(b.several_branches ? [{ label: "Other branches", value: fmtMoney(t.transfers) }] : []),
            { label: "Bank", value: fmtMoney(t.bank) }, { label: "Owner", value: fmtMoney(t.owner) },
            ...(Number(t.difference) ? [{ label: "Differences", value: fmtMoney(t.difference) }] : []), { label: "At the end", value: fmtMoney(t.closing), tone: "gold" as const }] : []),
        ]} />}
        {started && <Table<CashDay> size="small" rowKey="day" loading={isFetching} dataSource={b.days} scroll={{ x: true }}
          pagination={b.days.length > 31 ? { pageSize: 31 } : false} locale={{ emptyText: "No cash moved in this period." }}
          expandable={{ expandedRowRender: (d) => <DayRows day={d.day} /> }}
          columns={[
            { title: "Day", render: (_, d) => <span style={{ whiteSpace: "nowrap" }}>{fmtDate(d.day)}</span> },
            ...seen([{ title: "At the start", key: "opening" }, { title: "Received", key: "received" }, { title: "Paid", key: "paid" },
              { title: "Other branches", key: "transfers" }, { title: "Bank", key: "bank" }, { title: "Owner", key: "owner" }, { title: "Differences", key: "difference" }])
              .map((c) => ({ title: c.title, align: "right" as const, render: (_: unknown, d: CashDay) => money(d[c.key] as string) })),
            { title: "At the end", align: "right", render: (_, d) => <b style={{ whiteSpace: "nowrap" }}>{fmtMoney(d.closing)}</b> },
            { title: "", render: (_, d) => d.count_id && <Tag color="green">Counted</Tag> },
          ]} />}
        <Row gutter={[12, 12]}>
          {b.counts.length > 0 && <Col xs={24} xl={12}><Card size="small" title={<>Counts <InfoTip text="A count is kept as it was. Only the newest one can be accepted, and it corrects the balance once." /></>}>
            <Table<CashCount> size="small" rowKey="id" dataSource={b.counts} pagination={b.counts.length > 10 ? { pageSize: 10 } : false} scroll={{ x: true }} columns={[
              { title: "Day", render: (_, c) => <><span style={{ whiteSpace: "nowrap" }}>{fmtDate(c.day)}</span><div style={GREY}>{c.by}, {dayjs(c.created_at).format("HH:mm")}</div></> },
              { title: "Expected", align: "right", render: (_, c) => money(c.expected) }, { title: "Counted", align: "right", render: (_, c) => fmtMoney(c.counted) },
              { title: "Difference", align: "right", render: (_, c) => money(c.difference) },
              { title: "Status", render: (_, c) => <><Tooltip title={COUNT_STATE[c.state].tip}><Tag color={COUNT_STATE[c.state].color}>{COUNT_STATE[c.state].text}</Tag></Tooltip>
                {c.reason && <div style={GREY}>{c.reason}</div>}
                {c.expected_now !== null && <div style={GREY}>Entries added after the count, expected now {fmtMoney(c.expected_now)}</div>}</> },
            ]} /></Card></Col>}
          {b.entries.length > 0 && <Col xs={24} xl={12}><Card size="small" title="Opening, bank, owner and corrections">
            <Table<CashEntry> size="small" rowKey="id" dataSource={b.entries} pagination={b.entries.length > 10 ? { pageSize: 10 } : false} scroll={{ x: true }} columns={[
              { title: "Day", render: (_, e) => <span style={{ whiteSpace: "nowrap" }}>{fmtDate(e.day)}</span> },
              { title: "Entry", render: (_, e) => <><span style={{ textDecoration: e.is_reversed ? "line-through" : undefined }}>{ENTRY_LABEL[e.kind]}</span>
                {e.reverses_id && <Tag style={{ marginLeft: 6 }}>Taken back</Tag>}
                <div style={GREY}>{[e.reference, e.reason, `${e.by}, ${when(e.created_at)}`].filter(Boolean).join(" · ")}</div></> },
              { title: "Amount", align: "right", render: (_, e) => money(e.amount) },
              { title: "", render: (_, e) => e.can_reverse && (e.kind === "count_difference" ? mayCount && maySettle : mayCount)
                && <Button size="small" className="no-print" onClick={() => setOpen({ what: "reverse", entry: e })}>Take back</Button> },
            ]} /></Card></Col>}
          {b.other_modes.length > 0 && <Col xs={24} xl={12}><Card size="small" title={<>Not in the drawer <InfoTip text="UPI, card, bank and cheque payments of this branch in the period. They never change the cash balance." /></>}>
            <Table size="small" rowKey="mode" dataSource={b.other_modes} pagination={false} scroll={{ x: true }} columns={[
              { title: "Mode", dataIndex: "mode" }, { title: "In", align: "right", render: (_, m) => money(m.money_in) },
              { title: "Out", align: "right", render: (_, m) => money(m.money_out) }, { title: "Net", align: "right", render: (_, m) => <b>{fmtMoney(m.net)}</b> },
            ]} /></Card></Col>}
        </Row>
        {Number(b.never_found) !== 0 && <Alert type="info" showIcon message={`Sent to other branches and never found: ${fmtMoney(b.never_found)}`} />}
      </Space>}
      {b && open?.what === "opening" && <OpeningForm b={b} onClose={close} />}
      {b && open?.what === "entry" && <EntryForm b={b} onClose={close} />}
      {b && open?.what === "count" && <CountForm b={b} onClose={close} />}
      {open?.what === "accept" && <AcceptForm count={open.count} onClose={close} />}
      {open?.what === "reverse" && <ReverseForm entry={open.entry} onClose={close} />}
    </ReportCard>
  );
}
