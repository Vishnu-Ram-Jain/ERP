/**
 * The Tagging screen for an Order ID: the order's details, its items in place of purchase lines, and the
 * dialog that tags pieces bought directly for the order (cost and payment with them). Pieces of a recorded
 * purchase use the normal purchase tagging; a piece in stock is only reserved. The same checks as purchase
 * tagging; the server decides, and moves the order on by itself.
 */
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Alert, App, Button, Card, Col, Descriptions, Dropdown, Input, InputNumber, Modal, Row, Select, Space, Table, Tooltip, Typography } from "antd";
import { CopyOutlined, DeleteOutlined, DownOutlined, PlusOutlined, RedoOutlined, TagsOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { newIdempotencyKey, suggestTagNumbers } from "@/features/inventory/api";
import { SALE_MC_TYPES, SALE_WASTAGE_TYPES } from "@/features/inventory/pieceCharges";
import { SALE_RATE_HELP } from "@/features/inventory/purchaseValue";
import { PendingTagAlerts, PieceClassSelect, num, tagModalFooter, type PendingTagProps } from "@/features/inventory/tagModalParts";
import type { PendingTagOperation, TagPayload } from "@/features/inventory/tagOperations";
import { checkTagQuantity } from "@/features/inventory/tagQuantity";
import { classProblem, saleMcProblem, type PieceClass } from "@/features/inventory/tagRows";
import { useRegisterState } from "@/features/gst/api";
import { billBody, billProblems, billTotal, type GstBill, withTax } from "@/features/gst/creditRules";
import { GstBillFields } from "@/features/gst/GstBillFields";
import { useCategoryOptions, useSubcategoryOptions } from "@/features/products/api";
import { formatPaise, paise, type PaymentRow } from "@/features/sales/saleRules";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useOrderWrite, type OrderDetail, type OrderItem } from "./api";
import { cleanRows, MoneyRows, OrderStatusTag } from "./OrderParts";
import { DealerSelect } from "./OrderViewPage";
import { itemText, moneyRowProblems } from "./orderRules";
import { PurityInput } from "@/components/PurityInput";

const lbl = (t: ReactNode) => <label style={{ fontSize: 12, color: "#475569", display: "block" }}>{t}</label>;
const left = (i: OrderItem) => Math.max(i.qty - i.reserved_qty, 0);

