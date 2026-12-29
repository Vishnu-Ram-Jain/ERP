import { useEffect, useRef, useState } from "react";
import { BackButton } from "@/components/BackButton";
import { Link, useParams, useSearchParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Checkbox, Col, DatePicker, Descriptions, Empty, Input, InputNumber, Modal, Radio, Row, Select, Space, Tag, Timeline, Tooltip, Typography,
} from "antd";
import { Table } from "@/components/SortableTable";
import { CarOutlined, CloseCircleOutlined, EditOutlined, PrinterOutlined, WalletOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { useBillCoupon } from "@/features/coupons/api";
import { couponLabel } from "@/features/coupons/couponRules";
import { CorrectInvoiceModal } from "@/features/gst/CorrectInvoiceModal";
import { DocumentsCard } from "@/features/gst/DocumentsCard";
import { PlannedDocuments } from "@/features/gst/PlannedDocuments";
import { useSaleDocuments } from "@/features/gst/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { SaleGiftsCard } from "@/features/schemes/GiftForm";
import { WhatsAppBillAction } from "@/features/whatsapp/WhatsAppBillAction";
import { fetchSellable, useCancelPreview, useCancelSale, useEditPreview, useEditSale, useSale, useSaleContext, type EditDraft, type SaleDetail, type SaleLine, type SellablePiece } from "./api";
import { schemeEditNote } from "../schemes/schemeRules";
import { MONEY_MODES, PAYOUT_MODES, belowCost, defaultDueDate, dueDateProblem, editRefundProblems, formatPaise, paise, priceEditBody, type PaymentRow, type PriceEdit } from "./saleRules";
import { useDebouncedValue } from "@/core/useDebouncedValue";
import { DeliveryTag, fmtDate, fmtMoney, PaymentTag, StatusTag } from "./SalesListPage";
import { CollectPaymentModal, DeliverModal, printCollectionReceipt } from "./CollectPaymentModal";
import { GstInCost } from "./GstInCost";

const PAY_KIND: Record<string, [string, string]> = {
  payment: ["Payment", "green"], refund: ["Refund", "orange"],
  payout: ["Excess paid out", "purple"], paid_back: ["Excess paid back", "blue"],
};
const EVENT_LABEL: Record<string, string> = { sale: "Bill saved", collection: "Payment collected", delivery: "Delivered", cancel: "Bill cancelled", edit: "Bill edited" };
/** Tags a delivery event, or a collection that also delivered, marked delivered. */
function deliveredTags(e: { kind: string; details: Record<string, unknown> | null }): string[] {
  const list = e.details?.[e.kind === "delivery" ? "items" : "delivered"];
  return Array.isArray(list) ? list.map((d) => String((d as { tag?: string }).tag ?? "")) : [];
}
/** A gift is kept in the bill's history; it does not change the invoice (GST Phase 1B). */
function giftText(e: { details: Record<string, unknown> | null }): string | null {
  const g = e.details?.gift as { action?: string; item?: string; quantity?: number } | undefined;
  return g ? `Gift ${g.action === "cancelled" ? "cancelled" : "given"}: ${g.quantity} × ${g.item}` : null;
}
const when = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");

/** /sales/:id: the saved bill, its payments and its history. ?cancel=1 opens the cancel dialog. */
export function SaleViewPage() {
  const { id } = useParams();
  const saleId = Number(id);
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const { data: s, isLoading } = useSale(saleId);
  const { data: coupon } = useBillCoupon(saleId, Number(s?.line_discount) > 0);
  const [cancelOpen, setCancelOpen] = useState(false);
  const [editOpen, setEditOpen] = useState(false);
  const [collectOpen, setCollectOpen] = useState(false);
  const [deliverOpen, setDeliverOpen] = useState(false);
  useEffect(() => {
    if (params.get("collect") === "1" && s?.status === "active" && can("sale:collect")) {
      setCollectOpen(true);
      setParams({}, { replace: true });
    }
  }, [params, s, can, setParams]);
  useEffect(() => {
    if (params.get("cancel") === "1" && s?.status === "active" && can("sale:cancel")) {
      setCancelOpen(true);
      setParams({}, { replace: true });
    }
  }, [params, s, can, setParams]);
  // ERP-DEV-069: ?edit=1 (the Sales list's Edit Bill) opens the bill edit.
  useEffect(() => {
    if (params.get("edit") === "1" && s?.status === "active" && can("sale:edit")) {
      setEditOpen(true);
      setParams({}, { replace: true });
    }
  }, [params, s, can, setParams]);

  const documents = useSaleDocuments(s?.id ?? 0);
  const [correctOpen, setCorrectOpen] = useState(false);

  if (isLoading) return <Card loading />;
  if (!s) return <Empty description="Bill not found" />;
  const cancelled = s.status === "cancelled";
  const canCollect = !cancelled && s.party_type === "customer" && Number(s.amount_due) > 0 && can("sale:collect");
  const canDeliver = !cancelled && s.items.some((i) => i.is_active && !i.delivered) && can("sale:collect");

  return (
    <div>
      <Space style={{ marginBottom: 12, width: "100%", justifyContent: "space-between" }} wrap>
        <div>
          <Typography.Text type="secondary">Sales / Sales / Bill</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>
            Bill {s.bill_no} <StatusTag status={s.status} /> <PaymentTag status={s.payment_status} /> <DeliveryTag status={s.delivery_status} />
          </Typography.Title>
        </div>
        <Space>
          <BackButton fallback="/sales" />
          <Button icon={<PrinterOutlined />} onClick={() => window.open(`/sales/${s.id}/print`, "_blank")}>Print</Button>
          <WhatsAppBillAction saleId={s.id} />
          {canCollect && <Button type="primary" icon={<WalletOutlined />} onClick={() => setCollectOpen(true)}>Collect Payment</Button>}
          {canDeliver && <Button icon={<CarOutlined />} onClick={() => setDeliverOpen(true)}>Mark Delivered</Button>}
          {!cancelled && can("sale:edit") && <Button icon={<EditOutlined />} onClick={() => setEditOpen(true)}>Edit Bill</Button>}
          {!cancelled && can("sale:cancel") && <Button danger icon={<CloseCircleOutlined />} onClick={() => setCancelOpen(true)}>Cancel Bill</Button>}
        </Space>
      </Space>

      {cancelled && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
          message={`Cancelled on ${when(s.cancelled_at)} by ${s.cancelled_by_name || "—"}`}
          description={<>Reason: {s.cancel_reason}. Money paid{Number(s.order_advance) > 0 ? " (with the order's advance)" : ""}: {s.cancel_settlement === "refund" ? "refunded" : s.cancel_settlement === "credit" ? "kept as credit" : "none"}. The pieces are back in stock.</>} />
      )}

      <Card size="small" style={{ marginBottom: 12 }}>
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Bill Date">{fmtDate(s.bill_date)}</Descriptions.Item>
          <Descriptions.Item label={s.party_type === "dealer" ? "Dealer" : "Customer"}>
            {s.customer_id ? <Link to={`/customers/${s.customer_id}`}>{s.party_name}</Link> : s.dealer_id ? <Link to={`/dealers/${s.dealer_id}`}>{s.party_name}</Link> : s.party_name}
            {s.party_code ? ` (${s.party_code})` : ""}
          </Descriptions.Item>
          <Descriptions.Item label="Mobile">{s.party_mobile || "—"}</Descriptions.Item>
          <Descriptions.Item label="Supply">{s.supply === "inter" ? "Inter-state (IGST)" : "Intra-state (CGST + SGST)"}</Descriptions.Item>
          <Descriptions.Item label="B2B">{s.b2b ? `Yes — GSTIN ${s.buyer_gstin}` : "No"}</Descriptions.Item>
          <Descriptions.Item label="Silver Rate">{s.silver_rate ? `₹${fmtMoney(s.silver_rate)}/g` : "—"}</Descriptions.Item>
          {s.order_id && <Descriptions.Item label="Product Order"><Link to={`/products/orders/${s.order_id}`}>{s.order_no}</Link></Descriptions.Item>}
          <Descriptions.Item label="Employee">{s.employee_name || "—"}</Descriptions.Item>
          <Descriptions.Item label="Billed By">{s.created_by_name} · {when(s.created_at)}</Descriptions.Item>
          {s.remark && <Descriptions.Item label="Remark">{s.remark}</Descriptions.Item>}
        </Descriptions>
      </Card>

      <DocumentsCard documents={documents.data ?? []} statementOf={s.id}
        extra={!cancelled && can("gst:correct") && <Button size="small" onClick={() => setCorrectOpen(true)}>Correct invoice</Button>} />

      {s.repair_charge != null && (
        <Card size="small" title="Repair" style={{ marginBottom: 12 }}>
          <Descriptions size="small" column={{ xs: 1, md: 2 }}>
            <Descriptions.Item label="Repair charges">{s.repair_summary || "—"}</Descriptions.Item>
            <Descriptions.Item label="Amount Charged (taxable)">₹{fmtMoney(s.repair_charge)}</Descriptions.Item>
          </Descriptions>
          <div style={{ fontSize: 12, color: "#64748b" }}>The customer's own item was repaired: no stock piece is on this bill.</div>
        </Card>
      )}
      {s.repair_charge == null && <Card size="small" title="Items" style={{ marginBottom: 12 }}>
        <Table<SaleLine> rowKey="id" size="small" pagination={false} dataSource={s.items} scroll={{ x: true }}
          columns={[
            { title: "#", dataIndex: "line_no", width: 40 },
            { title: "Tag", render: (_v, l) => <Link to={`/products/products/inventory/${l.product_id}/view`}>{l.tag_number}</Link> },
            { title: "Item", render: (_v, l) => `${l.item_name} · ${l.category_name} / ${l.subcategory_name}` },
            { title: "HSN", dataIndex: "hsn_code" },
            { title: "Purity", render: (_v, l) => l.purity ?? "—" },
            { title: "Net Wt", align: "right", render: (_v, l) => (l.transaction_type === "piece" ? `${l.pcs} pcs` : Number(l.net_wt).toFixed(3)) },
            { title: "Wastage", render: (_v, l) => (l.pricing === "calculated" ? `${l.wastage} ${l.wastage_type} (${l.wastage_wt} g)` : "—") },
            { title: "Rate/g (purity pts)", align: "right", render: (_v, l) => (l.line_rate ? <div>{fmtMoney(l.line_rate)}{l.silver_rate && <div style={{ fontSize: 11, color: "#94a3b8" }}>at ₹{fmtMoney(l.silver_rate)}{l.pricing_purity ? ` · ${Number(l.pricing_purity)} pts` : ""}</div>}</div> : "—") },
            { title: "Sale MC", align: "right", render: (_v, l) => (l.pricing === "calculated" ? fmtMoney(l.mc_value) : "—") },
            { title: "Sale Value", align: "right", render: (_v, l) => <div>{fmtMoney(l.sale_value)}<div style={{ fontSize: 11, color: "#94a3b8" }}>{l.pricing === "fixed" ? "Fixed price" : "Calculated"}</div></div> },
            { title: "Discount", align: "right", render: (_v, l) => (Number(l.discount_amount) ? <div>{fmtMoney(l.discount_amount)}<div style={{ fontSize: 11, color: "#94a3b8" }}>{l.discount_type === "bill" ? "Share of bill discount" : l.discount_type === "scheme" ? "Scheme waiver" : "Line discount"}</div></div> : "—") },
            { title: s.order_id ? "Amount (taxable)" : "Amount", align: "right", render: (_v, l) => fmtMoney(l.line_value) },
            ...(s.order_id ? [{ title: "Final price (incl. GST)", align: "right" as const, render: (_v: unknown, l: SaleLine) => fmtMoney(l.order_price) }] : []),
            ...(s.cost_visible ? [
              { title: "Purchase Value", align: "right" as const, render: (_v: unknown, l: SaleLine) => (l.purchase_value == null ? "Not Available" : <>{fmtMoney(l.purchase_value)}<GstInCost value={l.gst_cost} /></>) },
              { title: "Markup", align: "right" as const, render: (_v: unknown, l: SaleLine) => (l.markup == null ? "Not Available" : `${fmtMoney(l.markup)} (${l.markup_pct}%)`) },
            ] : []),
            { title: "Delivered", render: (_v, l) => (!cancelled && !l.is_active ? <Tag color="default">Removed (back in stock)</Tag> : l.delivered ? <Tag color="green">Yes {l.delivered_at ? fmtDate(l.delivered_at) : ""}</Tag> : <Tag>No</Tag>) },
          ]} />
      </Card>}

      <Row gutter={12}>
        <Col xs={24} lg={14}>
          {s.exchange.length > 0 && (
            <Card size="small" title="Old Silver Exchange" style={{ marginBottom: 12 }}>
              <Table rowKey="id" size="small" pagination={false} dataSource={s.exchange}
                columns={[
                  { title: "#", dataIndex: "line_no", width: 40 },
                  { title: "Item", render: (_v, r) => r.own_product ? <span><Tag color="blue">Our Product</Tag>{r.product_id ? <Link to={`/products/products/inventory/${r.product_id}/view`}>{r.tag_number}</Link> : r.tag_number}{r.source_value && <span style={{ fontSize: 11, color: "#64748b" }}> · sold for ₹{fmtMoney(r.source_value)}</span>}</span> : [r.category_name, r.subcategory_name].filter(Boolean).join(" / ") || "Old silver" },
                  { title: "Gross / Less / Net", render: (_v, r) => `${r.gross_wt} / ${r.less_wt} / ${r.net_wt}` },
                  { title: "Purity %", dataIndex: "purity_pct" },
                  { title: "Pure (g)", dataIndex: "pure_wt" },
                  { title: "Rate/g", align: "right", render: (_v, r) => fmtMoney(r.rate_per_g) },
                  { title: "Value", align: "right", render: (_v, r) => fmtMoney(r.value) },
                  { title: "Status", render: (_v, r) => (r.status === "cancelled" ? <Tag color="red">Cancelled</Tag> : r.status === "restocked" ? <Tag color="green">Back in stock</Tag> : <Tag>Received</Tag>) },
                ]} />
            </Card>
          )}
          <Card size="small" title="Payments and refunds" style={{ marginBottom: 12 }}>
            {s.payments.length === 0 ? <Typography.Text type="secondary">No payments.</Typography.Text> : (
              <Table rowKey="id" size="small" pagination={false} dataSource={s.payments}
                columns={[
                  { title: "Date", render: (_v, p) => fmtDate(p.date) },
                  { title: "Type", render: (_v, p) => (p.kind === "payment" && p.event_kind === "collection"
                    ? <Tag color="cyan">Collected later</Tag>
                    : <Tag color={PAY_KIND[p.kind]?.[1] ?? "default"}>{PAY_KIND[p.kind]?.[0] ?? p.kind}</Tag>) },
                  { title: "Mode", dataIndex: "mode" },
                  { title: "Reference", render: (_v, p) => p.reference || "—" },
                  ...(s.payments.some((p) => p.branch_name && p.branch_name !== s.branch_name) ? [{ title: "Taken at", dataIndex: "branch_name" }] : []),
                  { title: "Amount", align: "right", render: (_v, p) => fmtMoney(p.amount) },
                  { title: "", width: 120, render: (_v, p, i) => (p.kind === "payment" && p.event_kind === "collection"
                    && s.payments.findIndex((x) => x.event_no === p.event_no) === i
                    ? <Button size="small" type="link" icon={<PrinterOutlined />} onClick={() => printCollectionReceipt(s.id, p.event_no)}>Receipt</Button> : null) },
                ]} />
            )}
          </Card>
          {s.party_type === "dealer" && (
            <Card size="small" title="Dealer Transaction settlements" style={{ marginBottom: 12 }}>
              {s.dealer_settlements.length === 0
                ? <Typography.Text type="secondary">None. {s.status === "active" && Number(s.amount_due) > 0 ? "The amount due is settled through Dealer Transactions (Receive)." : ""}</Typography.Text>
                : (
                  <Table rowKey={(r) => `${r.transaction_id}-${r.version}`} size="small" pagination={false} dataSource={s.dealer_settlements}
                    columns={[
                      { title: "Date", render: (_v, r) => fmtDate(r.txn_date) },
                      { title: "Transaction", render: (_v, r) => <Link to={`/dealers-transaction/${r.transaction_id}`}>{r.txn_no}</Link> },
                      { title: "By money", align: "right", render: (_v, r) => fmtMoney(r.value_by_money) },
                      { title: "By metal", align: "right", render: (_v, r) => (Number(r.value_by_metal) > 0 ? `${fmtMoney(r.value_by_metal)} (at ₹${fmtMoney(r.conversion_rate ?? "")}/g)` : "—") },
                      ...(s.dealer_settlements.some((r) => Number(r.value_by_gst)) ? [{ title: "GST of the metal", align: "right" as const, render: (_v: unknown, r: (typeof s.dealer_settlements)[number]) => fmtMoney(r.value_by_gst) }] : []),
                    ]} />
                )}
            </Card>
          )}
          <SaleGiftsCard saleId={s.id} active={!cancelled} />
          <Card size="small" title="History">
            <Timeline items={s.events.map((e) => ({
              color: e.kind === "cancel" ? "red" : "green",
              children: <div><b>{giftText(e) ?? EVENT_LABEL[e.kind] ?? e.kind}</b> · {when(e.created_at)} · {e.actor_name}
                {e.kind === "collection" && e.details ? <div>₹{fmtMoney(String(e.details.collected ?? ""))} collected; due after: ₹{fmtMoney(String(e.details.amount_due ?? ""))}</div> : null}
                {deliveredTags(e).length > 0 ? <div>Delivered: {deliveredTags(e).join(", ")}</div> : null}
                {e.reason ? <div>{e.kind === "collection" ? "Remark" : "Reason"}: {e.reason}</div> : null}</div>,
            }))} />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="Totals">
            <Descriptions size="small" column={1} bordered>
              <Descriptions.Item label="Subtotal">₹{fmtMoney(s.subtotal)}</Descriptions.Item>
              {Number(s.line_discount) > 0 && <Descriptions.Item label={coupon ? couponLabel(coupon.code) : s.scheme && Number(s.scheme.waiver) > 0 ? (Number(s.scheme.waiver) === Number(s.line_discount) ? "Scheme waiver" : "Scheme waiver + line discounts") : "Line discounts"}>− ₹{fmtMoney(s.line_discount)}</Descriptions.Item>}
              {Number(s.bill_discount) !== 0 && <Descriptions.Item label={s.discount_mode === "final" ? `Discount (Final Amount ₹${fmtMoney(s.final_amount)})` : `Bill discount${s.discount_pct ? ` ${s.discount_pct}%` : ""}`}>− ₹{fmtMoney(s.bill_discount)}</Descriptions.Item>}
              <Descriptions.Item label="Taxable value">₹{fmtMoney(s.taxable_value)}</Descriptions.Item>
              {s.supply === "inter"
                ? <Descriptions.Item label={`IGST ${Number(s.igst_rate)}%`}>₹{fmtMoney(s.igst)}</Descriptions.Item>
                : <>
                  <Descriptions.Item label={`CGST ${Number(s.cgst_rate)}%`}>₹{fmtMoney(s.cgst)}</Descriptions.Item>
                  <Descriptions.Item label={`SGST ${Number(s.sgst_rate)}%`}>₹{fmtMoney(s.sgst)}</Descriptions.Item>
                </>}
              <Descriptions.Item label={<b>Bill Total</b>}><b>₹{fmtMoney(s.bill_total)}</b></Descriptions.Item>
              {Number(s.exchange_value) > 0 && <Descriptions.Item label="Less: Old silver">− ₹{fmtMoney(s.exchange_value)}</Descriptions.Item>}
              <Descriptions.Item label={<b>Net Payable</b>}><b>₹{fmtMoney(s.net_payable)}</b></Descriptions.Item>
              {Number(s.exchange_excess) > 0 && <Descriptions.Item label={s.excess_settlement === "cash" ? `Exchange excess (paid out, ${s.excess_payout_mode})` : "Exchange excess (credited)"}>₹{fmtMoney(s.exchange_excess)}</Descriptions.Item>}
              {Number(s.order_advance) > 0 && <Descriptions.Item label={`Less: Advance (${s.order_no})`}>− ₹{fmtMoney(s.order_advance)}</Descriptions.Item>}
              {s.scheme && Number(s.scheme_paid) > 0 && <Descriptions.Item label={`Less: Savings scheme (${s.scheme.disb_no})`}>
                − ₹{fmtMoney(s.scheme_paid!)}{s.scheme.grams && <> · {s.scheme.grams} g{s.scheme.rate ? ` at ₹${fmtMoney(s.scheme.rate)}/g` : ""}</>}
                {Number(s.scheme.waiver) > 0 && <> · waiver ₹{fmtMoney(s.scheme.waiver)} on {s.scheme.covered_grams} fine g</>}
                {" · "}<a href={`/schemes/chits/${s.scheme.chit_id}`}>{s.scheme.chit_no}</a>{s.scheme.reversed && <Tag style={{ marginLeft: 6 }}>Returned</Tag>}
              </Descriptions.Item>}
              <Descriptions.Item label="Paid">₹{fmtMoney(s.amount_paid)}</Descriptions.Item>
              {Number(s.credit_used) > 0 && <Descriptions.Item label="Customer credit used">₹{fmtMoney(s.credit_used)}</Descriptions.Item>}
              {Number(s.dealer_settled) > 0 && <Descriptions.Item label="Settled by Dealer Transactions">₹{fmtMoney(s.dealer_settled)}</Descriptions.Item>}
              <Descriptions.Item label={<b>Due</b>}><b>₹{fmtMoney(s.amount_due)}</b></Descriptions.Item>
              {s.due_date && <Descriptions.Item label="Due Date">{fmtDate(s.due_date)}</Descriptions.Item>}
              {s.cost_visible && <Descriptions.Item label="Purchase Value">{s.purchase_value == null ? "Not Available" : <>₹{fmtMoney(s.purchase_value)}<GstInCost value={s.gst_cost} /></>}</Descriptions.Item>}
              {s.cost_visible && <Descriptions.Item label="Markup">{s.markup == null ? "Not Available (a piece's cost is unknown)" : `₹${fmtMoney(s.markup)}`}</Descriptions.Item>}
            </Descriptions>
          </Card>
        </Col>
      </Row>

      {cancelOpen && <CancelDialog sale={s} onClose={() => setCancelOpen(false)} />}
      {correctOpen && <CorrectInvoiceModal sale={s} onClose={() => setCorrectOpen(false)} />}
      {editOpen && <EditDialog sale={s} onClose={() => setEditOpen(false)} />}
      <CollectPaymentModal saleId={s.id} open={collectOpen} onClose={() => setCollectOpen(false)} />
      <DeliverModal saleId={s.id} open={deliverOpen} onClose={() => setDeliverOpen(false)} />
    </div>
  );
}

