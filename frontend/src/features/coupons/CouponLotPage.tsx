import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Alert, App, Button, Card, Descriptions, Input, Segmented, Space, Tabs, Tag, Typography } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { PAGE_SIZES } from "@/core/listState";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { ServerPagedTable, type SortState, Table, sortParams } from "@/components/SortableTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { type CouponRow, type LotDetail, type PrintBrief, useCoupons, useEditNote, useLot } from "./api";
import {
  CancelCouponDialog, CancelRemainingDialog, CouponHistoryDrawer, EditTermsDialog, PrintDialog, plural,
} from "./CouponDialogs";
import { COUPON_STATUS, LOT_STATUS, MAX_PRINT, PRINT_STATE, when } from "./couponRules";
import { openCouponPrint, openPrintRequest } from "./openCouponPrint";

const StatusTag = ({ of, value }: { of: Record<string, { label: string; color: string }>; value: string }) =>
  <Tag color={of[value]?.color}>{of[value]?.label ?? value}</Tag>;

/** One coupon lot: its terms, counts, prints and every coupon. */
export function CouponLotPage() {
  const id = Number(useParams().id);
  const { can } = useAuth();
  const { data: lot, error, isLoading } = useLot(id);
  const [dialog, setDialog] = useState<"print" | "edit" | "cancel" | null>(null);
  if (isLoading) return <Card loading />;
  if (error || !lot) return <Alert type="error" showIcon message={errorMessage(error, "Coupon lot not found")} />;
  const c = lot.counts;
  const open = lot.prints.filter((p) => p.state !== "closed");
  const left = lot.changeable > 0 || lot.waiting_answer;

  return (
    <Card>
      <Space style={{ width: "100%", justifyContent: "space-between", marginBottom: 12 }} wrap>
        <div>
          <Link to="/utility/coupons">Coupon Code</Link>
          <Typography.Title level={4} style={{ margin: 0 }}>{lot.lot_no} <StatusTag of={LOT_STATUS} value={lot.status} /></Typography.Title>
        </div>
        <Space wrap>
          {can("coupon:print") && c.remaining > 0 && <Button type="primary" icon={<PrinterOutlined />} onClick={() => setDialog("print")}>Print</Button>}
          {can("coupon:edit") && left && <Button onClick={() => setDialog("edit")}>Edit</Button>}
          {can("coupon:cancel") && left && <Button danger onClick={() => setDialog("cancel")}>Cancel remaining</Button>}
        </Space>
      </Space>
      {open.map((p) => (
        <Alert key={p.id} type="warning" showIcon style={{ marginBottom: 8 }}
          message={p.state === "waiting" ? `What came out of the printer? ${plural(p.quantity)}, printed by ${p.requested_by_name} on ${when(p.requested_at)}.`
            : `A ${p.kind} of ${plural(p.quantity)} was prepared by ${p.requested_by_name} on ${when(p.requested_at)}, but its print dialog never opened.`}
          description="Until someone answers, these coupons cannot be used, cancelled or printed again."
          action={can("coupon:print") && <Button onClick={() => openPrintRequest(p.id)}>{p.state === "waiting" ? "Answer" : "Open"}</Button>} />
      ))}
      <Descriptions size="small" bordered column={{ xs: 1, md: 2, xl: 3 }} items={[
        { key: "quantity", label: "Quantity", children: lot.quantity },
        { key: "created", label: "Created", children: `${when(lot.created_at)} by ${lot.created_by_name}` },
        ...(lot.only_branch ? [{ key: "branch", label: "Can be used", children: `Only at ${lot.only_branch}` }] : []),
        { key: "code", label: "Code", span: "filled", children: <span style={{ whiteSpace: "nowrap" }}>{lot.code_example}</span> },
        ...lot.terms.map((t) => ({
          key: t.id, span: "filled" as const, label: lot.terms.length > 1 ? `Terms of ${plural(t.count)}` : "Terms",
          children: <>
            <b>₹{fmtMoney(t.amount)}</b> · valid {fmtDate(t.valid_from)} to {fmtDate(t.valid_until)}
            {t.min_bill && ` · minimum bill ₹${fmtMoney(t.min_bill)}`}{t.description && ` · ${t.description}`}
          </>,
        })),
        { key: "note", label: "Office note", span: "filled", children: <Note key={lot.note} lot={lot} /> },
      ]} />
      <SummaryStrip title="On paper" items={[
        { label: "Printed", value: c.printed, tone: "emerald" }, { label: "Remaining", value: c.remaining },
        ...(c.waiting ? [{ label: "Print not confirmed", value: c.waiting, tone: "gold" as const }] : []),
        { label: "Cancelled before printing", value: c.cancelled_unprinted }]} />
      <SummaryStrip title="Can be used" items={[{ label: "Valid today", value: c.valid, tone: "emerald" },
        { label: "Redeemed", value: c.redeemed },
        { label: "Cancelled after printing", value: c.cancelled_printed }]} />
      <Tabs style={{ marginTop: 12 }} items={[
        { key: "coupons", label: "Coupons", children: <Coupons lot={lot} /> },
        { key: "prints", label: `Prints (${lot.prints.length})`, children: <Prints prints={lot.prints} /> },
        { key: "terms", label: `Terms history (${lot.terms_history.length})`, children: <TermsHistory lot={lot} /> },
      ]} />
      {dialog === "print" && <PrintDialog lotId={lot.id} remaining={c.remaining} onClose={() => setDialog(null)} />}
      {dialog === "edit" && <EditTermsDialog lotId={lot.id} onClose={() => setDialog(null)} />}
      {dialog === "cancel" && <CancelRemainingDialog lotId={lot.id} onClose={() => setDialog(null)} />}
    </Card>
  );
}

