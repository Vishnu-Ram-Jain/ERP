import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, Badge, Button, Card, DatePicker, Descriptions, Form, Input, InputNumber, Select, Space, Tabs, Tag, Timeline, Typography } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import dayjs, { type Dayjs } from "dayjs";
import { BackButton } from "@/components/BackButton";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { PageLoading } from "@/components/PageLoading";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { EXPENSE_MODES } from "@/features/expenses/expenseRules";
import { InfoTip } from "@/features/gst/points";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useWaiting } from "@/features/transfers/api";
import { useHere } from "@/components/BranchSelect";
import { useOtherBranches } from "@/features/transfers/TransferListPage";
import { fetchCashTransfers, useCashNow, useCashTransfer, useCashTransfers, type CashStep, type CashTransfer, type CashTransferRow } from "./api";
import { amountRule, CashForm, REASON_RULE, rupees } from "./CashForm";
import { CALL_BACK, TAKE_BACK } from "@/features/transfers/transferRules";
import { CASH_EVENT, CASH_STATUS, cashActions } from "./cashRules";

function CashStatusTag({ t }: { t: CashTransferRow }) {
  return <Space size={4}><Tag color={CASH_STATUS[t.status].color} style={{ marginRight: 0 }}>{CASH_STATUS[t.status].text}</Tag>
    {t.late && <Tag color="red">{t.days} days</Tag>}</Space>;
}

interface SendValues { to_branch_id: number; amount: number; day: Dayjs; method: string; reference?: string; remark?: string }

function SendMoney({ onClose }: { onClose: () => void }) {
  const others = useOtherBranches();
  const navigate = useNavigate();
  const { data: now } = useCashNow();
  const [form] = Form.useForm<SendValues>();
  const cash = Form.useWatch("method", form) === "Cash";
  return (
    <CashForm<SendValues> title="Send money to another branch" okText="Send" form={form} done="Sent" onClose={onClose}
      onSaved={(t) => t.id && navigate(`/cash-transfers/${t.id}`)}
      initial={{ to_branch_id: others.length === 1 ? others[0].value : undefined, day: dayjs(), method: "Cash" }}
      save={(v) => ({ path: "/cash-transfers", body: { to_branch_id: v.to_branch_id, amount: rupees(v.amount), method: v.method,
        day: v.day.format("YYYY-MM-DD"), reference: v.reference ?? "", remark: v.remark ?? "" } })}>
      <Form.Item name="to_branch_id" label="To branch" rules={[{ required: true, message: "Choose the branch" }]}><Select options={others} /></Form.Item>
      <Form.Item name="method" label="How" rules={[{ required: true }]}><Select options={EXPENSE_MODES.map((m) => ({ value: m, label: m }))} /></Form.Item>
      <Form.Item name="amount" label="Amount" rules={[amountRule()]} extra={cash && now?.cash ? `In the drawer: ${fmtMoney(now.cash)}` : undefined}>
        <InputNumber min={0} precision={2} prefix="₹" style={{ width: "100%" }} />
      </Form.Item>
      <Form.Item name="day" label="Day" rules={[{ required: true, message: "Choose the day" }]}>
        <DatePicker format="DD-MM-YYYY" allowClear={false} disabledDate={(d) => d.isAfter(dayjs(), "day")} style={{ width: "100%" }} />
      </Form.Item>
      <Form.Item name="reference" label="Reference" rules={[{ required: !cash, whitespace: true, message: "Enter the reference of the payment" }]}><Input maxLength={60} /></Form.Item>
      <Form.Item name="remark" label="Note"><Input maxLength={500} placeholder="Who carries it" /></Form.Item>
    </CashForm>
  );
}

