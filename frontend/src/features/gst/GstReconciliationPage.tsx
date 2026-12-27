/** GST → Reconciliation: the ten checks, what is still open in a month, and the comparison with the portal. */
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, Button, Space, Tabs, Tag, Tooltip, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { ExcelButton, PdfButton } from "@/features/reports/reportKit";
import { money, MonthPage, useMonth } from "./gstKit";
import { Gstr2bTab } from "./Gstr2bTab";
import { holdsUp } from "./gstr3bRules";
import { NoteForm, PointState, PointText } from "./points";
import { CreditLedgerTab, SupplierFilingTab, UnpaidTab } from "./UnpaidTab";
import { CHECK_STATE, monthName, POINT_STATE, POINT_TYPE } from "./returnRules";
import { type Check, type MonthDetail, type OpenPoint, useGstMonth } from "./returnsApi";

const muted = { fontSize: 12, color: "#64748b" };

export function GstReconciliationPage() {
  const month = useMonth();
  const [sp, setSp] = useSearchParams();
  const { data, error } = useGstMonth(month.period);
  const open = (data?.exceptions ?? []).filter(holdsUp).length;
  return (
    <MonthPage title="GST Reconciliation" month={month}>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      <Tabs activeKey={sp.get("tab") ?? "checks"} destroyInactiveTabPane
        onChange={(k) => setSp((prev) => { const n = new URLSearchParams(prev); n.set("tab", k); return n; }, { replace: true })}
        items={[
          { key: "checks", label: "Checks", children: data && <Checks data={data} /> },
          { key: "points", label: `Exceptions${open ? ` (${open})` : ""}`, children: data && <Exceptions key={data.period} data={data} /> },
          { key: "gstr2b", label: "GSTR-2B", children: data && <Gstr2bTab key={data.period} period={data.period} /> },
          { key: "unpaid", label: "Unpaid after 180 days", children: data && <UnpaidTab key={data.period} period={data.period} /> },
          { key: "supplier-filing", label: "Suppliers' returns", children: <SupplierFilingTab /> },
          { key: "credit-ledger", label: "Credit Ledger", children: <CreditLedgerTab /> },
        ]} />
    </MonthPage>
  );
}

// ------------------------------------------------------------------ checks
function Checks({ data }: { data: MonthDetail }) {
  const bad = data.checks.filter((c) => c.state === "differs").length;
  return (
    <>
      <Alert showIcon type={bad ? "error" : "success"} style={{ marginBottom: 12 }}
        message={bad ? `${bad} check(s) of ${monthName(data.period)} do not agree` : `Every check of ${monthName(data.period)} agrees`} />
      <Space className="no-print" style={{ marginBottom: 8 }}>
        <ExcelButton<Check> name={`GST checks ${data.period}`} rows={data.checks} columns={CHECK_EXPORT} />
        <PdfButton<Check> name="Checks" rows={data.checks} columns={CHECK_EXPORT} />
      </Space>
      <Table<Check> size="small" rowKey="no" dataSource={data.checks} pagination={false} scroll={{ x: true }} columns={[
        { title: "#", dataIndex: "no", width: 40 },
        { title: "Check", render: (_v, c) => <><b>{c.title}</b><div style={muted}>{c.rule}</div></> },
        { title: "Figures", render: (_v, c) => (c.left == null ? "" : <div style={{ fontSize: 12 }}>{c.left_label}: <b>{money(c.left)}</b><br />{c.right_label}: <b>{money(c.right)}</b></div>) },
        { title: "Result", render: (_v, c) => <><Tag color={CHECK_STATE[c.state].color}>{CHECK_STATE[c.state].label}</Tag>
          {c.problems.map((x) => <div key={x} style={{ fontSize: 12, color: "#b91c1c" }}>{x}</div>)}</> },
      ]} />
      <Typography.Paragraph type="secondary" style={{ marginTop: 12 }}>
        The Sales report shows bills as they are today; a filed return shows them as they were filed. The difference is every credit note,
        debit note and added invoice issued later for bills of that month.
      </Typography.Paragraph>
    </>
  );
}
const CHECK_EXPORT = [
  { key: "no", title: "Check", kind: "int" as const, value: (c: Check) => c.no }, { key: "title", title: "Title", kind: "text" as const, value: (c: Check) => c.title },
  { key: "rule", title: "Rule", kind: "text" as const, value: (c: Check) => c.rule }, { key: "state", title: "Result", kind: "text" as const, value: (c: Check) => CHECK_STATE[c.state].label },
  { key: "left", title: "Left", kind: "money" as const, value: (c: Check) => c.left }, { key: "right", title: "Right", kind: "money" as const, value: (c: Check) => c.right },
  { key: "problems", title: "Details", kind: "text" as const, value: (c: Check) => c.problems.join("; ") },
];