function Note({ lot }: { lot: LotDetail }) {
  const { can } = useAuth();
  const { message } = App.useApp();
  const save = useEditNote();
  const [note, setNote] = useState(lot.note);
  if (!can("coupon:edit")) return <>{lot.note || "—"}</>;
  return (
    <Space.Compact style={{ width: "100%" }}>
      <Input value={note} maxLength={500} placeholder="Not printed; can always be changed" aria-label="Office note" onChange={(e) => setNote(e.target.value)} />
      <Button disabled={note.trim() === lot.note} loading={save.isPending}
        onClick={() => save.mutate({ id: lot.id, note: note.trim() }, { onSuccess: () => message.success("Note saved."), onError: (e) => message.error(errorMessage(e)) })}>Save</Button>
    </Space.Compact>
  );
}

function Coupons({ lot }: { lot: LotDetail }) {
  const { can } = useAuth();
  const [state, setState] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sort, setSort] = useState<SortState | null>(null);
  const [chosen, setChosen] = useState<number[]>([]);
  const [cancelling, setCancelling] = useState<CouponRow | null>(null);
  const [history, setHistory] = useState<CouponRow | null>(null);
  const { data, isFetching } = useCoupons(lot.id, { state, ...sortParams(sort) }, page, pageSize);
  const reprintable = (r: CouponRow) => (r.status === "valid" || r.status === "not_started") && !r.waiting;

  const actions = (r: CouponRow) => [
    ...(can("coupon:print") && reprintable(r) ? [{ key: "reprint", label: "Reprint", onClick: () => openCouponPrint(lot.id, { couponIds: [r.id] }) }] : []),
    ...(can("coupon_history:read") ? [{ key: "history", label: "History", onClick: () => setHistory(r) }] : []),
    ...(can("coupon:cancel_printed") && r.print_state === "printed" && !r.cancelled_at && !r.waiting && r.status !== "redeemed"
      ? [{ key: "cancel", label: "Cancel coupon", danger: true, onClick: () => setCancelling(r) }] : []),
  ];
  const columns: ColumnsType<CouponRow> = [
    { title: "No.", dataIndex: "serial", width: 70, align: "right" },
    { title: "Code", dataIndex: "code", width: 190, sorter: can("coupon:print") ? undefined : false, render: (v) => <span style={{ fontFamily: "Consolas, monospace" }}>{v}</span> },
    { title: "Amount (₹)", dataIndex: "amount", width: 115, align: "right", render: (v) => fmtMoney(v) },
    { title: "Valid Until", dataIndex: "valid_until", width: 115, render: (v) => fmtDate(v) },
    { title: "Status", key: "status", sorter: false, width: 170, render: (_, r) => <><StatusTag of={COUPON_STATUS} value={r.status} />{r.waiting && r.status !== "waiting" && <Tag color="orange">Reprint open</Tag>}</> },
    { title: "Printed", dataIndex: "printed_at", width: 140, render: (v) => when(v) },
    { title: "Cancelled", dataIndex: "cancelled_at", width: 140, render: (v) => when(v) },
    { title: "Reason", dataIndex: "cancel_reason", width: 220, ellipsis: true },
    { title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center", render: (_, r) => <RowActions items={actions(r)} /> },
  ];

  return (
    <>
      <Space style={{ marginBottom: 8 }} wrap>
        <Segmented value={state} onChange={(v) => { setState(v); setPage(1); setChosen([]); }} options={[
          { value: "", label: "All" }, { value: "printed", label: "Printed" }, { value: "unprinted", label: "Not printed" },
          { value: "in_print", label: "Print not confirmed" }, { value: "cancelled", label: "Cancelled" }]} />
        {can("coupon:print") && chosen.length > 0 && (
          <Button icon={<PrinterOutlined />} disabled={chosen.length > MAX_PRINT} onClick={() => { openCouponPrint(lot.id, { couponIds: chosen }); setChosen([]); }}>
            {chosen.length > MAX_PRINT ? `At most ${MAX_PRINT} in one print` : `Reprint ${plural(chosen.length)}`}
          </Button>
        )}
      </Space>
      <ServerPagedTable<CouponRow> rowKey="id" size="small" loading={isFetching} columns={columns} dataSource={data?.items ?? []}
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }} page={page} pageSize={pageSize} total={data?.total ?? 0}
        onPageChange={(p, s) => { setPage(p); setPageSize(s); }} pageSizeOptions={PAGE_SIZES.map(String)} showTotal={(n) => plural(n)} scroll={{ x: 1200 }}
        rowSelection={can("coupon:print") ? { selectedRowKeys: chosen, preserveSelectedRowKeys: true, onChange: (k) => setChosen(k.map(Number)),
          getCheckboxProps: (r) => ({ disabled: !reprintable(r) }) } : undefined} />
      {cancelling && <CancelCouponDialog coupon={cancelling} onClose={() => setCancelling(null)} />}
      {history && <CouponHistoryDrawer coupon={history} onClose={() => setHistory(null)} />}
    </>
  );
}

