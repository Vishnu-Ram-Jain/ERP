/** /products/orders/:id: the order, its pieces, money and history, with its next step. ?start=1, ?advance=1 and
 *  ?cancel=1 open those dialogs. The status changes only when the server saves an operation. */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { BackButton } from "@/components/BackButton";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, Col, Descriptions, Empty, Image, Input, Modal, Radio, Row, Select, Space, Tag, Timeline, Tooltip, Typography } from "antd";
import { SavedBillText } from "@/features/gst/GstBillFields";
import { ArrowRightOutlined, CloseCircleOutlined, EditOutlined, PrinterOutlined, WalletOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { Table } from "@/components/SortableTable";
import { useHere } from "@/components/BranchSelect";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useProtectedFileUrl } from "@/core/protectedFiles";
import { useDealerPicker } from "@/features/dealerTransactions/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { paise, type PaymentRow } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useOpenDisbursements, useSchemeTransfer } from "@/features/schemes/api";
import { disbLeft } from "@/features/schemes/ChitEntry";
import { useOrder, useOrderWrite, type Acquisition, type OrderDetail, type OrderItem, type OrderPiece } from "./api";
import { cleanRows, MoneyRows, OrderStatusTag, OrderTypeTag, useOrderWorkflow } from "./OrderParts";
import { bookedElsewhere, dueText, moneyRowProblems } from "./orderRules";

const when = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");
const rs = (v: string | number | null | undefined) => `₹${fmtMoney(v ?? 0)}`;
const EVENT: Record<string, string> = {
  scheme_transfer: "Savings scheme transferred", scheme_returned: "Savings scheme transfer returned",
  created: "Order taken", updated: "Order changed", started: "Processing started", advance: "Advance received", linked: "Piece in stock reserved",
  tagged: "Pieces tagged", released: "Piece released", tagging_undone: "Tagging undone", cancelled: "Order cancelled", photo: "Photo added",
  delivered: "Delivered", bill_cancelled: "Sale bill cancelled",
  item_sent: "Item sent to another branch", item_arrived: "Item arrived at the branch",
  piece_lost: "Reserved piece lost on the way", item_settled: "Lost item settled with the customer", item_reopened: "Lost item open again",
  compensation_cancelled: "Compensation cancelled",
};
const CHANGED: Record<string, string> = { delivery_date: "Delivery date", employee: "Employee", remark: "Notes", maker: "Maker", progress_note: "Progress", items: "Items" };
const SOURCE: Record<OrderPiece["source"], string> = { order: "Bought for this order", purchase: "From a purchase", stock: "From stock" };
const PIECE_STATUS = { reserved: ["Reserved", "green"], consumed: ["Delivered", "default"], released: ["Released", "orange"] } as const;

type Dialog = { kind: "start" | "advance" | "cancel" | "scheme" } | { kind: "return"; entryId: number; amount: string; reference: string } | { kind: "release"; piece: OrderPiece } | { kind: "undo"; acq: Acquisition };

