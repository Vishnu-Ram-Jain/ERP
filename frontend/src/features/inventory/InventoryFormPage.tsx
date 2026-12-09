import { useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  App,
  Button,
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
import { useCreateProduct } from "./api";
import { grossWtError, lessWtError, serverFieldErrors } from "./nonTagValidation";
import { saleMcProblem } from "./tagRows";
import { roundMoney } from "@/core/money";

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
 * Non-Tag Entry: creates a stand-alone inventory item (no purchase receipt). Creation
 * only — once saved the item is tagged and read-only. Items received on a purchase
 * are tagged from the receipt (Products -> Add) instead.
 */
export function InventoryFormPage() {
  const navigate = useNavigate();
  const { message } = App.useApp();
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

  const opt = (arr: { id: number; label?: string; name?: string }[] | undefined) =>
    (arr ?? []).map((x) => ({ value: x.id, label: x.label ?? x.name }));

  // live-computed values
  const gross = Form.useWatch("gross_wt", form);
  const less = Form.useWatch("less_wt", form);
  const purityId = Form.useWatch("purity_id", form);
  const hmCharge = Form.useWatch("hm_charge", form);
  const hmTax = Form.useWatch("hm_tax_pct", form);
  const netWt = num(gross) - num(less);
  const purityVal = purities?.find((p) => p.id === purityId)?.value;
  const pureWt = purityVal ? (netWt * Number(purityVal)) / 100 : 0;
  const hmBase = roundMoney(num(hmCharge));
  const hmWithTax = roundMoney(hmBase + roundMoney((hmBase * num(hmTax)) / 100));
  // Subcategories of the chosen Category only (the server enforces the same rule).
  const categoryId = Form.useWatch("category_id", form);
  const mcType = Form.useWatch("mc_type", form) as string | undefined;
  const subOptions = (subs ?? [])
    .filter((s) => !categoryId || !s.category || s.category.id === categoryId)
    .map((s) => ({ value: s.id, label: s.name }));
  const req = (label: string) => [{ required: true, message: `${label} is required.` }];

  const initialValues = {
    pcs: 1, mc_type: "/gm", wastage_type: "%", inward_date: dayjs(),
    specifications: [], additional_charges: [],
  };

  async function onFinish(values: Record<string, unknown>) {
    const payload = {
      ...values,
      inward_date: values.inward_date ? dayjs(values.inward_date as dayjs.Dayjs).format("YYYY-MM-DD") : null,
      total_amount: values.total_amount ? values.total_amount : null,
    };
    let c;
    try {
      c = await create.mutateAsync(payload);
    } catch (e) {
      // Field-specific server errors (422 details.field_errors) are shown on their fields.
      const fe = serverFieldErrors(e);
      if (Object.keys(fe).length) form.setFields(Object.entries(fe).map(([name, msg]) => ({ name, errors: [msg] })));
      message.error(errorMessage(e, "Could not save product"));
      return;
    }
    message.success(`Product added — tag ${c.tag_number}`);
    if (can("inventory:read")) {
      navigate(`/products/products/inventory`);
    } else {
      // The Inventory List needs inventory:read; stay here, cleared for the next entry.
      form.resetFields();
    }
  }

  const mcTypeOpts = ["/gm", "%", "/pcs"].map((v) => ({ value: v, label: v }));
  const wstTypeOpts = ["%", "/gm"].map((v) => ({ value: v, label: v }));

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
        <Title level={3} style={{ margin: 0 }}>Non-Tag Entry</Title>
        <Space>
          <Button onClick={() => navigate("/products/products/inventory")}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending} onClick={() => form.submit()}>Save</Button>
        </Space>
      </div>

      <Form form={form} layout="vertical" initialValues={initialValues} onFinish={onFinish} scrollToFirstError>
        <Card title="Product Information" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={6}><Form.Item name="inward_date" label="Inward Date"><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_type_id" label="Type" rules={req("Product Type")}><Select allowClear showSearch optionFilterProp="label" options={opt(types)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="category_id" label="Category" rules={req("Category")}><Select allowClear showSearch optionFilterProp="label" options={opt(cats)}
              onChange={(v) => { const cur = form.getFieldValue("subcategory_id"); const s = subs?.find((x) => x.id === cur); if (cur && s?.category && s.category.id !== v) form.setFieldValue("subcategory_id", undefined); }} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="subcategory_id" label="Subcategory" rules={req("Subcategory")}><Select allowClear showSearch optionFilterProp="label" options={subOptions} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="purity_id" label="Purity" rules={req("Purity")}><Select allowClear showSearch optionFilterProp="label" options={opt(purities)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="floor_id" label="Floor"><LookupSelect category={LOOKUP.floor} placeholder="Floor" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="section_id" label="Section" rules={req("Section")}><Select allowClear showSearch optionFilterProp="label" options={opt(sections)} placeholder="Section" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="weight_range_id" label="Weight Range"><LookupSelect category={LOOKUP.weightRange} placeholder="Weight range" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="inward_type_id" label="Inward Type"><LookupSelect category={LOOKUP.inwardType} placeholder="Inward type" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="dealer_id" label="Dealer"><Select allowClear showSearch optionFilterProp="label" options={opt(dealers)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="order_type_id" label="Order Type"><LookupSelect category={LOOKUP.orderType} placeholder="Order type" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="purchase_order_number" label="Purchase / Order Number"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="rfid_tag_number" label="RFID Tag Number"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="huid" label="HUID"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_label_id" label="Product Label"><Select allowClear showSearch optionFilterProp="label" options={opt(labels)} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="product_video" label="Product Video"><Input placeholder="YouTube shortcode" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="allow_ecatalogue" label="Allow E-Catalogue" valuePropName="checked"><Switch /></Form.Item></Col>
          </Row>
        </Card>

        <Card title="Product Price & Weight" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={12} md={4}><Form.Item name="pcs" label="Pcs"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="pcs_rate" label="Pcs Rate"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="purchase_rate" label="Purchase Rate"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="gross_wt" label="Gross Wt (g)" required
              rules={[{ validator: (_r, v) => { const e = grossWtError(v); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}>
              <InputNumber step={0.001} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="less_wt" label="Less Wt (g)" dependencies={["gross_wt"]}
              rules={[({ getFieldValue }) => ({ validator: (_r, v) => { const e = lessWtError(v, getFieldValue("gross_wt")); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } })]}>
              <InputNumber step={0.001} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item label="Net Wt (g)"><InputNumber value={netWt} disabled style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item label="Pure Wt (g)"><InputNumber value={Number(pureWt.toFixed(3))} disabled style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="net_mc" label="Net M.C"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}>
              <Form.Item label="Purchase MC / Type">
                <Space.Compact style={{ width: "100%" }}>
                  <Form.Item name="mc" noStyle><InputNumber min={0} style={{ width: "60%" }} /></Form.Item>
                  <Form.Item name="mc_type" noStyle><Select style={{ width: "40%" }} options={mcTypeOpts} /></Form.Item>
                </Space.Compact>
              </Form.Item>
            </Col>
            <Col xs={12} md={4}>
              {/* Phase 3: required > 0; Purchase MC and Sale MC share the one MC Type (shown, not chosen). */}
              <Form.Item name="sale_mc" label="Sale MC" required tooltip="Uses the same MC Type as the Purchase MC"
                rules={[{ validator: (_r, v) => { const e = saleMcProblem(typeof v === "number" ? v : null); return e ? Promise.reject(new Error(e)) : Promise.resolve(); } }]}>
                <InputNumber min={0} addonAfter={mcType ?? "/gm"} style={{ width: "100%" }} /></Form.Item>
            </Col>
            <Col xs={12} md={4}>
              <Form.Item label="Wastage">
                <Space.Compact style={{ width: "100%" }}>
                  <Form.Item name="wastage" noStyle><InputNumber min={0} style={{ width: "60%" }} /></Form.Item>
                  <Form.Item name="wastage_type" noStyle><Select style={{ width: "40%" }} options={wstTypeOpts} /></Form.Item>
                </Space.Compact>
              </Form.Item>
            </Col>
            <Col xs={12} md={4}><Form.Item name="hm_charge" label="H/M Charge"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="hm_tax_pct" label="H/M Tax (%)"><InputNumber min={0} style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item label="HM With Tax"><InputNumber value={Number(hmWithTax.toFixed(2))} disabled style={{ width: "100%" }} /></Form.Item></Col>
            <Col xs={12} md={4}><Form.Item name="total_amount" label="Total Amount" tooltip="Leave blank to auto = Pcs Rate x Pcs"><InputNumber min={0} prefix="₹" style={{ width: "100%" }} /></Form.Item></Col>
          </Row>
        </Card>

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
          <Form.List name="specifications">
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
          </Form.List>
        </Card>

        <Divider />
        <Space>
          <Button onClick={() => navigate("/products/products/inventory")}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending} onClick={() => form.submit()}>Save</Button>
        </Space>
      </Form>
    </div>
  );
}