export function OrderTagging({ order, blocked, pendingFor, openItemId, onOpenItem, purchaseItemId, onFromPurchase, onRun, recovery }: {
  order: OrderDetail; blocked: boolean; pendingFor: (itemId: number) => PendingTagOperation | null;
  openItemId: number | null; onOpenItem: (id: number | null) => void;
  purchaseItemId: number | null; onFromPurchase: (itemId: number) => void;
  onRun: (payload: TagPayload) => Promise<boolean>;
  recovery: Omit<PendingTagProps, "pendingOp" | "onClose">;
}) {
  const [linkItem, setLinkItem] = useState<OrderItem | null>(null);
  const items = order.items.filter((i) => i.is_active);
  const open = items.find((i) => i.id === openItemId) ?? null;
  const taggable = order.status === "in_progress";
  return (
    <>
      <Card size="small" style={{ marginBottom: 14 }}>
        <Descriptions size="small" column={{ xs: 1, sm: 1, md: 2, lg: 2, xl: 4, xxl: 4 }}>
          <Descriptions.Item label="Order ID"><Space><b>{order.order_no}</b><OrderStatusTag status={order.status} /></Space></Descriptions.Item>
          <Descriptions.Item label="Customer">{order.customer_name} · {order.customer_mobile}</Descriptions.Item>
          <Descriptions.Item label="Expected Delivery"><b>{fmtDate(order.delivery_date)}</b></Descriptions.Item>
          <Descriptions.Item label="Tagged"><span><b>{order.tagged} of {order.qty}</b>, {order.qty - order.tagged} left</span></Descriptions.Item>
        </Descriptions>
        {!taggable && <Alert type="warning" showIcon style={{ marginTop: 8 }} message={order.status === "ordered"
          ? "Start Processing on the order page before tagging." : "This order cannot be tagged now: only an order In Progress can."} />}
      </Card>
      <Card size="small" title="Order items — Tag the pieces of each item" style={{ marginBottom: 14 }}>
        <Table<OrderItem> rowKey="id" size="small" pagination={false} dataSource={items} scroll={{ x: "max-content" }}
          onRow={(i) => ({ style: i.id === purchaseItemId ? { background: "#fdf8ec" } : undefined })} columns={[
            { title: "Item", render: (_v, i) => <div><b>{i.label}</b><div style={{ fontSize: 12, color: "#94a3b8" }}>{i.category_name} / {i.subcategory_name}</div></div> },
            { title: "Purity", render: (_v, i) => i.purity_label || "—" },
            { title: "Approx. wt/pc", align: "right", render: (_v, i) => (i.approx_wt ? Number(i.approx_wt).toFixed(3) : "—") },
            { title: "Size", render: (_v, i) => i.size || "—" },
            { title: "Instructions", render: (_v, i) => i.instructions || "—" },
            { title: "Ordered", align: "right", dataIndex: "qty" },
            { title: "Tagged", align: "right", dataIndex: "reserved_qty" },
            { title: "Remaining", align: "right", render: (_v, i) => <b style={{ color: left(i) ? "#b4433b" : "#94a3b8" }}>{left(i)}</b> },
            { title: "Action", fixed: "right", width: 120, render: (_v, i) => {
              if (pendingFor(i.id)) return <Button size="small" danger icon={<RedoOutlined />} onClick={() => onOpenItem(i.id)}>Resolve</Button>;
              const off = blocked || !taggable || left(i) === 0;
              return (
                <Dropdown trigger={["click"]} disabled={off} menu={{ items: [
                  { key: "direct", label: "Tag — bought directly for this order" },
                  { key: "purchase", label: "Tag from a recorded purchase" },
                  { key: "link", label: "Reserve a piece already in stock" },
                ], onClick: ({ key }) => (key === "direct" ? onOpenItem(i.id) : key === "purchase" ? onFromPurchase(i.id) : setLinkItem(i)) }}>
                  <Button size="small" type="primary" ghost icon={<TagsOutlined />} disabled={off}>Tag <DownOutlined /></Button>
                </Dropdown>);
            } },
          ]} />
      </Card>
      {open && <OrderTagModal key={open.id} order={order} item={open} pendingOp={pendingFor(open.id)} onRun={onRun} {...recovery}
        incompatibleAck={recovery.incompatibleAck && pendingFor(open.id)?.incompatible?.storageKey === recovery.incompatibleAck.storageKey ? recovery.incompatibleAck : null}
        onClose={() => onOpenItem(null)} />}
      {linkItem && <LinkModal order={order} item={linkItem} onClose={() => setLinkItem(null)} />}
    </>
  );
}

interface PieceRow extends PieceClass {
  key: number; gross_wt: number; saleMc: number; saleMcType: string; saleWst: number; saleWstType: string; saleRate: number; cost: string;
}
let nextRow = 1;