function Prints({ prints }: { prints: PrintBrief[] }) {
  const { can } = useAuth();
  return (
    <Table<PrintBrief> rowKey="id" size="small" pagination={false} dataSource={prints} scroll={{ x: 1100 }} columns={[
      { title: "Date", dataIndex: "requested_at", width: 140, render: (v) => when(v) },
      { title: "Kind", dataIndex: "kind", width: 90, render: (v) => (v === "reprint" ? "Reprint" : "Print") },
      { title: "Coupons", dataIndex: "quantity", width: 90, align: "right" },
      { title: "Came out", dataIndex: "printed", width: 95, align: "right", render: (v, p) => (p.state === "closed" ? v : "") },
      { title: "Status", dataIndex: "state", width: 190, render: (v) => <StatusTag of={PRINT_STATE} value={v} /> },
      { title: "Printed by", dataIndex: "requested_by_name", width: 140 },
      { title: "Answered by", dataIndex: "outcome_by_name", width: 140 },
      { title: "Notes", key: "notes", width: 260, render: (_, p) => [p.reason, p.note].filter(Boolean).join(" · ") },
      { title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center",
        render: (_, p) => <RowActions items={can("coupon:print") ? [{ key: "open", label: p.state === "closed" ? "View" : "Open", onClick: () => openPrintRequest(p.id) }] : []} /> },
    ]} />
  );
}

function TermsHistory({ lot }: { lot: LotDetail }) {
  return (
    <Table<LotDetail["terms_history"][number]> rowKey="version" size="small" pagination={false} dataSource={lot.terms_history} scroll={{ x: 1100 }} columns={[
      { title: "Version", dataIndex: "version", width: 85, align: "right" },
      { title: "Date", dataIndex: "created_at", width: 140, render: (v) => when(v) },
      { title: "By", dataIndex: "created_by_name", width: 140 },
      { title: "Amount (₹)", dataIndex: "amount", width: 115, align: "right", render: (v) => fmtMoney(v) },
      { title: "Minimum bill (₹)", dataIndex: "min_bill", width: 140, align: "right", render: (v) => (v ? fmtMoney(v) : "None") },
      { title: "Start", dataIndex: "valid_from", width: 110, render: (v) => fmtDate(v) },
      { title: "Expiry", dataIndex: "valid_until", width: 110, render: (v) => fmtDate(v) },
      { title: "Offer", dataIndex: "description", width: 200 },
      { title: "Reason", dataIndex: "reason", width: 220 },
    ]} />
  );
}