export function OrderViewPage() {
  const { id } = useParams();
  const orderId = Number(id);
  const navigate = useNavigate();
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const { data: o, isLoading, error } = useOrder(orderId);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const photo = useProtectedFileUrl(o?.has_photo ? `/api/orders/${orderId}/photo` : null);
  const workflow = useOrderWorkflow();
  const here = useHere();
  const open = Boolean(o) && o!.status !== "delivered" && o!.status !== "cancelled";
  useEffect(() => {
    if (!o) return;
    const kind = (["start", "advance", "cancel"] as const).find((k) => params.get(k) === "1");
    if (!kind) return;
    if (open && (kind !== "start" || o.status === "ordered") && can(kind === "cancel" ? "order:cancel" : "order:update")) setDialog({ kind });
    setParams({}, { replace: true });
  }, [o, open, params, can, setParams]);

  if (isLoading) return <Card loading />;
  if (!o) return <Empty description={errorMessage(error, "Order not found")} />;
  const next = workflow(o);
  const edit = open && can("order:update");
  const bookedAt = bookedElsewhere(o, here);
  const change = edit && !bookedAt;                       // its details and pieces; an advance is taken in every branch

  return (
    <div>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Typography.Text type="secondary">Sales / Product Orders</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>
            Order {o.order_no} <OrderTypeTag type={o.order_type} /> <OrderStatusTag status={o.status} /> {o.status === "in_progress" && o.order_type !== "repair" && <Tag>{o.tagged}/{o.qty} tagged</Tag>}
            {o.bill?.status === "cancelled" && <Tag color="red">Bill cancelled</Tag>}
            {bookedAt && <Tooltip title={open ? `Here you can take an advance, deliver the order or cancel it. Its details and pieces are changed at ${bookedAt}.` : ""}><Tag color="blue">Booked at {bookedAt}</Tag></Tooltip>}
          </Typography.Title>
        </div>
        <Space wrap>
          <BackButton fallback="/products/orders" />
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/products/orders/${o.id}/print`, "_blank")}>Print Receipt</Button>
          {edit && <Button icon={<WalletOutlined />} onClick={() => setDialog({ kind: "advance" })}>Add Advance</Button>}
          {edit && o.order_type !== "repair" && can("scheme:read") && <Button icon={<WalletOutlined />} onClick={() => setDialog({ kind: "scheme" })}>Transfer from Scheme</Button>}
          {change && <Button icon={<EditOutlined />} onClick={() => navigate(`/products/orders/${o.id}/edit`)}>Edit</Button>}
          {open && can("order:cancel") && <Button danger icon={<CloseCircleOutlined />} onClick={() => setDialog({ kind: "cancel" })}>Cancel Order</Button>}
          {next.key !== "view" && (
            <Tooltip title={next.blocked}>
              <Button type="primary" icon={<ArrowRightOutlined />} disabled={Boolean(next.blocked)}
                onClick={next.key === "start" ? () => setDialog({ kind: "start" }) : next.run}>{next.label}</Button>
            </Tooltip>
          )}
        </Space>
      </Space>

      {o.status === "cancelled" && <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`Cancelled on ${when(o.cancelled_at)}`} description={`Reason: ${o.cancel_reason}`} />}
      {o.bill?.status === "cancelled" && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message={`The sale bill ${o.bill.bill_no} was cancelled`}
        description="The order stays delivered and closed. Its pieces are back in normal stock; take a new order or make a normal bill if needed." />}

      <Row gutter={12}>
        <Col xs={24} lg={16}>
          <Card size="small" style={{ marginBottom: 12 }}>
            <Descriptions size="small" column={{ xs: 1, sm: 1, md: 2, lg: 2, xl: 2, xxl: 2 }}>
              <Descriptions.Item label="Customer"><span><Link to={`/customers/${o.customer_id}`}>{o.customer_name}</Link> · {o.customer_mobile}</span></Descriptions.Item>
              <Descriptions.Item label="Expected Delivery"><b style={{ color: (o.days_left ?? 0) < 0 ? "#dc2626" : undefined }}>{fmtDate(o.delivery_date)}{o.days_left != null && ` (${dueText(o.days_left)})`}</b></Descriptions.Item>
              <Descriptions.Item label="Ordered on">{fmtDate(o.order_date)} · by {o.created_by_name}</Descriptions.Item>
              <Descriptions.Item label="Employee">{o.employee_name || "—"}</Descriptions.Item>
              {Boolean(o.branch_name) && <Descriptions.Item label="Booked at">{o.branch_name}</Descriptions.Item>}
              {Boolean(o.item_at) && open && <Descriptions.Item label="Item is at">{o.item_at}</Descriptions.Item>}
              {Boolean(o.delivered_at) && <Descriptions.Item label="Delivered at">{o.delivered_at}</Descriptions.Item>}
              {Boolean(o.maker_dealer_name || o.maker_name) && <Descriptions.Item label="Made by">{[o.maker_dealer_name, o.maker_name].filter(Boolean).join(" · ")}</Descriptions.Item>}
              {Boolean(o.progress_note) && <Descriptions.Item label="Progress">{o.progress_note}</Descriptions.Item>}
              {Boolean(o.remark) && <Descriptions.Item label="Notes">{o.remark}</Descriptions.Item>}
              {o.bill && <Descriptions.Item label="Sale Bill"><span>{o.bill.id ? <Link to={`/sales/${o.bill.id}`}>{o.bill.bill_no}</Link> : o.bill.bill_no} · {fmtDate(o.bill.bill_date)}</span></Descriptions.Item>}
            </Descriptions>
            {o.status !== "ordered" && change && <Button size="small" type="link" style={{ padding: 0 }} onClick={() => setDialog({ kind: "start" })}>Update maker and progress</Button>}
          </Card>

          {o.items.map((i) => <ItemCard key={i.id} item={i} order={o} editable={change} onRelease={(piece) => setDialog({ kind: "release", piece })} />)}

          {o.acquisitions.length > 0 && (
            <Card size="small" title="Bought directly for this order" style={{ marginBottom: 12 }}>
              <Table<Acquisition> rowKey="id" size="small" scroll={{ x: "max-content" }} pagination={false} dataSource={o.acquisitions} columns={[
                { title: "Date", render: (_v, a) => fmtDate(a.acquired_on) },
                { title: "Paid to", dataIndex: "paid_to" },
                { title: "Tags", render: (_v, a) => a.tags.join(", ") },
                ...(o.cost_visible ? [
                  { title: "Total cost", align: "right" as const, render: (_v: unknown, a: Acquisition) => fmtMoney(a.total_cost) },
                  { title: "Paid by", render: (_v: unknown, a: Acquisition) => a.payments.map((p) => `${p.mode} ${rs(p.amount)}`).join(", ") },
                  ...(o.acquisitions.some((a) => a.gst_bill) ? [{ title: "GST bill", render: (_v: unknown, a: Acquisition) => (a.gst_bill ? <div style={{ maxWidth: 320 }}><SavedBillText b={a.gst_bill} /></div> : "") }] : [])] : []),
                { title: "", render: (_v, a) => (a.status === "cancelled" ? <Tooltip title={a.cancel_reason}><Tag color="red">Undone</Tag></Tooltip>
                  : change && can("inventory:delete") ? <Tooltip title={a.cancel_blocker || "Entered by mistake: voids its Tag Numbers and takes its payment out of the Day Book"}>
                    <Button size="small" danger type="link" disabled={!a.can_cancel} onClick={() => setDialog({ kind: "undo", acq: a })}>Undo tagging</Button></Tooltip> : null) },
              ]} />
              {o.acquisitions.some((a) => a.status === "active") && <Typography.Text type="secondary" style={{ fontSize: 12 }}>These payments are already in the Day Book against {o.order_no}. Do not enter them again as an expense or a purchase.</Typography.Text>}
              {o.acquisitions.some((a) => a.status !== "active") && <div><Typography.Text type="secondary" style={{ fontSize: 12 }}>An undone entry no longer counts in the Day Book or as stock; it stays here, with its reason, for the record.</Typography.Text></div>}
            </Card>
          )}

          <Card size="small" title="History">
            <Timeline items={o.events.map((e) => ({
              color: e.kind.includes("cancel") || e.kind === "released" || e.kind === "tagging_undone" ? "red" : "green",
              children: <div><b>{EVENT[e.kind] ?? e.kind}</b> · {when(e.created_at)} · {e.actor_name}{e.branch_name && ` · ${e.branch_name}`}<EventText details={e.details} />{e.reason && <div>Reason: {e.reason}</div>}
                {e.kind === "cancelled" && <Button size="small" type="link" style={{ padding: 0 }} icon={<PrinterOutlined />} onClick={() => window.open(`/products/orders/${o.id}/print?event=${e.event_no}`, "_blank")}>Print cancellation receipt</Button>}</div>,
            }))} />
          </Card>
        </Col>
        <Col xs={24} lg={8}>
          <Card size="small" title="Money" style={{ marginBottom: 12 }}>
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label="Estimated price">{rs(o.estimate_total)}</Descriptions.Item>
              <Descriptions.Item label="Advance received">{rs(o.advance_received)}</Descriptions.Item>
              {Number(o.advance_applied) > 0 && <Descriptions.Item label="Used on the bill">{rs(o.advance_applied)}</Descriptions.Item>}
              {Number(o.advance_refunded) > 0 && <Descriptions.Item label="Refunded">{rs(o.advance_refunded)}</Descriptions.Item>}
              {Number(o.advance_credited) > 0 && <Descriptions.Item label="Kept as customer credit">{rs(o.advance_credited)}</Descriptions.Item>}
              <Descriptions.Item label={<b>Advance held</b>}><b>{rs(o.advance_held)}</b></Descriptions.Item>
              {Number(o.scheme_held) > 0 && <Descriptions.Item label="of which savings scheme">{rs(o.scheme_held!)}</Descriptions.Item>}
              {open && <Descriptions.Item label={<b>Balance (estimate)</b>}><b>{rs(o.balance)}</b></Descriptions.Item>}
              {o.bill?.status === "active" && Number(o.bill.amount_due) > 0 && <Descriptions.Item label="Due on the bill">{rs(o.bill.amount_due)}</Descriptions.Item>}
            </Descriptions>
            <div style={{ marginTop: 10 }}>
              {o.payments.map((p) => (
                <div key={p.id} style={{ display: "flex", justifyContent: "space-between", padding: "3px 0", borderBottom: "1px solid #f1f5f9" }}>
                  <span>{fmtDate(p.date)} · {p.mode}{p.branch_name && ` · ${p.branch_name}`}{p.reference ? ` (${p.reference})` : ""}{p.kind === "refund" && <Tag color="orange" style={{ marginLeft: 6 }}>Refund</Tag>}</span>
                  <span>{p.kind === "refund" ? "− " : ""}{rs(p.amount)} {edit && p.returnable && p.disbursement_entry_id && <Button size="small" type="link"
                    onClick={() => setDialog({ kind: "return", entryId: p.disbursement_entry_id!, amount: p.amount, reference: p.reference })}>Return</Button>}{p.receipt_no && <Tooltip title={`Print receipt ${p.receipt_no}`}>
                    <Button size="small" type="text" aria-label={`Print receipt ${p.receipt_no}`} icon={<PrinterOutlined />} onClick={() => window.open(`/products/orders/${o.id}/print?event=${p.event_no}`, "_blank")} /></Tooltip>}</span>
                </div>
              ))}
            </div>
          </Card>
          {photo && <Card size="small" title="Photo"><Image src={photo} alt={`Order ${o.order_no}`} style={{ maxWidth: "100%" }} /></Card>}
        </Col>
      </Row>

      {dialog?.kind === "start" && <StartDialog order={o} onClose={() => setDialog(null)} />}
      {dialog?.kind === "advance" && <AdvanceDialog order={o} onClose={() => setDialog(null)} />}
      {dialog?.kind === "cancel" && <CancelOrderDialog order={o} onClose={() => setDialog(null)} />}
      {dialog?.kind === "scheme" && <SchemeTransferDialog order={o} onClose={() => setDialog(null)} />}
      {dialog?.kind === "return" && <SchemeReturnDialog order={o} entryId={dialog.entryId} amount={dialog.amount} reference={dialog.reference} onClose={() => setDialog(null)} />}
      {dialog?.kind === "release" && <ReasonDialog title={`Release ${dialog.piece.tag_number}?`} okText="Release" path={`/${o.id}/release`} body={{ product_id: dialog.piece.product_id }}
        done={`${dialog.piece.tag_number} released`} onClose={() => setDialog(null)}>
        The piece stays in stock with its Tag Number and can be sold to anyone. This order then needs another piece in its place.
      </ReasonDialog>}
      {dialog?.kind === "undo" && <ReasonDialog title="Undo this tagging?" okText="Undo Tagging" path={`/${o.id}/acquisitions/${dialog.acq.id}/undo`} body={{}}
        done="Tagging undone" onClose={() => setDialog(null)}>
        Only for a tagging entered by mistake (for example a wrong cost). Tag Number(s) {dialog.acq.tags.join(", ")} are voided and never used again, and the
        payment to {dialog.acq.paid_to} no longer counts in the Day Book. Tag the pieces again with the right details.
      </ReasonDialog>}
    </div>
  );
}

function EventText({ details }: { details: Record<string, unknown> | null }) {
  if (!details) return null;
  const tags = Array.isArray(details.tags) ? details.tags.join(", ") : "";
  const show = (v: unknown) => (Array.isArray(v) ? v.join("; ") : String(v ?? "")) || "none";
  const changes = Object.entries((details.changes ?? {}) as Record<string, [unknown, unknown]>)
    .filter(([k]) => k !== "maker_dealer_id").map(([k, [a, b]]) => `${CHANGED[k] ?? k}: ${show(a)} → ${show(b)}`);
  const parts = [tags && `Tags: ${tags}`, details.advance && `Advance ${rs(String(details.advance))}`,
    details.settlement && (details.settlement === "credit" ? "kept as customer credit" : "refunded"),
    details.bill_no && `Bill ${details.bill_no}`, details.note && `Note: ${details.note}`].filter(Boolean);
  return <>{parts.length > 0 && <div>{parts.join(" · ")}</div>}{changes.map((c) => <div key={c}>{c}</div>)}</>;
}

/** An item and its pieces, with the ways to fill it. */
function ItemCard({ item: i, order, editable, onRelease }: { item: OrderItem; order: OrderDetail; editable: boolean; onRelease: (p: OrderPiece) => void }) {
  const { can } = useAuth();
  const facts = [i.category_name && `${i.category_name} / ${i.subcategory_name}`, i.purity_label && `Purity ${i.purity_label}`,
    i.size && `Size ${i.size}`, i.approx_wt && `about ${Number(i.approx_wt).toFixed(3)} g each`, i.transaction_type === "piece" && "Sold by the piece"].filter(Boolean);
  return (
    <Card size="small" style={{ marginBottom: 12, opacity: i.is_active ? 1 : 0.6 }} title={<>{i.line_no}. {i.label} {!i.is_active && <Tag>Taken off the order</Tag>}</>}
      extra={<span>{order.order_type !== "repair" && <>Tagged <b>{i.reserved_qty}/{i.qty}</b> · </>}Estimate {rs(i.estimate)}</span>}>
      <div style={{ color: "#64748b" }}>{facts.join(" · ")}</div>
      {i.instructions && <div>Instructions: {i.instructions}</div>}
      {i.pieces.length > 0 && (
        <Table<OrderPiece> rowKey={(p) => `${p.product_id}-${p.reserved_at}`} size="small" pagination={false} dataSource={i.pieces} style={{ marginTop: 8 }} scroll={{ x: true }} columns={[
          { title: "Tag Number", render: (_v, p) => (can("inventory:read") ? <Link to={`/products/products/inventory/${p.product_id}/view`}>{p.tag_number}</Link> : p.tag_number) },
          { title: "Status", render: (_v, p) => <Tooltip title={p.end_reason}>{p.stock_status === "voided" && p.status === "released"
            ? <Tag color="red">Voided (tagging undone)</Tag> : <Tag color={PIECE_STATUS[p.status][1]}>{PIECE_STATUS[p.status][0]}</Tag>}</Tooltip> },
          { title: "Source", render: (_v, p) => <span>{SOURCE[p.source]}{p.source !== "order" && p.source_ref ? ` (${p.source_ref})` : ""}</span> },
          ...(i.pieces.some((p) => p.branch_name) ? [{ title: "Branch", render: (_v: unknown, p: OrderPiece) => (p.stock_status === "in_transit" ? "On the way" : p.branch_name) }] : []),
          { title: "Net Wt", align: "right", render: (_v, p) => (Number(p.net_wt) > 0 ? Number(p.net_wt).toFixed(3) : "—") },
          ...(order.cost_visible ? [{ title: "Purchase Value", align: "right" as const, render: (_v: unknown, p: OrderPiece) => (p.purchase_value == null ? "Not Available" : fmtMoney(p.purchase_value)) }] : []),
          { title: "", render: (_v, p) => (editable && p.status === "reserved" ? <Button size="small" type="link" danger onClick={() => onRelease(p)}>Release</Button> : null) },
        ]} />
      )}
    </Card>
  );
}

/** Runs one order write; the same key is reused only while the server has not answered. */
function useRun(onClose: () => void) {
  const { message } = App.useApp();
  const write = useOrderWrite();
  const key = useRef(newIdempotencyKey());
  const run = async (path: string, body: unknown, done: string, method: "post" | "put" = "post") => {
    try {
      await write.mutateAsync({ path, body, key: key.current, method });
      message.success(done);
      onClose();
    } catch (e) {
      if ((e as { response?: unknown }).response) key.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  };
  return { run, busy: write.isPending };
}

function StartDialog({ order: o, onClose }: { order: OrderDetail; onClose: () => void }) {
  const { can } = useAuth();
  const { run, busy } = useRun(onClose);
  const starting = o.status === "ordered";
  const [dealer, setDealer] = useState<number | null>(o.maker_dealer_id);
  const [name, setName] = useState(o.maker_name);
  const [note, setNote] = useState(o.progress_note);
  const body = { maker_dealer_id: dealer, maker_name: name, progress_note: note };
  // After the start these are corrected with the order itself; everything else is sent back as it is.
  const whole = () => ({ ...body, delivery_date: o.delivery_date, employee_id: o.employee_id, remark: o.remark,
    items: o.items.filter((i) => i.is_active).map((i) => ({ id: i.id, description: i.description, transaction_type: i.transaction_type, category_id: i.category_id,
      subcategory_id: i.subcategory_id, purity_id: i.purity_id, size: i.size, qty: i.qty, approx_wt: i.approx_wt, estimate: i.estimate, instructions: i.instructions })) });
  return (
    <Modal open title={starting ? `Start processing ${o.order_no}` : `Maker and progress of ${o.order_no}`} onCancel={onClose} okText={starting ? "Start Processing" : "Save"} confirmLoading={busy}
      onOk={() => (starting ? run(`/${o.id}/start`, body, "Processing started")
        : run(`/${o.id}`, whole(), "Saved", "put"))}>
      <DealerSelect enabled={can("dealer:read")} value={dealer} onChange={setDealer} />
      <Input style={{ marginTop: 8 }} maxLength={200} placeholder="Maker or shop name (optional)" value={name} onChange={(e) => setName(e.target.value)} />
      <Input.TextArea style={{ marginTop: 8 }} rows={3} maxLength={1000} placeholder="Instructions and progress (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>For information only: this records no purchase and no payment to the maker.</Typography.Paragraph>
    </Modal>
  );
}

export function DealerSelect({ enabled, value, onChange }: { enabled: boolean; value: number | null; onChange: (v: number | null) => void }) {
  const { data, isLoading } = useDealerPicker(enabled);
  if (!enabled) return null;
  return <Select allowClear showSearch style={{ width: "100%" }} placeholder="Dealer (optional)" optionFilterProp="label" loading={isLoading} value={value ?? undefined}
    onChange={(v) => onChange(v ?? null)} options={(data ?? []).map((d) => ({ value: d.id, label: `${d.name} (${d.short_code})` }))} />;
}

function AdvanceDialog({ order: o, onClose }: { order: OrderDetail; onClose: () => void }) {
  const { run, busy } = useRun(onClose);
  const [rows, setRows] = useState<PaymentRow[]>([{ mode: "Cash", amount: "", reference: "" }]);
  const problems = moneyRowProblems(rows, "the advance");
  return (
    <Modal open title={`Add advance to ${o.order_no}`} onCancel={onClose} okText="Save Advance" confirmLoading={busy} okButtonProps={{ disabled: problems.length > 0 }} width={600}
      onOk={() => run(`/${o.id}/advances`, { payments: cleanRows(rows) }, "Advance saved. Print its receipt from the Money list.")}>
      <p>Held so far {rs(o.advance_held)} of an estimate of {rs(o.estimate_total)}.</p>
      <MoneyRows rows={rows} onChange={setRows} />
    </Modal>
  );
}

/** Cancel before delivery: the whole advance goes back to the customer, as money or as credit. */
function CancelOrderDialog({ order: o, onClose }: { order: OrderDetail; onClose: () => void }) {
  const { run, busy } = useRun(onClose);
  const scheme = paise(o.scheme_held ?? "0");
  const held = paise(o.advance_held) - scheme;          // money only: a scheme transfer goes back to its disbursement
  const [reason, setReason] = useState("");
  const [how, setHow] = useState<"refund" | "credit" | null>(null);
  const [rows, setRows] = useState<PaymentRow[]>(() => o.advance_by_mode.map((m) => ({ ...m, reference: "" })));
  const problems = [
    ...(reason.trim().length < 5 ? ["Enter the reason (min 5 characters)."] : []),
    ...(held > 0 && !how ? ["Choose what happens to the advance."] : []),
    ...(how === "refund" ? moneyRowProblems(rows, "The refund", held) : [])];
  const tagged = o.items.flatMap((i) => i.pieces).filter((p) => p.status === "reserved");
  return (
    <Modal open title={`Cancel order ${o.order_no}?`} onCancel={onClose} okText="Cancel Order" cancelText="Keep Order" width={620} confirmLoading={busy}
      okButtonProps={{ danger: true, disabled: problems.length > 0 }}
      onOk={() => run(`/${o.id}/cancel`, { reason: reason.trim(), settlement: held > 0 ? how : null, refunds: how === "refund" ? cleanRows(rows) : [] }, `Order ${o.order_no} cancelled`)}>
      {tagged.length > 0 && <p>Its {tagged.length} tagged piece(s) ({tagged.map((p) => p.tag_number).join(", ")}) stay in stock with their Tag Numbers and cost, and can be sold to anyone.</p>}
      {held > 0 && <>
        <b>Advance money to give back: {rs(held)}</b>
        <div><Radio.Group value={how} onChange={(e) => setHow(e.target.value)}><Radio value="refund">Refund it now</Radio><Radio value="credit">Keep it as the customer's credit</Radio></Radio.Group></div>
        {how === "refund" && <div style={{ marginTop: 8 }}><MoneyRows rows={rows} onChange={setRows} fill={held} /></div>}
      </>}
      <Input.TextArea style={{ marginTop: 12 }} rows={2} maxLength={255} placeholder="Reason (required, min 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
      {scheme > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`The savings scheme transfer of ${rs(scheme)} goes back to its disbursement exactly. It is not refunded as money.`} />}
      {problems.map((p) => <div key={p} style={{ color: "#b45309", fontSize: 12, marginTop: 4 }}>{p}</div>)}
      <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>This cannot be undone.</div>
    </Modal>
  );
}

/** Savings Scheme (Batch C): move value from the customer's disbursement to this New order as advance (not money). */
function SchemeTransferDialog({ order: o, onClose }: { order: OrderDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const options = useOpenDisbursements(o.customer_id);
  const transfer = useSchemeTransfer();
  const key = useRef(newIdempotencyKey());
  const [disb, setDisb] = useState<number | null>(null);
  const [amount, setAmount] = useState("");
  const d = options.data?.find((x) => x.id === disb);
  const max = d ? paise(d.basis === "WEIGHT" ? d.value_today ?? "0" : d.available_inr ?? "0") : 0;
  const typed = paise(amount);
  const problem = !d ? "Choose the disbursement." : !(typed > 0) ? "Enter the amount to transfer." : typed > max ? `At most ${rs(max)}.` : null;
  async function save() {
    try {
      await transfer.mutateAsync({ path: `/disbursements/${disb}/transfer`, body: { order_id: o.id, amount }, key: key.current });
      message.success(`${rs(typed)} transferred to ${o.order_no} from ${d!.disb_no}`);
      onClose();
    } catch (e) {
      if ((e as { response?: unknown }).response) key.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }
  return (
    <Modal open title={`Transfer from a savings scheme to ${o.order_no}`} onCancel={onClose} okText="Transfer" confirmLoading={transfer.isPending}
      okButtonProps={{ disabled: Boolean(problem) }} onOk={save} width={600}>
      {options.data && !options.data.length && <Alert type="info" showIcon message={`${o.customer_name} has no closed scheme with value left.`} />}
      <Select style={{ width: "100%", marginBottom: 8 }} placeholder="Disbursement" value={disb ?? undefined} loading={options.isLoading}
        options={(options.data ?? []).map((x) => ({ value: x.id, label: `${x.disb_no} · ${x.chit_no} · ${disbLeft(x)}` }))}
        onChange={(v: number) => { setDisb(v); const x = options.data?.find((y) => y.id === v); setAmount(x ? (x.basis === "WEIGHT" ? x.value_today ?? "" : x.available_inr ?? "") : ""); }} />
      <Input prefix="₹" value={amount} onChange={(e) => setAmount(e.target.value)} aria-label="Transfer amount" />
      <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>
        It joins the advance as mode "Chit" (not money: not in the Day Book). {d?.basis === "WEIGHT" && "Grams are valued at today's 99.9 rate. "}
        No wastage or making-charge waiver applies to an order. It can be returned while the order is open; cancelling the order returns it too.
      </div>
      {problem && d && <div style={{ color: "#b45309", fontSize: 12, marginTop: 4 }}>{problem}</div>}
    </Modal>
  );
}

function SchemeReturnDialog({ order: o, entryId, amount, reference, onClose }: { order: OrderDetail; entryId: number; amount: string; reference: string; onClose: () => void }) {
  const { message } = App.useApp();
  const transfer = useSchemeTransfer();
  const key = useRef(newIdempotencyKey());
  const [reason, setReason] = useState("");
  async function save() {
    try {
      await transfer.mutateAsync({ path: `/transfers/${entryId}/return`, body: { reason: reason.trim() }, key: key.current });
      message.success(`${rs(paise(amount))} returned to ${reference}`);
      onClose();
    } catch (e) {
      if ((e as { response?: unknown }).response) key.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }
  return (
    <Modal open title={`Return ${rs(paise(amount))} to ${reference}?`} onCancel={onClose} okText="Return" confirmLoading={transfer.isPending}
      okButtonProps={{ danger: true, disabled: reason.trim().length < 5 }} onOk={save}>
      <p>The transfer goes back to its disbursement exactly (the same grams for a Weight scheme), and the advance of {o.order_no} drops by the same amount.</p>
      <Input.TextArea rows={2} maxLength={255} placeholder="Reason (required, min 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}

function ReasonDialog({ title, okText, path, body, done, children, onClose }: {
  title: string; okText: string; path: string; body: Record<string, unknown>; done: string; children: ReactNode; onClose: () => void;
}) {
  const { run, busy } = useRun(onClose);
  const [reason, setReason] = useState("");
  return (
    <Modal open title={title} onCancel={onClose} okText={okText} confirmLoading={busy} okButtonProps={{ danger: true, disabled: reason.trim().length < 5 }}
      onOk={() => run(path, { ...body, reason: reason.trim() }, done)}>
      <p>{children}</p>
      <Input.TextArea rows={2} maxLength={255} placeholder="Reason (required, min 5 characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
    </Modal>
  );
}