function OrderTagModal({ order, item, onRun, ...pending }: PendingTagProps & {
  order: OrderDetail; item: OrderItem; onRun: (payload: TagPayload) => Promise<boolean>;
}) {
  const { pendingOp, onClose } = pending;
  const { message } = App.useApp();
  const { can } = useAuth();
  const subs = useSubcategoryOptions().data ?? [];
  // Typed Purity (owner 2026-12-22): matched to the purity of the item's Category product type.
  const categories = useCategoryOptions().data ?? [];
  const productTypeId = categories.find((c) => c.id === item.category_id)?.product_type?.id ?? null;
  const [purityError, setPurityError] = useState("");
  const max = left(item);
  const byPiece = item.transaction_type === "piece";
  const cls: PieceClass = { category_id: item.category_id, subcategory_id: item.subcategory_id, section_id: null };
  const newRow = (): PieceRow => ({ key: nextRow++, ...cls, gross_wt: 0, saleMc: 0, saleMcType: "/gm", saleWst: 0, saleWstType: "%", saleRate: 0, cost: "" });
  const [rows, setRows] = useState<PieceRow[]>(() => Array.from({ length: byPiece ? 1 : Math.max(Math.min(max, 3), 1) }, newRow));
  const [purityId, setPurityId] = useState<number | null>(item.purity_id);
  const [qty, setQty] = useState<number | null>(max);
  const [salePrice, setSalePrice] = useState<number | null>(null);
  const [paidTo, setPaidTo] = useState(order.maker_name);
  const [dealer, setDealer] = useState<number | null>(order.maker_dealer_id);
  const [money, setMoney] = useState<PaymentRow[]>([{ mode: "Cash", amount: "", reference: "" }]);
  const [touched, setTouched] = useState(false);
  const set = (key: number, patch: Partial<PieceRow>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const one = rows[0];

  const q = checkTagQuantity(qty, max);
  const costOf = (r: PieceRow) => (paise(r.cost) > 0 ? paise(r.cost) : 0);
  const total = byPiece ? costOf(one) * (q.ok ? q.quantity : 0) : rows.reduce((s, r) => s + costOf(r), 0);
  // The pieces cost the value without GST; what is paid is the whole bill (GST Phase 2).
  const day = dayjs().format("YYYY-MM-DD");
  const shopState = useRegisterState().data?.shop_state ?? "";
  const [bill, setBill] = useState<GstBill | null>(null);
  const [billTried, setBillTried] = useState(false);
  useEffect(() => { setBill((b) => (b && paise(b.taxable) !== total ? withTax({ ...b, taxable: formatPaise(total) }, shopState) : b)); }, [total, shopState]);
  const due = bill ? paise(billTotal(bill)) : total;
  const billErrors = bill ? billProblems(bill, shopState, null, day) : {};
  if (bill && paise(bill.taxable) !== total) billErrors.taxable = `Must be the pieces' cost (${formatPaise(total)})`;
  // A single payment follows the total until its amount is typed over.
  const payments = touched ? money : [{ ...money[0], amount: due ? formatPaise(due) : "" }];
  const changeMoney = (next: PaymentRow[]) => {
    if (next.length !== payments.length || next.some((r, i) => r.amount !== payments[i].amount)) setTouched(true);
    setMoney(next);
  };

  function problem(): string | null {
    if (byPiece) {
      if (!q.ok) return q.message;
      const c = classProblem(one, subs);
      if (c) return c;
      if (!(num(salePrice) > 0)) return "Enter the Sale Piece Price (greater than 0).";
      if (!costOf(one)) return "Enter the purchase cost of one piece, without GST (greater than 0).";
    } else {
      if (rows.length > max) return `Only ${max} piece(s) are left to tag.`;
      if (!purityId) return purityError || "Enter the Purity.";
      for (const [n, r] of rows.entries()) {
        const at = rows.length > 1 ? `Piece ${n + 1}: ` : "";
        const p = classProblem(r, subs, at) ?? (num(r.gross_wt) > 0 ? null : `${at}enter the actual Gross Weight.`)
          ?? saleMcProblem(r.saleMc, r.saleRate, at) ?? (costOf(r) ? null : `${at}enter its purchase cost, without GST (greater than 0).`);
        if (p) return p;
      }
    }
    if (!paidTo.trim() && !dealer) return "Enter who was paid.";
    if (Object.keys(billErrors).length) return "Correct the GST bill.";
    return moneyRowProblems(payments, "The payments", due)[0] ?? null;
  }

  async function save() {
    if (pendingOp?.conflict || pendingOp?.incompatible) return;                  // never re-sent
    if (pendingOp) { if (await onRun(pendingOp.payload)) onClose(); return; }
    setBillTried(true);
    const p = problem();
    if (p) { message.error(p, 6); return; }
    const done = await onRun({
      receipt_no: order.order_no, purchase_item_id: item.id, transaction_type: item.transaction_type,
      paid_to: paidTo.trim(), dealer_id: dealer, payments: cleanRows(payments), ...(bill ? { gst_bill: billBody(bill) } : {}),
      ...(byPiece ? {
        quantity: q.ok ? q.quantity : 0, category_id: one.category_id, subcategory_id: one.subcategory_id, section_id: one.section_id,
        sale_price: String(salePrice), unit_cost: one.cost,
      } : {
        purity_id: purityId,
        items: rows.map((r) => ({
          gross_wt: String(r.gross_wt), sale_mc: String(r.saleMc), sale_mc_type: r.saleMcType, sale_wastage: String(r.saleWst),
          sale_wastage_type: r.saleWstType, sale_price: String(r.saleRate), category_id: r.category_id, subcategory_id: r.subcategory_id,
          section_id: r.section_id, cost: r.cost,
        })),
      }),
    });
    if (done) onClose();
  }

  const nInput = (r: PieceRow, key: "gross_wt" | "saleMc" | "saleWst" | "saleRate", label: string, width: number, step = 1) =>
    <InputNumber min={0} step={step} aria-label={label} style={{ width }} value={r[key]} onChange={(v) => set(r.key, { [key]: num(v) })} />;
  const typeSelect = (r: PieceRow, key: "saleMcType" | "saleWstType", options: readonly string[]) =>
    <Select style={{ width: 78 }} value={r[key]} onChange={(v) => set(r.key, { [key]: v })} options={options.map((x) => ({ value: x, label: x }))} />;
  const pick = (r: PieceRow, part: keyof PieceClass, width: number | string) => <PieceClassSelect cls={r} part={part} width={width} onChange={(c) => set(r.key, c)} />;

  return (
    <Modal open width={byPiece ? 900 : 1280} title={`Tag for ${order.order_no} — ${itemText(item)}`} onCancel={onClose} footer={tagModalFooter(pending, save)}>
      <PendingTagAlerts pendingOp={pendingOp} incompatibleAck={pending.incompatibleAck} />
      {!pendingOp && <>
        <Space size="large" wrap style={{ marginBottom: 10 }}>
          <span>Ordered: <b>{item.qty}</b></span><span>Tagged: <b>{item.reserved_qty}</b></span><span>Remaining: <b style={{ color: "#b4433b" }}>{max}</b></span>
          {item.approx_wt && <span style={{ color: "#64748b" }}>Approx. {Number(item.approx_wt).toFixed(3)} g each (enter the actual weight)</span>}
          {item.instructions && <span style={{ color: "#64748b" }}>Instructions: {item.instructions}</span>}
        </Space>
        {byPiece ? (
          <Card size="small" title="Piece Details" style={{ marginBottom: 12 }}>
            <Row gutter={[12, 10]}>
              <Col xs={12} md={6}>{lbl("Pieces to tag *")}<InputNumber style={{ width: "100%" }} aria-label="Pieces to tag" value={qty} status={q.ok ? undefined : "error"} onChange={(v) => setQty(typeof v === "number" ? v : null)} /></Col>
              <Col xs={12} md={6}>{lbl("Sale Piece Price *")}<InputNumber min={0} prefix="₹" aria-label="Sale Piece Price" style={{ width: "100%" }} value={salePrice} onChange={(v) => setSalePrice(typeof v === "number" ? v : null)} /></Col>
              <Col xs={12} md={6}>{lbl("Purchase Cost per piece * (without GST)")}<Input prefix="₹" inputMode="decimal" aria-label="Cost per piece" value={one.cost} onChange={(e) => set(one.key, { cost: e.target.value })} /></Col>
              <Col xs={12} md={6}>{lbl("Total purchase cost")}<div style={{ lineHeight: "32px", fontWeight: 700 }}>₹{fmtMoney(formatPaise(total))}</div></Col>
              <Col xs={24} md={8}>{lbl("Category *")}{pick(one, "category_id", "100%")}</Col>
              <Col xs={24} md={8}>{lbl("Subcategory *")}{pick(one, "subcategory_id", "100%")}</Col>
              <Col xs={24} md={8}>{lbl("Section *")}{pick(one, "section_id", "100%")}</Col>
            </Row>
          </Card>
        ) : (
          <Card size="small" style={{ marginBottom: 12 }} title="Weight Details — one row per piece"
            extra={<Space><span>Purity *</span><PurityInput style={{ width: 170 }} value={purityId} productTypeId={productTypeId} onChange={setPurityId} onError={setPurityError} /></Space>}>
            <Table<PieceRow> rowKey="key" size="small" pagination={false} dataSource={rows} scroll={{ x: "max-content" }} columns={[
              { title: "#", width: 36, render: (_v, _r, i) => i + 1 },
              { title: "Category *", render: (_v, r) => pick(r, "category_id", 118) },
              { title: "Subcategory *", render: (_v, r) => pick(r, "subcategory_id", 118) },
              { title: "Section *", render: (_v, r) => pick(r, "section_id", 105) },
              { title: "G.Wt *", render: (_v, r) => nInput(r, "gross_wt", "Gross Weight", 88, 0.001) },
              { title: "Sale MC *", render: (_v, r) => nInput(r, "saleMc", "Sale MC", 80) },
              { title: "Sale MC Type", render: (_v, r) => typeSelect(r, "saleMcType", SALE_MC_TYPES) },
              { title: "Sale Wst", render: (_v, r) => nInput(r, "saleWst", "Sale Wastage", 72, 0.001) },
              { title: "Sale Wst Type", render: (_v, r) => typeSelect(r, "saleWstType", SALE_WASTAGE_TYPES) },
              { title: <Tooltip title={SALE_RATE_HELP}>Sale Value</Tooltip>, render: (_v, r) => nInput(r, "saleRate", "Sale Value", 90) },
              { title: <Tooltip title="What this one piece cost the shop, without GST. It becomes its Purchase Value.">Purchase Cost *</Tooltip>, render: (_v, r) => <Input style={{ width: 105 }} prefix="₹" inputMode="decimal" aria-label="Purchase cost of this piece" value={r.cost} onChange={(e) => set(r.key, { cost: e.target.value })} /> },
              { title: "", width: 40, render: (_v, r) => <Button size="small" danger type="text" aria-label="Remove piece" disabled={rows.length < 2} icon={<DeleteOutlined />} onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))} /> },
            ]} />
            <Space style={{ marginTop: 10 }} wrap>
              <Button icon={<PlusOutlined />} disabled={rows.length >= max} onClick={() => setRows((rs) => [...rs, newRow()])}>Add Piece ({rows.length}/{max})</Button>
              {rows.length > 1 && <Button icon={<CopyOutlined />} onClick={() => setRows((rs) => rs.map((r) => ({ ...rs[0], key: r.key, gross_wt: r.gross_wt })))}>Copy piece 1 to all (not the weight)</Button>}
              <span>Total cost of {rows.length} piece(s): <b>₹{fmtMoney(formatPaise(total))}</b></span>
            </Space>
          </Card>
        )}
        <GstBillFields value={bill} onChange={setBill} errors={billTried ? billErrors : {}} entryDate={day}
          start={{ supplier_name: paidTo, invoice_date: day, taxable: formatPaise(total), rate: "3" }} />
        <Card size="small" title="Payment for these pieces">
          <Row gutter={[12, 10]}>
            <Col xs={24} md={8}>{lbl("Paid to *")}<Input maxLength={200} aria-label="Paid to" placeholder="Person or shop" value={paidTo} onChange={(e) => setPaidTo(e.target.value)} />
              <div style={{ marginTop: 8 }}><DealerSelect enabled={can("dealer:read")} value={dealer} onChange={setDealer} /></div></Col>
            <Col xs={24} md={16}>{lbl(`Paid now * (exactly ₹${fmtMoney(formatPaise(due))}${bill ? ", with GST" : ""})`)}<MoneyRows rows={payments} onChange={changeMoney} fill={due} /></Col>
          </Row>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
            Saved in the Day Book against {order.order_no}. Do not enter it again as an expense or a purchase. If it is not fully paid now,
            record a purchase and use “Tag from a recorded purchase” instead.
          </Typography.Paragraph>
        </Card>
      </>}
    </Modal>
  );
}

