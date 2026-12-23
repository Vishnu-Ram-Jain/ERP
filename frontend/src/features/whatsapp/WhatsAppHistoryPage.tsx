/**
 * Sales → WhatsApp History (D15, whatsapp_history:read): every send attempt by the day it was requested, paged and
 * sorted on the server; the bill, the number, who sent it, the result and the exact PDF sent (or "PDF expired").
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import { App, Button, Tag } from "antd";
import { DownloadOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { type DataColumn } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { PagedTable, PeriodBar, ReportCard, dateCol, textCol, usePaged, useRange } from "@/features/reports/reportKit";
import { Pick } from "@/features/reports/ReportsPages";
import { type Attempt, type HistoryList, downloadSentPdf, useWhatsAppHistory, useWhatsAppStatus, whatsAppHistory } from "./api";
import { KIND_LABEL, STATUS, fmtTime, statusLabel } from "./sendRules";

const timeCol = (key: string, title: string, get: (r: Attempt) => string | null) =>
  dateCol<Attempt>(key, title, get, fmtTime, { width: 165, excel: { kind: "datetime", value: (r) => get(r) ?? null } });

const FILTERS = [
  { value: "in_progress", label: "In progress" }, { value: "accepted", label: "Accepted" }, { value: "sent", label: "Sent" },
  { value: "delivered", label: "Delivered" }, { value: "read", label: "Read" }, { value: "failed", label: "Failed" },
  { value: "uncertain", label: "Not confirmed" },
];

function PdfCell({ a }: { a: Attempt }) {
  const { message } = App.useApp();
  const [busy, setBusy] = useState(false);
  if (!a.document) return <>—</>;
  if (!a.document.file_available) return <Tag>PDF expired</Tag>;
  return (
    <Button size="small" icon={<DownloadOutlined />} loading={busy} onClick={async () => {
      setBusy(true);
      try { await downloadSentPdf(a); } catch (e) { message.error(e instanceof Error && !("isAxiosError" in e) ? e.message : errorMessage(e)); }
      finally { setBusy(false); }
    }}>PDF{a.document.is_revised ? " (revised)" : ""}</Button>
  );
}

export function WhatsAppHistoryPage() {
  const { can } = useAuth();
  const { data: wa } = useWhatsAppStatus();
  const [range, setRange, ok] = useRange();
  const [status, setStatus] = useState<string | undefined>();
  const paged = usePaged();
  const params = { ...range, status, ...paged.params };
  const { data, isFetching, error } = useWhatsAppHistory(params, ok);
  const delivery = !!wa?.delivery_status;
  const columns: DataColumn<Attempt>[] = [
    { ...timeCol("requested_at", "Requested", (r) => r.requested_at), alwaysVisible: true },
    { ...textCol<Attempt>("bill_no", "Bill No", (r) => r.bill_no, { width: 140 }), alwaysVisible: true,
      render: (r) => (can("sale:read") ? <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> : r.bill_no) },
    textCol("customer_name", "Customer", (r) => r.customer_name, { width: 170 }),
    textCol("recipient", "WhatsApp Number", (r) => r.recipient, { width: 160, sorter: false }),
    textCol("kind", "Type", (r) => KIND_LABEL[r.kind] ?? r.kind, { width: 110 }),
    { ...textCol<Attempt>("status", "Status", (r) => statusLabel(r.status), { width: 130 }),
      render: (r) => <Tag color={STATUS[r.status]?.color}>{statusLabel(r.status)}</Tag> },
    textCol("requested_by_name", "Sent By", (r) => r.requested_by_name, { width: 150 }),
    timeCol("accepted_at", "Accepted", (r) => r.accepted_at),
    ...(delivery ? [timeCol("delivered_at", "Delivered", (r) => r.delivered_at), timeCol("read_at", "Read", (r) => r.read_at)] : []),
    textCol("error_title", "Reason", (r) => r.error_title, { width: 240 }),
    { key: "pdf", title: "PDF", width: 140, sorter: false, render: (r) => <PdfCell a={r} />, exportValue: (r) =>
      (!r.document ? "" : r.document.file_available ? r.document.file_name : "PDF expired"),
      excel: { kind: "text", value: (r) => (!r.document ? "" : r.document.file_available ? r.document.file_name : "PDF expired") } },
  ];
  return (
    <ReportCard title="WhatsApp History" error={error}
      note={`Every invoice sent on WhatsApp, by the day it was requested. Accepted means WhatsApp took the message${delivery ? "; Delivered and Read come from WhatsApp's reports" : "; delivery to the phone is not tracked yet"}. The PDF sent is kept for a limited time.`}>
      <PeriodBar range={range} onChange={(r) => { setRange(r); paged.reset(); }} onReset={() => { setStatus(undefined); paged.reset(); }}>
        <Pick placeholder="Every status" value={status} width={180} options={FILTERS}
          onChange={(v) => { setStatus(v as string | undefined); paged.reset(); }} />
      </PeriodBar>
      <SummaryStrip title="Attempts" items={[
        { label: "Accepted", value: data?.accepted ?? 0, tone: "emerald" }, { label: "Failed", value: data?.failed ?? 0 },
        { label: "Not confirmed", value: data?.uncertain ?? 0 }, { label: "In progress", value: data?.in_progress ?? 0 }]} />
      <div style={{ marginTop: 12 }}>
        <PagedTable<Attempt> name="WhatsApp History" rowKey="id" columns={columns} rows={data?.items ?? []} total={data?.total ?? 0}
          loading={isFetching} paged={paged} idOf={(r) => r.id} searchPlaceholder="Bill or customer"
          fetchPage={(page, size) => whatsAppHistory({ ...params, page, page_size: size }).then((d: HistoryList) => d)} />
      </div>
    </ReportCard>
  );
}