/** Cancel a bill (even after delivery): the same pieces return to stock, ledger entries are
 * reversed, the money paid is refunded (by mode, adding up exactly) or kept as credit. Final. */
function CancelDialog({ sale, onClose }: { sale: SaleDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const { data: p, isLoading, error } = useCancelPreview(sale.id, true);
  const cancel = useCancelSale(sale.id);
  const keyRef = useRef(newIdempotencyKey());
  const [reason, setReason] = useState("");
  const [settlement, setSettlement] = useState<"refund" | "credit" | null>(null);
  const [refunds, setRefunds] = useState<PaymentRow[]>([]);
  const [itemsBack, setItemsBack] = useState(false);
  const [silverBack, setSilverBack] = useState(false);
  const [payoutBack, setPayoutBack] = useState(false);
  useEffect(() => {
    if (p && !refunds.length) setRefunds(p.paid_by_mode.map((m) => ({ mode: m.mode, amount: m.amount, reference: "" })));
  }, [p]); // eslint-disable-line react-hooks/exhaustive-deps

  const paid = paise(p?.money_paid ?? "0");
  const refundTotal = refunds.reduce((s, r) => s + (paise(r.amount) || 0), 0);
  const hasExchange = (p?.exchange.length ?? 0) > 0;
  const paidOut = paise(p?.excess_paid_out ?? "0");

  function problem(): string | null {
    if (!p) return "Loading…";
    if (!p.can_cancel) return p.blocked[0] ?? "This bill cannot be cancelled.";
    if (reason.trim().length < 5) return "Enter the reason (min 5 characters).";
    if (p.any_delivered && !itemsBack) return "Confirm the delivered items are physically back in the shop.";
    if (hasExchange && !silverBack) return "Confirm the old silver taken in is returned to the party.";
    if (paidOut > 0 && !payoutBack) return `Confirm the ₹${fmtMoney(p.excess_paid_out)} paid out for the exchange excess is paid back to the shop.`;
    if (p.needs_settlement && !settlement) return "Choose what happens to the money paid: refund it or keep it as credit.";
    if (settlement === "refund" && refundTotal !== paid) return `The refunds must add up to the money paid, ₹${fmtMoney(formatPaise(paid))}; they add up to ₹${fmtMoney(formatPaise(refundTotal))}.`;
    return null;
  }

  async function submit() {
    const pr = problem();
    if (pr) { message.error(pr); return; }
    try {
      const r = await cancel.mutateAsync({
        key: keyRef.current,
        payload: {
          reason: reason.trim(), settlement: p!.needs_settlement ? settlement : null,
          refunds: settlement === "refund" ? refunds.filter((x) => paise(x.amount) > 0) : [],
          items_returned: itemsBack, old_silver_returned: silverBack, payout_returned: payoutBack,
        },
      });
      message.success(`Bill ${r.bill_no} cancelled; its pieces are back in stock`);
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }

  return (
    <Modal open width={640} title={`Cancel bill ${sale.bill_no}?`} onCancel={onClose} onOk={submit} okText="Cancel Bill"
      okButtonProps={{ danger: true, loading: cancel.isPending, disabled: !p?.can_cancel }} cancelText="Keep Bill">
      {isLoading && <Card loading bordered={false} />}
      {error && <Alert type="error" showIcon message={errorMessage(error)} />}
      {p && (
        <div>
          {!p.can_cancel && <Alert type="error" showIcon style={{ marginBottom: 8 }} message="This bill cannot be cancelled" description={<ul style={{ margin: 0 }}>{p.blocked.map((b) => <li key={b}>{b}</li>)}</ul>} />}
          <p>
            The {p.pieces.length} piece(s) return to stock unchanged (same Tag Number and details), the balance entries of this
            bill are reversed, and the bill is kept with its number, marked CANCELLED. This cannot be undone.
          </p>
          <Table size="small" rowKey="product_id" pagination={false} dataSource={p.pieces} style={{ marginBottom: 8 }}
            columns={[{ title: "Tag", dataIndex: "tag_number" }, { title: "Item", dataIndex: "item_name" },
              { title: "Delivered", render: (_v, x) => (x.delivered ? <Tag color="orange">Delivered</Tag> : <Tag>In shop</Tag>) }]} />
          {sale.order_id && <Alert style={{ marginBottom: 8 }} type="info" showIcon message={`Order ${sale.order_no} stays Delivered, marked "Bill cancelled". Its pieces go back to normal stock and can be sold to anyone.`} />}
          {p.any_delivered && <Checkbox checked={itemsBack} onChange={(e) => setItemsBack(e.target.checked)}>Every delivered item is physically back in the shop</Checkbox>}
          {hasExchange && <div><Checkbox checked={silverBack} onChange={(e) => setSilverBack(e.target.checked)}>The old silver taken in ({p.exchange.length} row(s)) is returned to the party</Checkbox></div>}
          {paidOut > 0 && <div><Checkbox checked={payoutBack} onChange={(e) => setPayoutBack(e.target.checked)}>The ₹{fmtMoney(p.excess_paid_out)} paid out for the exchange excess ({p.excess_payout_mode}) is paid back to the shop</Checkbox></div>}
          {Number(p.scheme_returned) > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`Savings scheme: ₹${fmtMoney(p.scheme_returned!)} goes back to its disbursement exactly (grams, waiver and rounding as stored). It is not refunded as money.`} />}
          {p.needs_settlement && (
            <div style={{ marginTop: 12 }}>
              <b>Money paid{Number(sale.order_advance) > 0 ? ", with the order's advance" : ""}: ₹{fmtMoney(p.money_paid)}</b> ({p.paid_by_mode.map((m) => `${m.mode} ₹${fmtMoney(m.amount)}`).join(", ")})
              <div><Radio.Group value={settlement} onChange={(e) => setSettlement(e.target.value)}>
                <Radio value="refund">Refund it now</Radio>
                <Radio value="credit">Keep it as the {p.party_type}'s credit</Radio>
              </Radio.Group></div>
              {settlement === "refund" && refunds.map((r, i) => (
                <Space key={i} style={{ display: "flex", marginTop: 6 }}>
                  <Select style={{ width: 150 }} value={r.mode} options={(p.refund_modes.length ? p.refund_modes : [...MONEY_MODES]).map((m) => ({ value: m, label: m }))}
                    onChange={(v) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, mode: v } : x)))} />
                  <Input style={{ width: 130 }} prefix="₹" value={r.amount} onChange={(e) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} />
                  <Input style={{ width: 170 }} placeholder="Reference" value={r.reference} onChange={(e) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, reference: e.target.value } : x)))} />
                </Space>
              ))}
            </div>
          )}
          {Number(p.credit_used) > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`₹${fmtMoney(p.credit_used)} of customer credit used on this bill goes back to the customer's credit.`} />}
          <PlannedDocuments documents={p.documents} warnings={p.warnings} />
          {p.cost_review.length > 0 && <Alert style={{ marginTop: 8 }} type="warning" showIcon message="Purchase Value to review" description={p.cost_review.join("; ")} />}
          <Input.TextArea style={{ marginTop: 12 }} rows={2} placeholder="Reason (required, min 5 characters)" maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
        </div>
      )}
    </Modal>
  );
}