/** Reserve a piece already in stock: it keeps its Tag Number, source and cost; nothing is paid. */
function LinkModal({ order, item, onClose }: { order: OrderDetail; item: OrderItem; onClose: () => void }) {
  const { message } = App.useApp();
  const write = useOrderWrite();
  const [tag, setTag] = useState("");
  const key = useRef(newIdempotencyKey());
  async function save() {
    try {
      const o = await write.mutateAsync({ path: `/${order.id}/link`, body: { order_item_id: item.id, tag_number: tag.trim() }, key: key.current });
      message.success(`${tag.trim()} reserved for ${order.order_no}${o.status === "ready" ? ", which is now Ready to Deliver" : ""}`);
      onClose();
    } catch (e) {
      if ((e as { response?: unknown }).response) key.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }
  return (
    <Modal open title={`Reserve a piece for: ${itemText(item)}`} onCancel={onClose} onOk={save} okText="Reserve" confirmLoading={write.isPending} okButtonProps={{ disabled: !tag.trim() }}>
      <TypeAheadInput value={tag} onChange={setTag} placeholder="Scan or type the Tag Number" queryKey={["order-link-tag"]}
        fetchSuggestions={(q, signal) => suggestTagNumbers(q, "in_stock", signal)} />
      <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
        The piece keeps its Tag Number, source and cost. It cannot be sold to anyone else while it is reserved.
      </Typography.Paragraph>
    </Modal>
  );
}