// ------------------------------------------------------------------ open points
const POINT_EXPORT = [
  { key: "type", title: "Type", kind: "text" as const, value: (e: OpenPoint) => POINT_TYPE[e.type].label }, { key: "title", title: "Point", kind: "text" as const, value: (e: OpenPoint) => e.title },
  { key: "text", title: "Details", kind: "text" as const, value: (e: OpenPoint) => e.text }, { key: "ref", title: "Reference", kind: "text" as const, value: (e: OpenPoint) => e.ref },
  { key: "amount", title: "Amount", kind: "money" as const, value: (e: OpenPoint) => e.amount }, { key: "month", title: "Month", kind: "text" as const, value: (e: OpenPoint) => e.period },
  { key: "state", title: "State", kind: "text" as const, value: (e: OpenPoint) => (e.type === "information" && !e.note ? "" : POINT_STATE[e.state].label) }, { key: "note", title: "Reason", kind: "text" as const, value: (e: OpenPoint) => e.note },
];

function Exceptions({ data }: { data: MonthDetail }) {
  const { can } = useAuth();
  const [picked, setPicked] = useState<string[]>([]);
  const [writing, setWriting] = useState(false);
  const count = (t: OpenPoint["type"]) => data.exceptions.filter((e) => e.type === t && (t !== "to_explain" || e.state === "open")).length;
  const may = can("gst:close") && data.exceptions.some((e) => e.type === "to_explain");
  return (
    <>
      <SummaryStrip items={(["blocking", "to_explain", "information"] as const).map((t) => ({ label: POINT_TYPE[t].label, value: count(t) }))} />
      <Space className="no-print" style={{ margin: "12px 0" }}>
        {may && <Button type="primary" disabled={!picked.length} onClick={() => setWriting(true)}>Write a reason{picked.length ? ` (${picked.length})` : ""}</Button>}
        <ExcelButton<OpenPoint> name={`GST exceptions ${data.period}`} rows={data.exceptions} columns={POINT_EXPORT} />
        <PdfButton<OpenPoint> name="Exceptions" rows={data.exceptions} columns={POINT_EXPORT} />
      </Space>
      <Table<OpenPoint> size="small" rowKey="key" dataSource={data.exceptions} scroll={{ x: true }} pagination={data.exceptions.length > 50 ? { pageSize: 50 } : false}
        locale={{ emptyText: "Nothing is open in this month." }}
        rowSelection={may ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]), getCheckboxProps: (e) => ({ disabled: e.type !== "to_explain" }) } : undefined}
        columns={[
          { title: "Type", render: (_v, e) => <Tooltip title={POINT_TYPE[e.type].help}><Tag color={POINT_TYPE[e.type].color}>{POINT_TYPE[e.type].label}</Tag></Tooltip> },
          { title: "What", render: (_v, e) => <PointText point={e} /> },
          { title: "Amount", align: "right", render: (_v, e) => (e.amount == null ? "" : money(e.amount)) },
          { title: "Your reason", render: (_v, e) => <PointState point={e} /> },
        ]} />
      {writing && <NoteForm period={data.period} points={data.exceptions.filter((e) => picked.includes(e.key))} onClose={(done) => { setWriting(false); if (done) setPicked([]); }} />}
    </>
  );
}
