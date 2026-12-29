import { useEffect, useRef, useState } from "react";
import { useGoBack } from "@/components/BackButton";
import { useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  App,
  Button,
  Alert,
  Card,
  Col,
  DatePicker,
  Divider,
  Form,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Switch,
  Typography,
} from "antd";
import { MinusCircleOutlined, PlusOutlined, SaveOutlined } from "@ant-design/icons";
import { useAskToPrint } from "@/features/tagPrint/askToPrint";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { LookupSelect } from "@/components/LookupSelect";
import { LOOKUP } from "@/features/lookups/api";
import {
  useCategoryOptions,
  useSections,
  useProductTypeOptions,
  usePurities,
  useSubcategoryOptions,
} from "@/features/products/api";
import { firstEntry } from "@/features/products/masterData";
import { newIdempotencyKey, useCreateProduct, useProduct, useUpdateProduct } from "./api";
import { createNonTagForSale, type SellablePiece } from "@/features/sales/api";
import {
  assetKind, byPiece, canEditAsset, editPayload, editReasonProblem, formValues, lockedFields, mcTypesFor, salePriceLabel, salePriceProblem,
} from "./assetEdit";
import { SALE_RATE_HELP } from "./purchaseValue";
import { grossWtError, lessWtError, serverFieldErrors } from "./nonTagValidation";
import { saleMcProblem, TRAY_NO, TRAY_NO_HINT } from "./tagRows";
import { SALE_MC_TYPES, SALE_WASTAGE_TYPES } from "./pieceCharges";
import { PurityInput } from "@/components/PurityInput";
import { NewEntryPriceCard } from "./NonTagPriceCard";
import { nonTagPieceProblems } from "./nonTagCost";
import { useRegisterState } from "@/features/gst/api";
import { type BillErrors, billBody, billProblems, billServerErrors, type GstBill } from "@/features/gst/creditRules";
import { SpecificationPicker } from "./SpecificationPicker";
import { GstBillFields } from "@/features/gst/GstBillFields";

const { Title } = Typography;
const num = (v: unknown) => Number(v ?? 0) || 0;

function useDealerOptions(enabled: boolean) {
  return useQuery({
    queryKey: ["dealer-options"],
    queryFn: async () => (await api.get("/dealers", { params: { page_size: 200 } })).data.items as { id: number; name: string }[],
    staleTime: 60_000,
    enabled,
  });
}
function useLabelOptions() {
  return useQuery({
    queryKey: ["label-options"],
    queryFn: async () => (await api.get<{ id: number; name: string }[]>("/product-labels")).data,
    staleTime: 60_000,
  });
}

/**
 * Non-Tag Entry: creates a stand-alone inventory item (no purchase receipt). Items received
 * on a purchase are tagged from the receipt (Products -> Add) instead.
 *
 * With ``editId`` the same form edits an asset in stock (ERP-DEV-033): the fields an asset
 * of that kind cannot change are shown disabled (assetEdit.lockedFields), a reason is
 * required, and only the changed fields are sent. The Tag Number never changes.
 */
/** Add Sale's Non-Tag Entry popup (owner 2026-12-24): the same form; saving creates the piece and hands it to the bill. */
export interface ForSale { onAdded: (piece: SellablePiece) => void; onCancel: () => void }