/** Edit a bill (owner 2026-12-12): take items off (they go back to stock), re-set the bill
 * discount, Due Date and Remark. ERP-DEV-070: add in-stock pieces by Tag Number, priced at
 * today's 99.9 rate (editable); the other items keep their prices. ERP-DEV-067: change the
 * employee. The server prices the edit (edit-preview) from the bill's own saved prices, GST
 * rates and exchange; money above the new Net Payable is refunded by mode or kept as credit;
 * an extra amount becomes due. The party never changes (cancel and rebill). */
interface AddedLine { piece: SellablePiece; delivered: boolean; discount_type: "pct" | "amount"; discount_value: string }

function EditDialog({ sale, onClose }: { sale: SaleDetail; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useEditSale(sale.id);
  const keyRef = useRef(newIdempotencyKey());
  const lineBill = sale.discount_mode === "line";
  const [remove, setRemove] = useState<number[]>([]);
  const [mode, setMode] = useState(sale.discount_mode);
  const [pct, setPct] = useState<string | null>(sale.discount_pct);
  const [finalAmt, setFinalAmt] = useState<string | null>(sale.final_amount);
  const [dueDate, setDueDate] = useState<string | null>(sale.due_date);
  const [remark, setRemark] = useState(sale.remark ?? "");
  const [reason, setReason] = useState("");
  const [itemsBack, setItemsBack] = useState(false);
  const [settlement, setSettlement] = useState<"refund" | "credit" | null>(null);
  const [refunds, setRefunds] = useState<PaymentRow[]>([]);
  const [excessSetl, setExcessSetl] = useState<"credit" | "cash" | null>(null);
  const [payoutMode, setPayoutMode] = useState<string>("Cash");
  const [added, setAdded] = useState<AddedLine[]>([]);
  const [scan, setScan] = useState("");
  const [scanning, setScanning] = useState(false);
  const today = dayjs().format("YYYY-MM-DD");
  const ctx = useSaleContext(today);
  const [rate, setRate] = useState<string | null>(null);       // null: today's 99.9 rate
  const silverRate = rate ?? ctx.data?.silver_rate ?? "";
  const [employeeId, setEmployeeId] = useState<number | null>(sale.employee_id ?? null);
  // Owner 2026-12-24 (D4): Sale MC / Sale Value edited for this bill, by product id (kept and added lines). The server
  // prices them (edit-preview); one request once typing pauses.
  const [edits, setEdits] = useState<Record<number, PriceEdit>>({});
  const liveEdits = useDebouncedValue(edits, 350);
  const canReprice = !sale.order_id && sale.repair_charge == null;
  const editing = JSON.stringify(edits) !== JSON.stringify(liveEdits);

  const draft: EditDraft = {
    remove_product_ids: remove, discount_mode: mode,
    discount_pct: mode === "percent" ? pct : null, final_amount: mode === "final" ? finalAmt : null,
    add_lines: added.map((a) => ({
      product_id: a.piece.product_id, delivered: a.delivered,
      ...(lineBill ? { discount_type: a.discount_type, discount_value: a.discount_value || "0" } : {}),
      ...priceEditBody(liveEdits[a.piece.product_id]),
    })),
    reprice: sale.items.filter((i) => i.is_active && !remove.includes(i.product_id) && Object.keys(priceEditBody(liveEdits[i.product_id])).length)
      .map((i) => ({ product_id: i.product_id, ...priceEditBody(liveEdits[i.product_id]) })),
    silver_rate: added.length && silverRate ? silverRate : null,
    employee_id: employeeId !== (sale.employee_id ?? null) ? employeeId : null,
  };

  async function addTag(raw: string) {
    const tag = raw.trim();
    if (!tag) return;
    if (added.some((a) => a.piece.tag_number.toUpperCase() === tag.toUpperCase())
      || sale.items.some((i) => i.is_active && i.tag_number.toUpperCase() === tag.toUpperCase())) {
      message.warning(`${tag} is already on this bill.`); setScan(""); return;
    }
    setScanning(true);
    try {
      const piece = await fetchSellable(tag);
      setAdded((a) => [...a, { piece, delivered: true, discount_type: "pct", discount_value: "" }]);
      setScan("");
      // Owner 2026-12-17 (item 4): an added tag sets the bill discount to No discount so the new
      // totals show at once; another discount can be chosen again. A Final Amount agreed for the
      // old items is entered again (ERP-DEV-070). A line-discount bill keeps its lines' discounts
      // and the added line starts with none.
      if (!lineBill && mode !== "none") {
        setMode("none");
        message.info("Discount set to No discount for the new totals; choose another discount if needed.");
      }
      if (mode === "final") setFinalAmt(null);
      setRefunds([]); setSettlement(null);
    } catch (e) {
      message.error(errorMessage(e));
    } finally {
      setScanning(false);
    }
  }
  const { data: p, isFetching, error } = useEditPreview(sale.id, draft, true);
  const hasTaxDocuments = (useSaleDocuments(sale.id).data?.length ?? 0) > 0;
  const after = new Map((p?.lines ?? []).map((l) => [l.product_id, l]));
  const active = sale.items.filter((i) => i.is_active);
  const moneyExcess = paise(p?.money_excess ?? "0");
  const due = paise(p?.amount_due ?? "0");
  const newExcess = !p?.error && Number(sale.exchange_excess) <= 0 && paise(p?.exchange_excess ?? "0") > 0;
  useEffect(() => {
    if (moneyExcess > 0 && !refunds.length && p) {
      // Prefill refunds from the modes paid, up to the money to give back.
      let left = moneyExcess;
      setRefunds(p.paid_by_mode.map((m) => {
        const amt = Math.min(paise(m.amount), left); left -= amt;
        return { mode: m.mode, amount: formatPaise(amt), reference: "" };
      }).filter((r) => paise(r.amount) > 0));
    }
    if (due > 0 && !dueDate) setDueDate(defaultDueDate(sale.bill_date));
  }, [moneyExcess, due]); // eslint-disable-line react-hooks/exhaustive-deps

  function toggle(pid: number, on: boolean) {
    setRemove((r) => (on ? [...r, pid] : r.filter((x) => x !== pid)));
    // A Final Amount was agreed for the old items: it is entered again for what remains.
    if (on && mode === "final") setFinalAmt(null);
    setRefunds([]); setSettlement(null);
  }

  function setEdit(pid: number, edit: PriceEdit | undefined) {
    setEdits((m) => { const n = { ...m }; if (edit) n[pid] = edit; else delete n[pid]; return n; });
    setRefunds([]); setSettlement(null);
  }

  /** The Sale MC and Sale Value inputs of one line: the edit typed, else the figures the preview gives. */
  function priceCells(pid: number, pricing: string | undefined, mcType: string, disabled: boolean,
    fallback: { sale_mc?: string | null; sale_value?: string }, purchaseValue?: string | null) {
    const x = after.get(pid);
    const e = edits[pid];
    const sv = x?.sale_value ?? fallback.sale_value ?? "";
    const mcShown = e?.field === "mc" ? e.value : x?.sale_mc ?? fallback.sale_mc ?? "";
    const svShown = e?.field === "value" ? e.value : sv;
    return {
      mc: pricing === "calculated"
        ? <Input size="small" style={{ width: 96 }} inputMode="decimal" suffix={mcType} disabled={disabled} value={mcShown ?? ""}
          aria-label="Sale MC" onChange={(ev) => setEdit(pid, { field: "mc", value: ev.target.value })} />
        : "—",
      value: <div>
        <Input size="small" style={{ width: 110 }} inputMode="decimal" prefix="₹" disabled={disabled} value={svShown}
          aria-label="Sale Value" onChange={(ev) => setEdit(pid, { field: "value", value: ev.target.value })} />
        {e && <div style={{ fontSize: 11 }}>Edited · <a onClick={() => setEdit(pid, undefined)}>reset</a></div>}
        {sv && belowCost(paise(sv), purchaseValue) && <Tag color="warning" style={{ marginTop: 2 }}>Below Purchase Value</Tag>}
      </div>,
    };
  }

  function problem(): string | null {
    if (!p) return "Loading…";
    if (editing || isFetching) return "Working out the edited prices…";
    if (p.error) return p.error;
    if (!p.can_edit) return p.blocked[0] ?? "This bill cannot be edited.";
    if (added.length && !(paise(silverRate) > 0)) return "Enter the Silver Rate for the items added (today's 99.9 rate is not set).";
    if (mode === "final" && !(Number(finalAmt) > 0)) return "Enter the Final Amount for the remaining items, or choose another discount.";
    if (p.removed_delivered && !itemsBack) return "Confirm the delivered items taken off are physically back in the shop.";
    const dp = dueDateProblem(dueDate, sale.bill_date, due);
    if (dp) return dp;
    if (moneyExcess > 0 && !settlement) return `₹${fmtMoney(p.money_excess)} paid is more than the new Net Payable: refund it or keep it as credit.`;
    if (settlement === "refund") {
      const rp = editRefundProblems(refunds, moneyExcess, p.paid_by_mode);
      if (rp.length) return rp[0];
    }
    if (newExcess && !excessSetl) return `The exchange is now worth ₹${fmtMoney(p.exchange_excess)} more than the bill: keep it as credit or pay it out.`;
    if (reason.trim().length < 5) return "Enter the reason (min 5 characters).";
    return null;
  }

  async function submit() {
    const pr = problem();
    if (pr) { message.error(pr); return; }
    try {
      const r = await save.mutateAsync({
        key: keyRef.current,
        payload: {
          ...draft, reason: reason.trim(), due_date: due > 0 ? dueDate : null, remark,
          items_returned: itemsBack, settlement: moneyExcess > 0 ? settlement : null,
          refunds: settlement === "refund" ? refunds.filter((x) => paise(x.amount) > 0) : [],
          excess_settlement: newExcess ? excessSetl : null,
          excess_payout_mode: newExcess && excessSetl === "cash" ? payoutMode : "",
        },
      });
      message.success(`Bill ${r.bill_no} updated${remove.length ? `; ${remove.length} item(s) back in stock` : ""}${added.length ? `; ${added.length} item(s) added` : ""}`);
      onClose();
    } catch (e) {
      keyRef.current = newIdempotencyKey();
      message.error(errorMessage(e));
    }
  }

  const row = (label: string, before: string | null, after: string | undefined) => (
    <Descriptions.Item label={label}>
      {before != null && before !== after ? <><s style={{ color: "#94a3b8" }}>₹{fmtMoney(before)}</s> → </> : null}<b>₹{fmtMoney(after ?? "0")}</b>
    </Descriptions.Item>
  );

  return (
    <Modal open width={860} title={`Edit bill ${sale.bill_no}`} onCancel={onClose} onOk={submit} okText="Save Changes"
      okButtonProps={{ loading: save.isPending, disabled: !p || !!p.error || !p.can_edit }}>
      {error && <Alert type="error" showIcon message={errorMessage(error)} />}
      {p && !p.can_edit && !p.error && <Alert type="error" showIcon style={{ marginBottom: 8 }} message="This bill cannot be edited" description={<ul style={{ margin: 0 }}>{p.blocked.map((b) => <li key={b}>{b}</li>)}</ul>} />}
      <Typography.Paragraph type="secondary" style={{ marginBottom: 8 }}>
        Items taken off go back to stock unchanged. The remaining items keep their saved prices; items added are priced at
        the Silver Rate below (default: today's 99.9 rate). The bill keeps its number, header Silver Rate, GST rates and
        exchange; a bill discount is shared again over the lines. {sale.order_id && <b>This bill delivers order {sale.order_no}: its pieces
        keep their final prices, and no other piece can be added. </b>}To change the party, cancel the bill and make a new one.
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 8 }}>
        <span>Employee: <Select showSearch style={{ width: 220 }} placeholder="Employee" value={employeeId ?? undefined} optionFilterProp="label"
          onChange={(v) => setEmployeeId(v)} options={[
            ...(sale.employee_id && !(ctx.data?.employees ?? []).some((e) => e.id === sale.employee_id) ? [{ value: sale.employee_id, label: sale.employee_name ?? "" }] : []),
            ...(ctx.data?.employees ?? []).map((e) => ({ value: e.id, label: `${e.name} (${e.code})` }))]} /></span>
        {!sale.order_id && <Input.Search style={{ width: 280 }} placeholder="Add item: Tag Number" enterButton="Add" loading={scanning}
          value={scan} onChange={(e) => setScan(e.target.value)} onSearch={addTag} />}
        {added.length > 0 && <span>Silver Rate (99.9, ₹/g) for added items: <Input style={{ width: 110 }} value={silverRate}
          placeholder={ctx.data && !ctx.data.silver_rate ? "No rate today" : ""} onChange={(e) => setRate(e.target.value)} /></span>}
      </Space>
      <Table size="small" rowKey="product_id" pagination={false} dataSource={active} style={{ marginBottom: 8 }}
        columns={[
          { title: "Take off", width: 80, render: (_v, l) => <Checkbox checked={remove.includes(l.product_id)} onChange={(e) => toggle(l.product_id, e.target.checked)} /> },
          { title: "Tag", dataIndex: "tag_number" },
          { title: "Item", render: (_v, l) => l.item_name || l.subcategory_name },
          { title: "Amount", align: "right", render: (_v, l) => fmtMoney(l.line_value) },
          ...(canReprice ? [
            { title: <Tooltip title="This bill only; the asset keeps its own. The metal value stays.">Sale MC</Tooltip>, align: "right" as const,
              render: (_v: unknown, l: SaleLine) => priceCells(l.product_id, l.pricing, l.mc_type, remove.includes(l.product_id),
                { sale_mc: l.sale_mc, sale_value: l.sale_value }, l.purchase_value).mc },
            { title: <Tooltip title="This bill only. A calculated item cannot go below its metal value.">Sale Value</Tooltip>, align: "right" as const,
              render: (_v: unknown, l: SaleLine) => priceCells(l.product_id, l.pricing, l.mc_type, remove.includes(l.product_id),
                { sale_mc: l.sale_mc, sale_value: l.sale_value }, l.purchase_value).value },
          ] : []),
          { title: "After edit", align: "right", render: (_v, l) => { const a = after.get(l.product_id); return a ? fmtMoney(a.line_value) : "—"; } },
          { title: "Delivered", render: (_v, l) => (l.delivered ? <Tag color="orange">Delivered</Tag> : <Tag>In shop</Tag>) },
        ]} />
      {added.length > 0 && (
        <Table size="small" rowKey={(a) => a.piece.product_id} pagination={false} dataSource={added} style={{ marginBottom: 8 }}
          title={() => <b>Items added</b>}
          columns={[
            { title: "Tag", render: (_v, a) => a.piece.tag_number },
            { title: "Item", render: (_v, a) => a.piece.item_name },
            { title: "Rate/g (purity pts)", align: "right", render: (_v, a) => { const x = p?.added?.find((y) => y.product_id === a.piece.product_id); return x?.line_rate ? fmtMoney(x.line_rate) : "—"; } },
            { title: "Sale MC", align: "right", render: (_v, a) => priceCells(a.piece.product_id, a.piece.pricing, a.piece.mc_type, false,
              { sale_mc: a.piece.sale_mc, sale_value: p?.added?.find((y) => y.product_id === a.piece.product_id)?.sale_value }, a.piece.purchase_value).mc },
            { title: "Sale Value", align: "right", render: (_v, a) => priceCells(a.piece.product_id, a.piece.pricing, a.piece.mc_type, false,
              { sale_mc: a.piece.sale_mc, sale_value: p?.added?.find((y) => y.product_id === a.piece.product_id)?.sale_value }, a.piece.purchase_value).value },
            ...(lineBill ? [{
              title: "Discount", render: (_v: unknown, a: AddedLine, i: number) => (
                <Space.Compact>
                  <Select size="small" style={{ width: 58 }} value={a.discount_type} options={[{ value: "pct", label: "%" }, { value: "amount", label: "₹" }]}
                    onChange={(v) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, discount_type: v } : x)))} />
                  <Input size="small" style={{ width: 80 }} placeholder="0" value={a.discount_value}
                    onChange={(e) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, discount_value: e.target.value } : x)))} />
                </Space.Compact>
              ),
            }] : []),
            { title: "After edit", align: "right", render: (_v, a) => { const x = after.get(a.piece.product_id); return x ? fmtMoney(x.line_value) : "—"; } },
            { title: "Delivered", render: (_v, a, i) => <Checkbox checked={a.delivered} onChange={(e) => setAdded((xs) => xs.map((x, j) => (j === i ? { ...x, delivered: e.target.checked } : x)))} /> },
            { title: "", render: (_v, _a, i) => <Button size="small" type="link" danger onClick={() => setAdded((xs) => xs.filter((_x, j) => j !== i))}>Remove</Button> },
          ]} />
      )}
      {p?.removed_delivered && <Checkbox checked={itemsBack} onChange={(e) => setItemsBack(e.target.checked)}>Every delivered item taken off is physically back in the shop</Checkbox>}

      {!sale.order_id && <div style={{ marginTop: 12 }}>
        <b>Discount: </b>
        {lineBill ? <Typography.Text type="secondary">line discounts — each remaining line keeps its discount{sale.scheme && Number(sale.scheme.waiver) > 0 ? "; the scheme waiver is worked out again (an added item with 0 discount can be covered)" : ""}.</Typography.Text> : (
          <Space wrap>
            <Select style={{ width: 150 }} value={mode} onChange={(v) => { setMode(v); setRefunds([]); setSettlement(null); }}
              options={[{ value: "none", label: "No discount" }, { value: "percent", label: "Bill %" }, { value: "final", label: "Final Amount" }]} />
            {mode === "percent" && <InputNumber min={0.001} max={100} step={0.5} addonAfter="%" value={pct == null ? null : Number(pct)} onChange={(v) => setPct(v == null ? null : String(v))} />}
            {mode === "final" && <InputNumber min={0.01} prefix="₹" style={{ width: 170 }} value={finalAmt == null ? null : Number(finalAmt)} onChange={(v) => setFinalAmt(v == null ? null : Number(v).toFixed(2))} />}
            {mode === "final" && p && !p.error && <Typography.Text type="secondary">at most ₹{fmtMoney(p.max_final_amount)}</Typography.Text>}
          </Space>
        )}
      </div>}
      {p?.error && <Alert style={{ marginTop: 8 }} type="warning" showIcon message={p.error} />}

      {p && !p.error && (
        <Descriptions size="small" column={2} bordered style={{ marginTop: 12 }} title={isFetching ? "New totals (updating…)" : "New totals"}>
          {row("Subtotal", null, p.subtotal)}
          {row("Discount", null, formatPaise(paise(p.line_discount) + paise(p.bill_discount)))}
          {row("Taxable value", null, p.taxable_value)}
          {row(sale.supply === "inter" ? "IGST" : "CGST + SGST", null, formatPaise(paise(p.cgst) + paise(p.sgst) + paise(p.igst)))}
          {row("Bill Total", p.old_bill_total, p.bill_total)}
          {row("Net Payable", p.old_net_payable, p.net_payable)}
          {Number(sale.order_advance) > 0 && row("Advance used", sale.order_advance ?? null, p.order_advance)}
          {p.scheme_paid != null && row("Savings scheme", p.scheme_before ?? null, p.scheme_paid)}
          {row("Due", p.old_amount_due, p.amount_due)}
          {Number(p.exchange_excess) > 0 && row("Exchange excess", sale.exchange_excess, p.exchange_excess)}
        </Descriptions>
      )}

      {p && !p.error && <PlannedDocuments documents={p.documents} warnings={p.warnings} />}
      {p && !p.error && schemeEditNote(p) && <Alert style={{ marginTop: 8 }} type="info" showIcon message={schemeEditNote(p)}
        description="The scheme use is returned exactly and applied again to the edited bill: never more than before, grams at the bill's own rate. A higher bill is paid in money; the scheme part is never refunded as money or kept as customer credit." />}
      {p && !p.error && Number(p.credit_returned) > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`₹${fmtMoney(p.credit_returned)} of customer credit used on this bill goes back to the customer's credit.`} />}
      {p && !p.error && Number(p.extra_payout) > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`The exchange excess was paid out (${p.excess_payout_mode}): pay out ₹${fmtMoney(p.extra_payout)} more now.`} />}
      {p && !p.error && Number(p.exchange_excess) > 0 && p.excess_settlement === "credit" && Number(sale.exchange_excess) > 0 && <Alert style={{ marginTop: 8 }} type="info" showIcon message={`The exchange excess stays as the ${sale.party_type}'s credit: ₹${fmtMoney(p.exchange_excess)}.`} />}
      {newExcess && p && (
        <div style={{ marginTop: 12 }}>
          <b>The exchange is now worth ₹{fmtMoney(p.exchange_excess)} more than the bill:</b>
          <div><Radio.Group value={excessSetl} onChange={(e) => setExcessSetl(e.target.value)}>
            <Radio value="credit">Keep it as the {sale.party_type}'s credit</Radio>
            <Radio value="cash">Pay it out now</Radio>
          </Radio.Group>
          {excessSetl === "cash" && <Select style={{ width: 160 }} value={payoutMode} onChange={setPayoutMode} options={(p.payout_modes.length ? p.payout_modes : [...PAYOUT_MODES]).map((m) => ({ value: m, label: m }))} />}</div>
        </div>
      )}
      {p && moneyExcess > 0 && (
        <div style={{ marginTop: 12 }}>
          <b>Paid above the new Net Payable: ₹{fmtMoney(p.money_excess)}</b> ({p.paid_by_mode.map((m) => `${m.mode} ₹${fmtMoney(m.amount)}`).join(", ")})
          <div><Radio.Group value={settlement} onChange={(e) => setSettlement(e.target.value)}>
            <Radio value="refund">Refund it now</Radio>
            <Radio value="credit">Keep it as the {sale.party_type}'s credit</Radio>
          </Radio.Group></div>
          {settlement === "refund" && refunds.map((r, i) => (
            <Space key={i} style={{ display: "flex", marginTop: 6 }}>
              <Select style={{ width: 150 }} value={r.mode} options={(p.refund_modes.length ? p.refund_modes : [...MONEY_MODES]).map((m) => ({ value: m, label: m }))}
                onChange={(v) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, mode: v } : x)))} />
              <Input style={{ width: 130 }} prefix="₹" value={r.amount} onChange={(e) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, amount: e.target.value } : x)))} />
              <Input style={{ width: 170 }} placeholder="Reference" value={r.reference} onChange={(e) => setRefunds((rs) => rs.map((x, j) => (j === i ? { ...x, reference: e.target.value } : x)))} />
            </Space>
          ))}
        </div>
      )}

      <Space style={{ marginTop: 12 }} wrap>
        {due > 0 && <span>Due Date: <DatePicker format="DD-MM-YYYY" value={dueDate ? dayjs(dueDate) : null} allowClear={false}
          disabledDate={(d) => d.isBefore(dayjs(sale.bill_date), "day")} onChange={(d) => setDueDate(d ? d.format("YYYY-MM-DD") : null)} /></span>}
      </Space>
      <Input.TextArea style={{ marginTop: 8 }} rows={1} placeholder="Remark" maxLength={500} value={remark} onChange={(e) => setRemark(e.target.value)} />
      <Input.TextArea style={{ marginTop: 8 }} rows={2} placeholder="Reason for the edit (required, min 5 characters)" maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
      {!hasTaxDocuments && <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 0, fontSize: 12 }}>
        The reprinted invoice is marked “Revised on {dayjs().format("DD-MM-YYYY")}”. Under GST a reduced bill may need a credit note
        instead of a revised invoice: the ERP decides this once the GST register has started.
      </Typography.Paragraph>}
    </Modal>
  );
}
