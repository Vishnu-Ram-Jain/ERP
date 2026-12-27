/** GST → Returns: the GSTR-1 working paper and the complete GSTR-3B of a month. The accountant files on the portal. */
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, Tabs, Tag, Typography } from "antd";
import { DownloadOutlined } from "@ant-design/icons";
import { Table } from "@/components/SortableTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { saveFile } from "@/core/listExport";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { Section } from "@/features/reports/reportKit";
import { ddmmyyyy } from "./gstRules";
import { DocLink, FiguresText, figureColumns, figureExport, money, MonthPage, Provisional, useMonth } from "./gstKit";
import { Hsn, Series } from "./GstRegistersPage";
import { Gstr3bTab } from "./Gstr3bTab";
import { packWorkbook } from "./pack";
import { type Figures, isZero, monthName, shortMonth, taxOf } from "./returnRules";
import { type AmendmentRow, fetchPack, type Gstr1, type PlaceRow, type ReturnRow, type TableRow, useGstr1 } from "./returnsApi";

export function GstReturnsPage() {
  const month = useMonth();
  const [sp, setSp] = useSearchParams();
  return (
    <MonthPage title="GST Returns" month={month} extra={month.period && <PackButton period={month.period} />}>
      <Tabs activeKey={sp.get("tab") ?? "gstr1"} destroyInactiveTabPane
        onChange={(k) => setSp((prev) => { const n = new URLSearchParams(prev); n.set("tab", k); return n; }, { replace: true })}
        items={[{ key: "gstr1", label: "GSTR-1", children: <Gstr1Tab period={month.period!} /> },
          { key: "gstr3b", label: "GSTR-3B", children: <Gstr3bTab period={month.period!} /> }]} />
    </MonthPage>
  );
}

function PackButton({ period }: { period: string }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  if (!can("gst:export")) return null;
  return (
    <Button type="primary" icon={<DownloadOutlined />} loading={busy} onClick={async () => {
      setBusy(true);
      try {
        saveFile(packWorkbook(await fetchPack(period)), `GST_Accountant_Pack_${period}.xlsx`);
        message.success(`Accountant pack of ${monthName(period)} downloaded`);
      } catch (e) { message.error(errorMessage(e, "Could not make the pack.")); } finally { setBusy(false); }
    }}>Accountant pack</Button>
  );
}

const strip = (f: Figures) => [{ label: "Taxable value", value: fmtMoney(f.taxable) }, { label: "CGST", value: fmtMoney(f.cgst) },
  { label: "SGST", value: fmtMoney(f.sgst) }, { label: "IGST", value: fmtMoney(f.igst) }, { label: "GST", value: fmtMoney(taxOf(f)) }];

// ------------------------------------------------------------------ GSTR-1
function Gstr1Tab({ period }: { period: string }) {
  const { data, error } = useGstr1(period);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  if (!data) return null;
  const consumers = data.consumers;
  return (
    <>
      <Provisional text="Working paper for the accountant. Compare it with the portal before filing; the ERP files nothing." />
      <SummaryStrip title="What the portal should show" items={strip(data.total)} />
      {!isZero(data.amendments_total) && <Typography.Paragraph style={{ marginTop: 8 }}>
        Of this, <FiguresText f={data.documents} /> are this month's documents and <FiguresText f={data.amendments_total} /> corrects earlier months.
      </Typography.Paragraph>}
      <Section<TableRow> title="Tables" name={`GSTR-1 ${period} tables`} rows={data.tables} rowKey="table" note="Open a row to see its documents."
        columns={[{ title: "Table", dataIndex: "table", width: 80 }, { title: "What it holds", dataIndex: "title" },
          { title: "Documents", dataIndex: "documents", align: "right" }, ...figureColumns<TableRow>(),
          { title: "", render: (_v, r) => <TableDocuments data={data} table={r.table} /> }]}
        exportColumns={[{ key: "table", title: "Table", kind: "text", value: (r) => r.table }, { key: "title", title: "What it holds", kind: "text", value: (r) => r.title },
          { key: "documents", title: "Documents", kind: "int", value: (r) => r.documents }, ...figureExport<TableRow>()]} />
      <Section<PlaceRow> title="Table 7: consumers by State and rate, after their notes" name={`GSTR-1 ${period} consumers`} rows={consumers}
        rowKey={(r) => r.place_of_supply + r.supply + r.rate}
        columns={[{ title: "Place of supply", dataIndex: "place_of_supply" }, { title: "Tax type", render: (_v, r) => (r.supply === "inter" ? "IGST" : "CGST + SGST") },
          { title: "Rate", align: "right", render: (_v, r) => `${Number(r.rate)}%` }, ...figureColumns<PlaceRow>()]}
        exportColumns={[{ key: "place", title: "Place of supply", kind: "text", value: (r) => r.place_of_supply },
          { key: "type", title: "Tax type", kind: "text", value: (r) => (r.supply === "inter" ? "IGST" : "CGST + SGST") },
          { key: "rate", title: "Rate %", kind: "number", value: (r) => r.rate }, ...figureExport<PlaceRow>()]} />
      {data.amendments.length > 0 && <Amendments rows={data.amendments} period={period} />}
      <Typography.Title level={5} style={{ marginTop: 16 }}>Table 12: HSN summary</Typography.Title>
      <Hsn period={period} />
      <Typography.Title level={5} style={{ marginTop: 16 }}>Table 13: documents issued</Typography.Title>
      <Series period={period} />
      {data.no_effect.length > 0 && <Card size="small" title="Not in the return: issued too late to lower the GST" style={{ marginTop: 12 }}>
        <Documents rows={data.no_effect} /></Card>}
      <Typography.Paragraph type="secondary" style={{ marginTop: 12 }}>
        Table 11 (advances) is not filled: repair advances held over the month end are listed in Reconciliation. Tables 6, 14 and 15 are not used.
      </Typography.Paragraph>
    </>
  );
}