export function InventoryFormPage({ editId, forSale }: { editId?: number; forSale?: ForSale } = {}) {
  const navigate = useNavigate();
  const goBack = useGoBack("/products/products/inventory");
  const { message } = App.useApp();
  const askToPrint = useAskToPrint();
  const { can } = useAuth();
  const [form] = Form.useForm();

  const { data: types } = useProductTypeOptions();
  const { data: cats } = useCategoryOptions();
  const { data: subs } = useSubcategoryOptions();
  const { data: sections } = useSections();
  const { data: purities } = usePurities();
  // Dealer is optional here; its list is only fetched for users who may read dealers.
  const { data: dealers } = useDealerOptions(can("dealer:read"));
  const { data: labels } = useLabelOptions();
  const create = useCreateProduct();
  // One key per popup: a retry of the same save (a lost answer) returns the same piece instead of a second one.
  const saleKey = useRef(newIdempotencyKey());
  const [saleSaving, setSaleSaving] = useState(false);
  const editing = editId !== undefined;
  const { data: asset, isLoading: assetLoading } = useProduct(editId);
  const update = useUpdateProduct(editId);
  const kind = asset ? assetKind(asset) : "direct";
  const cost = can("sale:view_cost");
  const locked = editing ? lockedFields(kind, cost) : new Set<string>();
  const dis = (f: string) => locked.has(f);
  // A locked field is not validated here (the server keeps its stored value).
  const rulesOf = <T,>(f: string, r: T[]): T[] => (dis(f) ? [] : r);
  useEffect(() => {
    if (!asset) return;
    form.setFieldsValue({ ...formValues(asset), inward_date: asset.inward_date ? dayjs(asset.inward_date) : null, reason: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [asset]);

  const opt = (arr: { id: number; label?: string; name?: string }[] | undefined) =>
    (arr ?? []).map((x) => ({ value: x.id, label: x.label ?? x.name }));

  // Typed Purity (owner 2026-12-22): matched to the purity of the chosen Product Type.
  const productTypeId = Form.useWatch("product_type_id", form);
  // Non-Tag Entry pricing (owner 2026-12-24): a Piece Rate entry has no Purity (nor weight or charges).
  const newPricing = Form.useWatch("transaction_type", form);
  const pieceRate = editing ? kind === "direct_piece" : newPricing === "piece";
  const [purityError, setPurityError] = useState("");
  // The supplier's GST bill of a new entry (GST Phase 2); later it is on the item's page.
  const today = dayjs().format("YYYY-MM-DD");
  const inward = Form.useWatch("inward_date", form);
  const entryDate = inward ? dayjs(inward).format("YYYY-MM-DD") : today;
  const shopState = useRegisterState(entryDate).data?.shop_state ?? "";
  const [bill, setBill] = useState<GstBill | null>(null);
  const [billErrors, setBillErrors] = useState<BillErrors>({});
  // live-computed values
  const gross = Form.useWatch("gross_wt", form);
  const less = Form.useWatch("less_wt", form);
  const purityId = Form.useWatch("purity_id", form);
  const netWt = num(gross) - num(less);
  const purityVal = purities?.find((p) => p.id === purityId)?.value;
  const pureWt = purityVal ? (netWt * Number(purityVal)) / 100 : 0;
  // Subcategories of the chosen Category only (the server enforces the same rule).
  const categoryId = Form.useWatch("category_id", form);
  const subOptions = (subs ?? [])
    .filter((s) => !categoryId || !s.category || s.category.id === categoryId)
    .map((s) => ({ value: s.id, label: s.name }));
  const req = (label: string) => [{ required: true, message: `${label} is required.` }];

  const initialValues = {
    transaction_type: "weight", pcs: 1, mc_type: "/gm", wastage_type: "%", wastage: 0, mc: 0, inward_date: dayjs(), sale_price: 0,
    sale_wastage: 0, sale_wastage_type: "%",
    specifications: [], additional_charges: [],
  };

  async function onFinish(values: Record<string, unknown>) {
    if (editing) { await saveEdit(values); return; }
    // One MC Type for the purchase and the sale MC; the server calculates the Purchase Value
    // and Total P.MC (owner 2026-12-22).
    const payload = {
      ...values,
      inward_date: values.inward_date ? dayjs(values.inward_date as dayjs.Dayjs).format("YYYY-MM-DD") : null,
      sale_mc_type: values.mc_type,
      // Weight is the default (no type); Piece Rate sends its typed totals and no weight fields.
      transaction_type: values.transaction_type === "piece" ? "piece" : null,
    };
    if (values.transaction_type === "piece") {
      for (const f of ["purity_id", "gross_wt", "purchase_rate", "wastage", "wastage_type", "mc", "mc_type", "sale_mc",
        "sale_mc_type", "sale_wastage", "sale_wastage_type"]) delete (payload as Record<string, unknown>)[f];
    } else {
      delete (payload as Record<string, unknown>).purchase_value;
    }
    if (bill) {
      const found = billProblems(bill, shopState, null, today);
      setBillErrors(found);
      if (Object.keys(found).length) { message.error("Correct the GST bill."); return; }
      (payload as Record<string, unknown>).gst_bill = billBody(bill);
    }
    if (forSale) { await saveForSale(payload); return; }
    let c;
    try {
      c = await create.mutateAsync(payload);
    } catch (e) {
      // Field-specific server errors (422 details.field_errors) are shown on their fields.
      const fe = serverFieldErrors(e);
      if (Object.keys(fe).length) form.setFields(Object.entries(fe).map(([name, msg]) => ({ name, errors: [msg] })));
      setBillErrors(billServerErrors(fe));
      message.error(errorMessage(e, "Could not save product"));
      return;
    }
    message.success(`Product added — tag ${c.tag_number}`);
    askToPrint([c], "/products/products/non-tag-entry");
    if (can("inventory:read")) {
      navigate(`/products/products/inventory`);
    } else {
      // The Inventory List needs inventory:read; stay here, cleared for the next entry.
      form.resetFields();
      setBill(null);
    }
  }

  async function saveForSale(payload: Record<string, unknown>) {
    if (!forSale || saleSaving) return;
    setSaleSaving(true);
    try {
      const piece = await createNonTagForSale(payload, saleKey.current);
      message.success(`Item added to stock and to this bill — tag ${piece.tag_number}`);
      forSale.onAdded(piece);
    } catch (e) {
      const fe = serverFieldErrors(e);
      if (Object.keys(fe).length) form.setFields(Object.entries(fe).map(([name, msg]) => ({ name, errors: [msg] })));
      setBillErrors(billServerErrors(fe));
      message.error(errorMessage(e, "Could not save the item"));
    } finally {
      setSaleSaving(false);
    }
  }

  async function saveEdit(values: Record<string, unknown>) {
    if (!asset) return;
    const changes = editPayload(kind, values, formValues(asset), cost);
    if (!Object.keys(changes).length) { message.info("Nothing has changed."); return; }
    try {
      const saved = await update.mutateAsync({ ...changes, reason: String(values.reason ?? "").trim() });
      message.success(`Tag ${saved.tag_number} updated`);
      goBack(); // back to the list (its filters and page are kept) or the asset
    } catch (e) {
      const fe = serverFieldErrors(e);
      if (Object.keys(fe).length) form.setFields(Object.entries(fe).filter(([name]) => name !== "tag_number").map(([name, msg]) => ({ name, errors: [msg] })));
      message.error(errorMessage(e, "Could not save the changes"));
    }
  }

  const mcTypeOpts = (editing ? mcTypesFor(kind) : ["/gm", "%", "/pcs"]).map((v) => ({ value: v, label: v }));
  const wstTypeOpts = (editing && kind !== "direct" ? ["%", "/gm", "/pcs"] : ["%", "/gm"]).map((v) => ({ value: v, label: v }));
  const saving = editing ? update.isPending : forSale ? saleSaving : create.isPending;
  const backTo = forSale ? forSale.onCancel : goBack;

  if (editing && (assetLoading || !asset)) {
    return <Card loading={assetLoading}>{!assetLoading && <Typography.Text type="secondary">Inventory item not found.</Typography.Text>}</Card>;
  }
  if (editing && asset && (!canEditAsset(asset) || !can("inventory:update"))) {
    return <Alert type="warning" showIcon message={`Tag ${asset.tag_number} cannot be edited`}
      description={!can("inventory:update") ? "You do not have permission to edit inventory." : "Only items in stock can be edited; voided and reversed items stay as they are."} />;
  }

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
        <Title level={forSale ? 4 : 3} style={{ margin: 0 }}>{editing ? `Edit Tag ${asset?.tag_number ?? ""}` : forSale ? "Non-Tag Entry for this bill" : "Non-Tag Entry"}</Title>
        <Space>
          <Button onClick={backTo}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={() => form.submit()}>Save</Button>
        </Space>
      </div>

      {editing && asset && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message={`Tag Number ${asset.tag_number}${asset.source_order ? ` · Product Order ${asset.source_order.order_no}` : asset.receipt_number ? ` · Purchase ID ${asset.receipt_number}` : " · Non-Tag Entry"}`}
          description={asset.source_order
            ? `Bought directly for Product Order ${asset.source_order.order_no}. The Tag Number, the order it came from, its reservation and its Purchase Value (what was paid) never change here; correct weight, purity, classification and sale details. Every change is recorded with your reason.`
            : kind === "direct"
            ? "The Tag Number, Dealer and Inward Date never change. Every change is recorded with your reason."
            : kind === "direct_piece"
            ? "A Piece Rate entry: the Purchase Value and the Sale Value are the totals of the whole entry; it has no weight, purity or making charges, and its Purchase Piece Price is recalculated on save. The Tag Number, Dealer and Inward Date never change. Every change is recorded with your reason."
            : `The Tag Number, Purchase ID, Dealer and Inward Date never change; Product Type, Invoice No, Purchase Rate and Piece Rate come from the purchase, and Net MC and Total Amount are recalculated on save.${kind === "piece" ? " A piece bought at a Piece Rate has no weight, purity or making charges." : " Gross Wt cannot exceed what is left on the purchase line."} Changes apply to this item only, never to the purchase or the dealer balance.`} />
      )}
      {forSale && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message="Saving adds this item to stock with a new Tag Number and puts it on this bill."
          description="If the bill is not saved, the item stays in stock and can be sold later, like any Non-Tag Entry. Cancel creates nothing." />
      )}
      <Form form={form} layout="vertical" initialValues={editing ? undefined : initialValues} onFinish={onFinish} scrollToFirstError>
        <Card title="Product Information" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            {editing && <Col xs={24} md={6}><Form.Item name="name" label="Product Name" rules={[{ required: true, whitespace: true, message: "Product Name is required." }]}><Input maxLength={200} /></Form.Item></Col>}
            <Col xs={24} md={6}><Form.Item name="inward_date" label="Inward Date"><DatePicker disabled={dis("inward_date")} style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_type_id" label="Type" rules={rulesOf("product_type_id", req("Product Type"))}><Select disabled={dis("product_type_id")} allowClear showSearch optionFilterProp="label" options={opt(types)} notFoundContent={firstEntry(types, "Product Type")} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="category_id" label="Category" rules={req("Category")}><Select allowClear showSearch optionFilterProp="label" options={opt(cats)} notFoundContent={firstEntry(cats, "Category")}
              onChange={(v) => { const cur = form.getFieldValue("subcategory_id"); const s = subs?.find((x) => x.id === cur); if (cur && s?.category && s.category.id !== v) form.setFieldValue("subcategory_id", undefined); }} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="subcategory_id" label="Subcategory" rules={req("Subcategory")}><Select allowClear showSearch optionFilterProp="label" options={subOptions} /></Form.Item></Col>
            {!pieceRate && <Col xs={24} md={6}><Form.Item name="purity_id" label="Purity" required={!dis("purity_id")}
              rules={rulesOf("purity_id", [{ validator: (_r: unknown, v: unknown) => (purityError ? Promise.reject(new Error(purityError)) : v ? Promise.resolve() : Promise.reject(new Error("Purity is required."))) }])}>
              <PurityInput disabled={dis("purity_id")} productTypeId={productTypeId} onError={setPurityError} /></Form.Item></Col>}
            <Col xs={24} md={6}><Form.Item name="section_id" label="Section" rules={req("Section")}><Select allowClear showSearch optionFilterProp="label" options={opt(sections)} placeholder="Section" notFoundContent={firstEntry(sections, "Section")} /></Form.Item></Col>
            {/* Weight Range and Inward Type are no longer entered on a new Non-Tag Entry (owner 2026-12-22). */}
            {editing && <Col xs={24} md={6}><Form.Item name="weight_range_id" label="Weight Range"><LookupSelect category={LOOKUP.weightRange} placeholder="Weight range" /></Form.Item></Col>}
            {editing && <Col xs={24} md={6}><Form.Item name="inward_type_id" label="Inward Type"><LookupSelect category={LOOKUP.inwardType} placeholder="Inward type" /></Form.Item></Col>}
            <Col xs={24} md={6}><Form.Item name="dealer_id" label="Dealer"><Select disabled={dis("dealer_id")} allowClear showSearch optionFilterProp="label" options={opt(dealers)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="order_type_id" label="Order Type"><LookupSelect category={LOOKUP.orderType} placeholder="Order type" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="purchase_order_number" label="Purchase / Order Number"><Input disabled={dis("purchase_order_number")} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="rfid_tag_number" label="RFID Tag Number"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="tray_no" label="Tray Number" normalize={(v: string) => v.trim()}
              rules={[{ pattern: TRAY_NO, message: TRAY_NO_HINT }]}><Input placeholder="Optional, e.g. T01" maxLength={30} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="huid" label="HUID"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_label_id" label="Product Label"><Select allowClear showSearch optionFilterProp="label" options={opt(labels)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_video" label="Product Video"><Input placeholder="YouTube shortcode" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="allow_ecatalogue" label="Allow E-Catalogue" valuePropName="checked"><Switch /></Form.Item></Col>
          </Row>
        </Card>

        {!editing && <NewEntryPriceCard form={form} purityValue={purityVal} showCost={cost} />}
        {!editing && cost && <GstBillFields value={bill} onChange={(b) => { setBill(b); setBillErrors({}); }} errors={billErrors} paidOn entryDate={entryDate}
          start={{ invoice_date: entryDate, rate: "3" }} />}
        {editing && <Card title="Product Price & Weight" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={12} md={4}><Form.Item name="pcs" label="Pcs"><InputNumber disabled={dis("pcs")} min={0} style={{ width: "100%" }} /></Form.Item></Col>
            {pieceRate && cost && <Col xs={12} md={4}><Form.Item name="purchase_value" label="Purchase Value (total)" required
              tooltip="What the whole entry cost (all its Pcs), no GST"
              rules={[{ validator: (_r: unknown, v: unknown) => { const e = nonTagPieceProblems({ purchaseValue: v, saleValue: 1, pcs: 1 }).purchase_value; return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}>
              <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>}
            {/* A Piece item's Purchase Piece Price is its cost: shown to holders of sale:view_cost only. */}
            {(cost || !byPiece(kind)) && <Col xs={12} md={4}><Form.Item name="pcs_rate" label={byPiece(kind) ? "Purchase Piece Price" : "Pcs Rate"}
              tooltip={pieceRate ? "= Purchase Value / Pcs, recalculated on save" : dis("pcs_rate") ? "From the purchase; changed only by amending the purchase" : undefined}>
              <InputNumber disabled={dis("pcs_rate")} min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>}
            <Col xs={12} md={4}><Form.Item name="sale_price" label={pieceRate ? "Sale Value (total)" : salePriceLabel(kind)} required
              tooltip={kind === "piece" ? "The selling price of this piece" : pieceRate ? "The selling price of the whole entry (all its Pcs)" : SALE_RATE_HELP}
              rules={[{ validator: (_r: unknown, v: unknown) => { const e = salePriceProblem(kind, v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}>
              <InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
            {!pieceRate && <Col xs={12} md={4}><Form.Item name="purchase_rate" label="Purchase Silver Rate"><InputNumber disabled={dis("purchase_rate")} min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>}
            {/* The piece's cost, read only: from its purchase line, or what was paid for it on a Product Order.
                Shown to holders of sale:view_cost (the server sends it to them only). */}
            {editing && asset && cost && !pieceRate && asset.purchase_value != null && (
              <Col xs={12} md={4}><Form.Item label="Purchase Value" tooltip={asset.source_order
                ? `What was paid for this piece on Product Order ${asset.source_order.order_no} (no GST). It never changes here.`
                : "Its share of the purchase line's cost. It never changes here."}>
                <InputNumber value={Number(asset.purchase_value)} disabled prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>)}
            {!pieceRate && <>
            <Col xs={12} md={4}><Form.Item name="gross_wt" label="Gross Wt (g)" required={!dis("gross_wt")}
              rules={rulesOf("gross_wt", [{ validator: (_r, v) => { const e = grossWtError(v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }])}>
              <InputNumber step={0.001} style={{ width: "100%" }} disabled={dis("gross_wt")} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="less_wt" label="Less Wt (g)" dependencies={["gross_wt"]}
              rules={[({ getFieldValue }) => ({ validator: (_r, v) => { const e = lessWtError(v, getFieldValue("gross_wt")); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } })]}>
              <InputNumber step={0.001} style={{ width: "100%" }} disabled={dis("less_wt")} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item label="Net Wt (g)"><InputNumber value={netWt} disabled style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item label="Pure Wt (g)"><InputNumber value={Number(pureWt.toFixed(3))} disabled style={{ width: "100%" }} /></Form.Item></Col>
            </>}
            {(cost || kind !== "piece") && <Col xs={12} md={4}><Form.Item name="total_amount" label="Total Amount" tooltip={kind === "weight" || pieceRate ? "= the Sale Value" : kind === "piece" ? "= the Purchase Piece Price" : "Leave blank to auto = Pcs Rate x Pcs"}><InputNumber disabled={dis("total_amount")} min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>}
          </Row>
          {!byPiece(kind) && <>
            {/* Owner 2026-12-12: purchase and sale charges side by side. A tagged piece's purchase
                charges come from its purchase line (not editable); a direct entry's are entered. */}
            <Typography.Text strong style={{ display: "block", margin: "4px 0 8px", color: "#64748b" }}>
              Purchase charges{kind === "weight" ? " (from the purchase line)" : ""}</Typography.Text>
            <Row gutter={16}>
              <Col xs={12} md={6}>
                <Form.Item label="P.MC / P.MC Type" tooltip={dis("mc") ? "From the purchase line; follows the Gross Wt" : undefined}>
                  <Space.Compact style={{ width: "100%" }}>
                    <Form.Item name="mc" noStyle><InputNumber disabled={dis("mc")} min={0} style={{ width: "60%" }} /></Form.Item>
                    <Form.Item name="mc_type" noStyle><Select disabled={dis("mc_type")} style={{ width: "40%" }} options={mcTypeOpts} /></Form.Item>
                  </Space.Compact>
                </Form.Item>
              </Col>
              <Col xs={12} md={6}><Form.Item name="net_mc" label="Total P.MC"><InputNumber disabled={dis("net_mc")} min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
              <Col xs={12} md={6}>
                <Form.Item label="P.Wst / P.Wst Type">
                  <Space.Compact style={{ width: "100%" }}>
                    <Form.Item name="wastage" noStyle><InputNumber disabled={dis("wastage")} min={0} style={{ width: "60%" }} /></Form.Item>
                    <Form.Item name="wastage_type" noStyle><Select disabled={dis("wastage_type")} style={{ width: "40%" }} options={wstTypeOpts} /></Form.Item>
                  </Space.Compact>
                </Form.Item>
              </Col>
            </Row>
            <Typography.Text strong style={{ display: "block", margin: "4px 0 8px", color: "#64748b" }}>
              Sale charges (price the piece at sale when its Sale Value is 0)</Typography.Text>
            <Row gutter={16}>
              <Col xs={12} md={6}>
                <Form.Item label="Sale MC / Sale MC Type" required={!dis("sale_mc")}>
                  <Space.Compact style={{ width: "100%" }}>
                    <Form.Item name="sale_mc" noStyle dependencies={["sale_price"]}
                      rules={rulesOf("sale_mc", [{ validator: (_r: unknown, v: unknown) => { const e = saleMcProblem(typeof v === "number" ? v : null, form.getFieldValue("sale_price")); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }])}>
                      <InputNumber min={0} style={{ width: "60%" }} disabled={dis("sale_mc")} /></Form.Item>
                    <Form.Item name="sale_mc_type" noStyle><Select disabled={dis("sale_mc_type")} style={{ width: "40%" }}
                      options={SALE_MC_TYPES.map((v) => ({ value: v, label: v }))} /></Form.Item>
                  </Space.Compact>
                </Form.Item>
              </Col>
              <Col xs={12} md={6}>
                <Form.Item label="Sale Wst / Sale Wst Type">
                  <Space.Compact style={{ width: "100%" }}>
                    <Form.Item name="sale_wastage" noStyle><InputNumber disabled={dis("sale_wastage")} min={0} step={0.001} style={{ width: "60%" }} /></Form.Item>
                    <Form.Item name="sale_wastage_type" noStyle><Select disabled={dis("sale_wastage_type")} style={{ width: "40%" }}
                      options={SALE_WASTAGE_TYPES.map((v) => ({ value: v, label: v }))} /></Form.Item>
                  </Space.Compact>
                </Form.Item>
              </Col>
            </Row>
          </>}
        </Card>}

        <Card title="Stone Details" style={{ marginBottom: 16 }}>
          <Row gutter={16} align="middle">
            <Col xs={12} md={4}><Form.Item name="is_stone_product" label="Is Stone Product" valuePropName="checked"><Switch /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="stone_pcs" label="Stone Pcs"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="stone_wt" label="Stone Wt (g)"><InputNumber min={0} step={0.001} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="stone_cost" label="Stone Cost"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
          </Row>
        </Card>

        <Card title="Additional Charges" style={{ marginBottom: 16 }}>
          <Form.List name="additional_charges">
            {(fields, { add, remove }) => (
              <>
                {fields.map(({ key, name }) => (
                  <Row gutter={12} key={key}>
                    <Col xs={24} md={6}><Form.Item name={[name, "charge_type"]} label="Charges Type"><Input /></Form.Item></Col>
                    <Col xs={24} md={6}><Form.Item name={[name, "units"]} label="Units"><Input /></Form.Item></Col>
                    <Col xs={12} md={4}><Form.Item name={[name, "pieces"]} label="No. of Piece"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
                    <Col xs={12} md={6}><Form.Item name={[name, "value"]} label="In % or Rupee"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
                    <Col xs={24} md={2}><Form.Item label=" "><Button danger icon={<MinusCircleOutlined />} onClick={() => remove(name)} /></Form.Item></Col>
                  </Row>
                ))}
                <Button type="dashed" onClick={() => add({ pieces: 0, value: 0 })} icon={<PlusOutlined />}>Add charge</Button>
              </>
            )}
          </Form.List>
        </Card>

        <Card title="Specifications" style={{ marginBottom: 16 }}>
          {editing ? <Form.Item name="specifications" noStyle><SpecificationPicker /></Form.Item> : <Form.List name="specifications">
            {(fields, { add, remove }) => (
              <>
                {fields.map(({ key, name }) => (
                  <Row gutter={12} key={key}>
                    <Col xs={24} md={8}><Form.Item name={[name, "name"]} label="Name"><Input placeholder="Ex: Size" /></Form.Item></Col>
                    <Col xs={24} md={8}><Form.Item name={[name, "value"]} label="Value"><Input placeholder="Ex: 5" /></Form.Item></Col>
                    <Col xs={24} md={2}><Form.Item label=" "><Button danger icon={<MinusCircleOutlined />} onClick={() => remove(name)} /></Form.Item></Col>
                  </Row>
                ))}
                <Button type="dashed" onClick={() => add({})} icon={<PlusOutlined />}>Add specification</Button>
              </>
            )}
          </Form.List>}
        </Card>

        {editing && (
          <Card size="small" title="Reason for edit *" style={{ marginBottom: 16, borderLeft: "3px solid #C6A15B" }}>
            <Form.Item name="reason" style={{ marginBottom: 0 }}
              rules={[{ validator: (_r, v) => { const e = editReasonProblem(v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}>
              <Input.TextArea rows={2} maxLength={255} showCount placeholder="Why is this item being corrected?" />
            </Form.Item>
          </Card>
        )}

        <Divider />
        <Space>
          <Button onClick={backTo}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={() => form.submit()}>Save</Button>
        </Space>
      </Form>
    </div>
  );
}

/** Route element of /products/products/inventory/:id/edit. */
export function InventoryEditRoute() {
  const { id } = useParams();
  return <InventoryFormPage key={id} editId={Number(id)} />;
}