/** Cash Transfer: money between this branch and the others. */
export function CashTransferListPage() {
  const { can } = useAuth();
  const { data: waiting } = useWaiting();
  const [sending, setSending] = useState(false);
  const list = useListState<{ tab: "open" | "all" }>("cash-transfers", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE }, search: "", filters: { tab: "open" }, hidden: [], filtersOpen: false });
  const { tab } = list.filters, listQuery = { ...list.query, search: list.search };
  const { data, isFetching, error } = useCashTransfers(tab, listQuery);
  const amount = (key: string, title: string, value: (r: CashTransferRow) => string, sorter?: false): DataColumn<CashTransferRow> => ({
    key, title, align: "right", width: 130, sorter, render: (r) => (Number(value(r)) ? fmtMoney(value(r)) : "—"), excel: { kind: "money", value } });
  const columns: DataColumn<CashTransferRow>[] = [
    { key: "no", title: "Transfer", alwaysVisible: true, width: 160, render: (r) => <Link to={`/cash-transfers/${r.id}`}>{r.transfer_no}</Link>, exportValue: (r) => r.transfer_no },
    { key: "status", title: "Status", width: 170, render: (r) => <CashStatusTag t={r} />, exportValue: (r) => CASH_STATUS[r.status].text },
    { key: "day", title: "Sent on", width: 110, render: (r) => fmtDate(r.day), excel: { kind: "date", value: (r) => r.day } },
    { key: "from", title: "From", render: (r) => r.from_branch, exportValue: (r) => r.from_branch },
    { key: "to", title: "To", render: (r) => r.to_branch, exportValue: (r) => r.to_branch },
    amount("amount", "Amount", (r) => r.amount), amount("left", "On the way", (r) => r.left),
    amount("not_found", "Not found", (r) => r.difference, false),
    { key: "method", title: "How", render: (r) => r.method, exportValue: (r) => r.method },
    { key: "ref", title: "Reference", render: (r) => r.reference || "—", exportValue: (r) => r.reference },
    { key: "remark", title: "Note", sorter: false, defaultHidden: true, render: (r) => r.remark || "—", exportValue: (r) => r.remark },
  ];
  return (
    <div>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 8 }} wrap>
        <Typography.Title level={4} style={{ margin: 0 }}>
          Cash Transfer <InfoTip text="Sent cash leaves the drawer at once and is on the way until the other branch has counted it. Bank and UPI transfers never change a drawer." />
        </Typography.Title>
        {can("cash_transfer:send") && <GoldButton icon={<PlusOutlined />} onClick={() => setSending(true)}>Send Money</GoldButton>}
      </Space>
      {error && <Alert type="error" showIcon style={{ marginBottom: 8 }} message={errorMessage(error)} />}
      <Tabs activeKey={tab} onChange={(k) => list.applyFilters({ tab: k as "open" | "all" })} items={[
        { key: "open", label: <Badge size="small" offset={[10, 0]} count={waiting?.cash_to_receive} title="To receive">On the way</Badge> }, { key: "all", label: "All" }]} />
      <DataTable<CashTransferRow> rowKey="id" columns={columns} data={data?.items ?? []} loading={isFetching} total={data?.total ?? 0}
        query={list.query} onQueryChange={list.setQuery} search={list.search} onSearchChange={list.setSearch} searchPlaceholder="Transfer, reference or note"
        pageSizes={PAGE_SIZES} hiddenColumns={list.hidden} onHiddenColumnsChange={list.setHidden} exportName="cash-transfers" excel={{
          module: "Cash Transfers",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchCashTransfers(tab, { ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }} />
      {sending && <SendMoney onClose={() => setSending(false)} />}
    </div>
  );
}

const STEP: Record<CashStep, { title: string; ok: string; text: string; counts?: boolean; danger?: boolean }> = {
  receive: { title: "Receive the money", ok: "Receive", counts: true, text: "Enter what was counted. If it is less, the rest stays on the way." },
  return: { title: "Take the money back", ok: TAKE_BACK, counts: true, text: "Enter what came back and was counted here. Only this amount is in the drawer again." },
  "call-back": { title: "Call the money back?", ok: CALL_BACK, text: "The other branch can no longer receive it. It is in your drawer again only after you have counted it here." },
  difference: { title: "Close the rest as not found?", ok: "Close", danger: true,
    text: "What is still on the way is closed as a cash difference of the sending branch. If it is found later, this can be taken back." },
  found: { title: "Found again?", ok: "Found", text: "The money is on the way again until a branch has counted it." },
};