function TableDocuments({ data, table }: { data: Gstr1; table: string }) {
  const { modal } = App.useApp();
  const rows = data.rows.filter((r) => r.table === table);
  const changed = data.amendments.filter((r) => r.table === table);
  if (!rows.length && !changed.length) return null;
  return <Button size="small" className="no-print" onClick={() => modal.info({
    title: `Table ${table} · ${monthName(data.period)}`, width: 1000, icon: null, okText: "Close",
    content: rows.length ? <Documents rows={rows} /> : <AmendmentTable rows={changed} />,
  })}>Documents</Button>;
}

function Documents({ rows }: { rows: ReturnRow[] }) {
  return (
    <Table<ReturnRow> size="small" rowKey="id" dataSource={rows} scroll={{ x: true }} pagination={rows.length > 50 ? { pageSize: 50 } : false} columns={[
      { title: "Number", render: (_v, r) => <DocLink id={r.id} no={r.doc_no} /> }, { title: "Date", render: (_v, r) => ddmmyyyy(r.document_date) },
      { title: "Party", render: (_v, r) => <>{r.party_name}{r.party_gstin && <div style={{ fontSize: 12, color: "#64748b" }}>{r.party_gstin}</div>}</> },
      { title: "Original", dataIndex: "original" }, { title: "Place of supply", dataIndex: "place_of_supply" }, ...figureColumns<ReturnRow>(),
      { title: "Total", align: "right", render: (_v, r) => money(r.total) }]} />
  );
}

function AmendmentTable({ rows }: { rows: AmendmentRow[] }) {
  return (
    <Table<AmendmentRow> size="small" rowKey="correction_id" dataSource={rows} pagination={false} scroll={{ x: true }} columns={[
      { title: "Table", dataIndex: "table" }, { title: "Document", render: (_v, r) => <>{r.doc_no}<div style={{ fontSize: 12, color: "#64748b" }}>{shortMonth(r.period)}</div></> },
      { title: "Party", render: (_v, r) => <>{r.party_name}{r.party_gstin && <div style={{ fontSize: 12, color: "#64748b" }}>{r.party_gstin}</div>}</> },
      { title: "Filed", render: (_v, r) => <FiguresText f={r.filed} /> }, { title: "Right", render: (_v, r) => <FiguresText f={r.correct} /> },
      { title: "Adds to this return", render: (_v, r) => <FiguresText f={r} /> },
      { title: "", render: (_v, r) => (r.reported ? <Tag color="green">Reported</Tag> : <Tag color="orange">Planned</Tag>) }]} />
  );
}
const Amendments = ({ rows, period }: { rows: AmendmentRow[]; period: string }) => (
  <Card size="small" title={`Corrections of earlier months in the GSTR-1 of ${monthName(period)}`} style={{ marginTop: 12 }}><AmendmentTable rows={rows} /></Card>
);
