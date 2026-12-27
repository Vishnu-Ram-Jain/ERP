/** GST → Overview: the cards of the input credit and the return, then the running month and the last one, with their status, sales GST, open points and filing dates. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Col, Descriptions, Row, Space, Spin, Tag } from "antd";
import { useAuth } from "@/core/auth";
import { PageActions, ReportCard } from "@/features/reports/reportKit";
import { GstCards } from "./GstCards";
import { ExcludedModal, MissedInvoicesModal } from "./MissedInvoices";
import { MissingDetailsCard } from "./MissingDetails";
import { day, money, NotStarted, StatusTag } from "./gstKit";
import { FORM_NAME, monthName, taxOf } from "./returnRules";
import { MENU, type MonthDetail, type Overview, useGstMonths, useGstOverview } from "./returnsApi";

export function GstOverviewPage() {
  const { data, isLoading, error } = useGstOverview();
  const { data: all } = useGstMonths();
  const { can } = useAuth();
  const waiting = data?.starts_on && data.starts_on > data.today;
  return (
    <ReportCard title="GST Overview" error={error} noExport={!can("gst:export")}>
      {data && <RegisterNotes o={data} />}
      {isLoading ? <Spin /> : !data ? null : waiting ? <Alert type="info" showIcon message={`The GST register starts on ${day(data.starts_on)}`} />
        : !data.months.length ? <NotStarted /> : <>
          <Space className="no-print" style={{ marginBottom: 12 }}><PageActions queryKey={MENU} /></Space>
          <GstCards months={(all ?? []).map((m) => m.period)} />
          <Row gutter={[16, 16]}>{data.months.map((m) => <Col xs={24} lg={12} key={m.period}><MonthCard m={m} running={m.status === "open"} /></Col>)}</Row>
        </>}
      {data && <div className="no-print"><MissingDetailsCard missing={data.missing} /></div>}
    </ReportCard>
  );
}

/** The register is switched off, or bills have no invoice from the time it was. */
function RegisterNotes({ o }: { o: Overview }) {
  const [open, setOpen] = useState<"missed" | "excluded" | null>(null);
  const off = o.starts_on != null && o.starts_on <= o.today && !o.register_on, n = o.missed_invoices;
  return (<>
    {(off || n > 0) && <Alert className="no-print" type="warning" showIcon style={{ marginBottom: 12 }}
      message={off ? "The GST register is switched off" : `${n} bill${n === 1 ? " has" : "s have"} no GST invoice`}
      description={off ? `Bills print as usual, but the ERP keeps no GST copy of them. ${n ? `${n} bill${n === 1 ? "" : "s"} so far.` : ""}` : "Saved while the register was switched off. Their month cannot be reviewed before each has its invoice, or a written explanation."}
      action={<Space direction="vertical"><Button size="small" onClick={() => setOpen("missed")}>Show the bills</Button><Button size="small" type="link" onClick={() => setOpen("excluded")}>Everything left out</Button></Space>} />}
    {open === "missed" && <MissedInvoicesModal onClose={() => setOpen(null)} />}
    {open === "excluded" && <ExcludedModal onClose={() => setOpen(null)} />}
  </>);
}

function MonthCard({ m, running }: { m: MonthDetail; running: boolean }) {
  const differs = m.checks.filter((c) => c.state === "differs").length;
  const blocking = m.exceptions.filter((e) => e.type === "blocking").length;
  const accountant = m.exceptions.filter((e) => e.type === "statutory" && e.state !== "accountant_position").length;
  const to = (path: string) => `/gst/${path}${path.includes("?") ? "&" : "?"}month=${m.period}`;
  const filed = (form: string) => m.filings.find((f) => f.form === form);
  const due = (form: "GSTR1" | "GSTR3B", on: string) => {
    const f = filed(form);
    return f ? <><Tag color="green">Filed</Tag>{day(f.filed_on)}, {f.arn}</> : <>usually by&nbsp;<b>{day(on)}</b>&nbsp;{m.late === FORM_NAME[form] && <Tag color="red">Late</Tag>}</>;
  };
  return (
    <Card title={<Space>{monthName(m.period)}<StatusTag status={m.status} /></Space>} size="small"
      extra={<Space><Link to={to("registers")}>Registers</Link><Link to={to("returns")}>Returns</Link></Space>}>
      {m.late && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={`${m.late} is past its usual date and is not recorded here`} />}
      <Descriptions size="small" column={1} items={[
        { key: "v", label: "Sales value", children: <b>{money(m.total.taxable)}</b> },
        { key: "g", label: "Sales GST", children: <><b>{money(taxOf(m.total))}</b>&nbsp;<span style={{ color: "#64748b" }}>CGST {money(m.total.cgst)} · SGST {money(m.total.sgst)} · IGST {money(m.total.igst)}</span></> },
        { key: "d", label: "Documents issued", children: m.documents },
        { key: "1", label: "GSTR-1", children: due("GSTR1", m.gstr1_due) },
        { key: "3", label: "GSTR-3B", children: due("GSTR3B", m.gstr3b_due) },
        { key: "c", label: "Checks", children: <Link to={to("reconciliation?tab=checks")}>{differs ? <Tag color="red">{differs} do not agree</Tag> : <Tag color="green">All agree</Tag>}</Link> },
        { key: "p", label: "Open points", children: <Link to={to("reconciliation?tab=points")}>
          {blocking > 0 && <Tag color="red">{blocking} to put right</Tag>}{accountant > 0 && <Tag color="orange">{accountant} for the accountant</Tag>}
          {!blocking && !accountant && <Tag color="green">None</Tag>}</Link> },
        ...(running ? [] : [{ key: "n", label: "Next step", children: <Link to="/gst/periods">{m.status === "ended" ? "Review the month" : m.status === "reviewed" ? "Record GSTR-1 once it is filed"
          : m.status === "gstr1_filed" ? "Record GSTR-3B once it is filed" : "Nothing: the month is complete"}</Link> }]),
      ]} />
    </Card>
  );
}