function StepForm({ t, step, onClose }: { t: CashTransfer; step: CashStep; onClose: () => void }) {
  const s = STEP[step];
  return (
    <CashForm<{ amount?: number; reason?: string }> title={s.title} okText={s.ok} danger={s.danger} focus={s.counts ? "amount" : "reason"} onClose={onClose}
      save={(v) => ({ path: `/cash-transfers/${t.id}/${step}`, body: { version: t.version, ...(s.counts ? { amount: rupees(v.amount) } : { reason: v.reason }) } })}>
      <Typography.Paragraph>{s.text}</Typography.Paragraph>
      {s.counts ? <Form.Item name="amount" label="Counted" rules={[amountRule()]} extra={`On the way: ${fmtMoney(t.left)}`}>
        <InputNumber min={0} max={Number(t.left)} precision={2} prefix="₹" style={{ width: "100%" }} />
      </Form.Item> : <Form.Item name="reason" label="Reason" rules={[REASON_RULE]}><Input maxLength={500} /></Form.Item>}
    </CashForm>
  );
}

/** One transfer, what happened to it, and what the person may do next. */
export function CashTransferViewPage() {
  const { data: t, error } = useCashTransfer(Number(useParams().id));
  const { can } = useAuth();
  const here = useHere();
  const [step, setStep] = useState<CashStep>();
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!t) return <PageLoading />;
  const may = cashActions(t, here, can);
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
        <Space align="center" wrap><BackButton fallback="/cash-transfers" /><Typography.Title level={4} style={{ margin: 0 }}>{t.transfer_no}</Typography.Title><CashStatusTag t={t} /></Space>
        <Space wrap>
          {may.found && <Button onClick={() => setStep("found")}>Found again</Button>}
          {may.difference && <Button danger onClick={() => setStep("difference")}>Not found</Button>}
          {may.call_back && <Button onClick={() => setStep("call-back")}>{CALL_BACK}</Button>}
          {may.take_back && <GoldButton onClick={() => setStep("return")}>{TAKE_BACK}</GoldButton>}
          {may.receive && <GoldButton onClick={() => setStep("receive")}>Receive</GoldButton>}
        </Space>
      </Space>
      <Card size="small"><Descriptions size="small" column={{ xs: 1, sm: 2, lg: 4 }} items={[
        { key: "f", label: "From", children: t.from_branch }, { key: "t", label: "To", children: t.to_branch }, { key: "d", label: "Sent on", children: fmtDate(t.day) },
        { key: "a", label: "Amount", children: <b>{fmtMoney(t.amount)}</b> }, { key: "m", label: "How", children: t.method },
        ...([["Received", t.received], ["Taken back", t.returned], ["Not found", t.difference], ["On the way", t.left]] as const)
          .filter(([, v]) => Number(v)).map(([label, v]) => ({ key: label, label, children: fmtMoney(v) })),
        ...(t.reference ? [{ key: "r", label: "Reference", children: t.reference }] : []), ...(t.remark ? [{ key: "n", label: "Note", children: t.remark }] : []),
      ]} /></Card>
      <Card size="small" title="What happened"><Timeline style={{ marginTop: 8 }} items={t.events.map((e) => ({
        color: e.kind === "difference" ? "red" : "green",
        children: <span style={{ textDecoration: e.reversed ? "line-through" : undefined }}><b>{CASH_EVENT[e.kind]}</b> {fmtMoney(e.amount)}
          {e.reason && <div>{e.reason}</div>}
          <div style={{ color: "#64748b", fontSize: 12 }}>{dayjs(e.created_at).format("DD-MM-YYYY HH:mm")} · {e.by} · {e.branch}</div></span>,
      }))} /></Card>
      {step && <StepForm t={t} step={step} onClose={() => setStep(undefined)} />}
    </Space>
  );
}
