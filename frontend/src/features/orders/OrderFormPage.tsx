/** /products/orders/add and /products/orders/:id/edit. Every order, New or Repair, needs an advance above ₹0 (owner's
 *  final review 2026-12-22). An edit never touches money, and the Order Type never changes. */
import { useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Alert, App, Button, Card, Col, DatePicker, Input, InputNumber, Row, Segmented, Select, Space, Tooltip, Typography, Upload } from "antd";
import { DeleteOutlined, PlusOutlined, PrinterOutlined, SaveOutlined, UploadOutlined, UserAddOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { CustomerPicker, NewCustomerModal, type Party } from "@/features/customers/CustomerPicker";
import { employeeChoices, useEmployeeOptions } from "@/features/employees/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { subcategoriesFor } from "@/features/inventory/tagRows";
import { useCategoryOptions, useSubcategoryOptions } from "@/features/products/api";
import { formatPaise, paise, type PaymentRow } from "@/features/sales/saleRules";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { uploadOrderPhoto, useInvalidateOrders, useOrder, useOrderWrite, type OrderItem } from "./api";
import { cleanRows, MoneyRows } from "./OrderParts";
import { moneyRowProblems, ORDER_TYPE, rowsTotal, type OrderType } from "./orderRules";
import { PurityInput } from "@/components/PurityInput";

interface ItemDraft {
  key: number; id: number | null; tagged: number; description: string; transaction_type: "gm" | "piece";
  category_id: number | null; subcategory_id: number | null; purity_id: number | null; size: string; qty: number | null;
  approx_wt: string; estimate: string; instructions: string;
}
let nextKey = 1;
const blank = (): ItemDraft => ({ key: nextKey++, id: null, tagged: 0, description: "", transaction_type: "gm", category_id: null,
  subcategory_id: null, purity_id: null, size: "", qty: 1, approx_wt: "", estimate: "", instructions: "" });
const fromItem = (i: OrderItem): ItemDraft => ({ key: nextKey++, id: i.id, tagged: i.reserved_qty, description: i.description,
  transaction_type: i.transaction_type, category_id: i.category_id, subcategory_id: i.subcategory_id, purity_id: i.purity_id,
  size: i.size, qty: i.qty, approx_wt: i.approx_wt ?? "", estimate: i.estimate, instructions: i.instructions });
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;

export function OrderFormPage() {
  const { id } = useParams();
  const orderId = id ? Number(id) : undefined;
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message } = App.useApp();
  const { data: order } = useOrder(orderId);
  const [customer, setCustomer] = useState<Party | null>(null);
  const [newCustomer, setNewCustomer] = useState(false);
  const [delivery, setDelivery] = useState<string | null>(null);
  const [employeeId, setEmployeeId] = useState<number | null>(null);
  const [remark, setRemark] = useState("");
  const [items, setItems] = useState<ItemDraft[]>(() => [blank()]);
  const [payments, setPayments] = useState<PaymentRow[]>([{ mode: "Cash", amount: "", reference: "" }]);
  const [photo, setPhoto] = useState<File | null>(null);
  const [tried, setTried] = useState(false);
  const [newType, setNewType] = useState<OrderType>("new");
  const orderType: OrderType = orderId ? order?.order_type ?? "new" : newType;
  const isRepair = orderType === "repair";
  const keyRef = useRef(newIdempotencyKey());
  const write = useOrderWrite();
  const refresh = useInvalidateOrders();
  const categories = useCategoryOptions();
  const subs = useSubcategoryOptions().data ?? [];
  // Typed Purity (owner 2026-12-22): matched to the purity of the item's Category product type.
  const typeOf = (categoryId: number | null) =>
    (categories.data ?? []).find((c) => c.id === categoryId)?.product_type?.id ?? null;
  const [purityErrors, setPurityErrors] = useState<Record<number, string>>({});
  const employees = useEmployeeOptions(true);
  const loaded = useRef(false);
  useEffect(() => {
    if (!order || loaded.current) return;
    loaded.current = true;
    setDelivery(order.delivery_date); setEmployeeId(order.employee_id); setRemark(order.remark); setItems(order.items.filter((i) => i.is_active).map(fromItem));
  }, [order]);

  const set = (key: number, patch: Partial<ItemDraft>) => setItems((xs) => xs.map((x) => (x.key === key ? { ...x, ...patch } : x)));
  const estimate = items.reduce((s, i) => s + (paise(i.estimate) > 0 ? paise(i.estimate) : 0), 0);
  const advance = rowsTotal(payments);
  const today = dayjs().format("YYYY-MM-DD");
  const payProblems = orderId ? [] : moneyRowProblems(payments, "the advance");

  function problem(): string | null {
    if (!orderId && !customer) return "Select the customer.";
    if (!delivery) return "Choose the expected delivery date.";
    if (!items.length) return "Add at least one item.";
    for (const [n, i] of items.entries()) {
      const at = `Item ${n + 1}: `;
      if (!i.category_id) return `${at}choose the Category.`;
      if (!i.subcategory_id) return `${at}choose the Subcategory.`;
      if (i.transaction_type === "gm" && purityErrors[i.key]) return `${at}${purityErrors[i.key]}.`;
      if (!i.qty || i.qty < 1) return `${at}enter the quantity.`;
      if (i.qty < i.tagged) return `${at}${i.tagged} piece(s) are already tagged; release one on the order page before reducing the quantity.`;
      if (!(paise(i.estimate) > 0)) return `${at}enter the estimated price.`;
      if (i.approx_wt && !(Number(i.approx_wt) > 0)) return `${at}the approx. weight must be greater than 0.`;
    }
    return payProblems[0] ?? null;
  }

  async function save(print: boolean) {
    setTried(true);
    const p = problem();
    if (p) { message.error(p); return; }
    const body = {
      delivery_date: delivery, employee_id: employeeId, remark,
      items: items.map((i) => ({
        ...(i.id ? { id: i.id } : {}), description: i.description, transaction_type: i.transaction_type, category_id: i.category_id,
        subcategory_id: i.subcategory_id, purity_id: i.transaction_type === "gm" ? i.purity_id : null, size: i.size, qty: i.qty,
        approx_wt: i.transaction_type === "gm" && i.approx_wt ? i.approx_wt : null, estimate: i.estimate, instructions: i.instructions,
      })),
      ...(orderId ? { maker_dealer_id: order?.maker_dealer_id ?? null, maker_name: order?.maker_name ?? "", progress_note: order?.progress_note ?? "" }
        : { customer_id: customer!.id, order_type: orderType, payments: cleanRows(payments) }),
    };
    try {
      const o = await write.mutateAsync({ path: orderId ? `/${orderId}` : "", body, key: keyRef.current, method: orderId ? "put" : "post" });
      if (photo) {
        try { await uploadOrderPhoto(o.id, photo); refresh(); }
        catch (e) { message.warning(`The order is saved, but its photo was not: ${errorMessage(e)}`, 8); }
      }
      message.success(orderId ? `Order ${o.order_no} updated` : `Order ${o.order_no} saved`);
      if (print) window.open(`/products/orders/${o.id}/print`, "_blank");
      navigate(`/products/orders/${o.id}`);
    } catch (e) {
      // Refused by the server: corrected and sent again as a new request. No answer: the same request is
      // sent again under its key, so it can never be saved twice.
      if ((e as { response?: unknown }).response) keyRef.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }

  const bad = (v: unknown) => (tried && !v ? "error" as const : undefined);
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Sales / Product Orders / {orderId ? "Edit" : "New"}</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{orderId ? `Edit Order ${order?.order_no ?? ""}` : isRepair ? "New Repair Order" : "New Product Order"}</Typography.Title>
      </div>
      <Card size="small" style={{ marginBottom: 12 }} loading={Boolean(orderId) && !order}>
        <Row gutter={[16, 12]}>
          <Col xs={24}>
            <L>Order Type</L>
            {orderId ? <b>{ORDER_TYPE[orderType].label}</b> : (
              <Segmented value={newType} onChange={(v) => setNewType(v as OrderType)}
                options={[{ value: "new", label: "New (made for the customer)" }, { value: "repair", label: "Repair (customer's own item)" }]} />
            )}
            {isRepair && <div style={{ fontSize: 12, color: "#64748b", marginTop: 4 }}>A repair is never tagged and adds nothing to stock. When the work is done, Bill Repair records the Amount Charged with 18% GST.</div>}
          </Col>
          <Col xs={24} lg={8}>
            <L>Customer *</L>
            {orderId ? <b>{order?.customer_name} · {order?.customer_mobile}</b> : (
              <Space.Compact style={{ width: "100%" }}>
                <CustomerPicker value={customer} onChange={setCustomer} />
                {can("customer:create") && <Tooltip title="New Customer"><Button icon={<UserAddOutlined />} aria-label="New Customer" onClick={() => setNewCustomer(true)} /></Tooltip>}
              </Space.Compact>
            )}
          </Col>
          <Col xs={12} lg={5}>
            <L>Expected Delivery Date *</L>
            <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={delivery ? dayjs(delivery) : null} status={bad(delivery)}
              disabledDate={(d) => d.format("YYYY-MM-DD") < today} onChange={(d) => setDelivery(d ? d.format("YYYY-MM-DD") : null)} />
          </Col>
          <Col xs={12} lg={5}>
            <L>Employee</L>
            <Select showSearch allowClear style={{ width: "100%" }} optionFilterProp="label" placeholder="Who took the order" value={employeeId ?? undefined}
              onChange={(v) => setEmployeeId(v ?? null)} options={employeeChoices(employees.data, order && { id: order.employee_id, name: order.employee_name })} />
          </Col>
          <Col xs={24} lg={6}>
            <L>Photo or design</L>
            <Upload accept="image/*" maxCount={1} beforeUpload={(f) => { setPhoto(f); return false; }} onRemove={() => { setPhoto(null); }}
              fileList={photo ? [{ uid: "1", name: photo.name }] : []}>
              <Button icon={<UploadOutlined />}>{order?.has_photo ? "Replace photo" : "Add photo"}</Button>
            </Upload>
          </Col>
        </Row>
      </Card>

      {items.map((i, n) => (
        <Card key={i.key} size="small" style={{ marginBottom: 12 }} title={`Item ${n + 1}${i.tagged ? ` · ${i.tagged} tagged` : ""}`}
          extra={items.length > 1 && <Tooltip title={i.tagged ? "Release its tagged pieces first" : ""}><Button size="small" type="text" danger disabled={i.tagged > 0} icon={<DeleteOutlined />} onClick={() => setItems((xs) => xs.filter((x) => x.key !== i.key))}>Remove</Button></Tooltip>}>
          <Row gutter={[12, 10]}>
            <Col xs={24} md={8}><L>Description</L><Input maxLength={200} placeholder="e.g. Ladies ring, floral" value={i.description} onChange={(e) => set(i.key, { description: e.target.value })} /></Col>
            <Col xs={12} md={5}><L>Category *</L>
              <Select showSearch style={{ width: "100%" }} optionFilterProp="label" aria-label="Category" status={bad(i.category_id)} value={i.category_id ?? undefined}
                onChange={(v) => set(i.key, { category_id: v, subcategory_id: null })} options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))} /></Col>
            <Col xs={12} md={5}><L>Subcategory *</L>
              <Select showSearch style={{ width: "100%" }} optionFilterProp="label" aria-label="Subcategory" status={bad(i.subcategory_id)} value={i.subcategory_id ?? undefined}
                onChange={(v) => set(i.key, { subcategory_id: v })} options={subcategoriesFor(subs, i.category_id).map((s) => ({ value: s.id, label: s.name }))} /></Col>
            <Col xs={24} md={6}><L>Sold</L>
              <Segmented block value={i.transaction_type} disabled={i.tagged > 0} onChange={(v) => set(i.key, { transaction_type: v as "gm" | "piece" })}
                options={[{ value: "gm", label: "By weight" }, { value: "piece", label: "By piece" }]} /></Col>
            {i.transaction_type === "gm" && <>
              <Col xs={12} md={4}><L>Purity</L>
                <PurityInput value={i.purity_id} productTypeId={typeOf(i.category_id)} onChange={(v) => set(i.key, { purity_id: v })}
                  onError={(msg) => setPurityErrors((e) => (e[i.key] === msg ? e : { ...e, [i.key]: msg }))} /></Col>
              <Col xs={12} md={4}><L>Approx. weight / piece (g)</L><Input inputMode="decimal" value={i.approx_wt} onChange={(e) => set(i.key, { approx_wt: e.target.value })} /></Col>
            </>}
            <Col xs={12} md={4}><L>Size / dimensions</L><Input maxLength={60} value={i.size} onChange={(e) => set(i.key, { size: e.target.value })} /></Col>
            <Col xs={12} md={3}><L>Quantity *</L><InputNumber style={{ width: "100%" }} aria-label="Quantity" min={1} precision={0} status={bad(i.qty)} value={i.qty} onChange={(v) => set(i.key, { qty: v })} /></Col>
            <Col xs={12} md={5}><L>Estimated price * (all {i.qty ?? ""} pcs)</L><Input prefix="₹" inputMode="decimal" aria-label="Estimated price" status={bad(paise(i.estimate) > 0)} value={i.estimate} onChange={(e) => set(i.key, { estimate: e.target.value })} /></Col>
            <Col xs={24}><L>Special instructions</L><Input maxLength={1000} value={i.instructions} onChange={(e) => set(i.key, { instructions: e.target.value })} /></Col>
          </Row>
        </Card>
      ))}
      <Button icon={<PlusOutlined />} style={{ marginBottom: 12 }} onClick={() => setItems((xs) => [...xs, blank()])}>Add Item</Button>

      <Row gutter={12}>
        <Col xs={24} lg={14}>
          {!orderId && (
            <Card size="small" title="Advance received *" style={{ marginBottom: 12 }}>
              <MoneyRows rows={payments} onChange={setPayments} problems={tried ? payProblems : []} />
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
                {isRepair ? "Any amount above ₹0, recorded as an advance for a repair service. The amount entered is the amount collected; at billing, GST is calculated on the full repair charge and the advance is deducted after it."
                  : "Any amount above ₹0. The amount entered is the amount collected; at billing, GST is calculated on the full invoice and the advance is deducted after it."}
              </Typography.Paragraph>
            </Card>
          )}
          <Card size="small" title="Notes" style={{ marginBottom: 12 }}><Input.TextArea rows={2} maxLength={1000} value={remark} onChange={(e) => setRemark(e.target.value)} /></Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="Summary">
            <table style={{ width: "100%" }}><tbody>
              <tr><td>{isRepair ? "Estimated charge" : "Estimated price"}</td><td style={{ textAlign: "right" }}>₹{fmtMoney(formatPaise(estimate))}</td></tr>
              <tr><td>{orderId ? "Advance held" : "Advance now"}</td><td style={{ textAlign: "right" }}>₹{orderId ? fmtMoney(order?.advance_held) : fmtMoney(formatPaise(advance))}</td></tr>
              <tr style={{ fontWeight: 700 }}><td>Balance (estimate)</td><td style={{ textAlign: "right" }}>₹{fmtMoney(formatPaise(Math.max(estimate - (orderId ? paise(order?.advance_held ?? "0") : advance), 0)))}</td></tr>
            </tbody></table>
            <Alert type="info" showIcon style={{ margin: "10px 0" }} message={isRepair ? "The estimate is a guide. The Amount Charged is entered on the repair bill; 18% GST is added to it."
              : "The estimate is a guide. The final price, including GST, is entered at delivery."} />
            <Space wrap>
              <Button onClick={() => navigate(orderId ? `/products/orders/${orderId}` : "/products/orders")}>Cancel</Button>
              <Button type="primary" icon={<SaveOutlined />} loading={write.isPending} onClick={() => save(false)}>Save Order</Button>
              {!orderId && <Button icon={<PrinterOutlined />} loading={write.isPending} onClick={() => save(true)}>Save & Print Receipt</Button>}
            </Space>
          </Card>
        </Col>
      </Row>
      <NewCustomerModal open={newCustomer} onClose={() => setNewCustomer(false)} onCreated={(c) => { setCustomer(c); setNewCustomer(false); }} />
    </div>
  );
}
