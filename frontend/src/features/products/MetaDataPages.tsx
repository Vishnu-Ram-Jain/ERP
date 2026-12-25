import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  App,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Tag,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useGstRates } from "@/features/gst/api";
import { MetaListPage } from "./MetaListPage";
import {
  useCreateCategory,
  useCreateMeta,
  useCreateProductType,
  useCreatePurity,
  useDeleteMeta,
  useDeleteProductType,
  useDeletePurity,
  useHsnCodes,
  useMetaList,
  useProductTypeOptions,
  useProductTypes,
  usePurities,
  useTaxes,
  useUpdateCategory,
  useUpdateMeta,
  useUpdateProductType,
  useUpdatePurity,
  type ProductType,
} from "./api";

const sno = () => ({
  title: "S.No",
  key: "sno",
  width: 64,
  render: (_: unknown, __: unknown, i: number) => i + 1,
});

const typeOpts = (arr: { id: number; label: string }[] | undefined) =>
  (arr ?? []).map((t) => ({ value: t.id, label: t.label }));

/* ------------------------- Product Type ------------------------- */
export function ProductTypePage() {
  const { data, isLoading } = useProductTypes();
  const create = useCreateProductType();
  const update = useUpdateProductType();
  const del = useDeleteProductType();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<ProductType | null>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<ProductType> = [
    sno(),
    { title: "Product Type Name", dataIndex: "name" },
    { title: "Description", dataIndex: "description", render: (v) => v || "—" },
    { title: "Order No", dataIndex: "order_no" },
    {
      title: "Active",
      dataIndex: "is_active",
      render: (v) => <Tag color={v ? "green" : "red"}>{v ? "Active" : "Inactive"}</Tag>,
    },
  ];

  function openAdd() {
    setEditing(null);
    form.resetFields();
    form.setFieldsValue({ order_no: 0, is_active: true });
    setOpen(true);
  }
  function openEdit(row: ProductType) {
    setEditing(row);
    form.setFieldsValue(row);
    setOpen(true);
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      if (editing) {
        await update.mutateAsync({ id: editing.id, payload: values });
        message.success("Product type updated");
      } else {
        await create.mutateAsync(values);
        message.success("Product type added");
      }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Product Type" columns={columns} data={data} loading={isLoading}
        addLabel="Add Product Type" onAdd={openAdd} onEdit={openEdit}
        onDelete={(row) => del.mutateAsync(row.id)} deleteTitle={(row) => `Delete ${row.name}?`} />
      <Modal title={editing ? "Edit Product Type" : "Add Product Type"} open={open}
        onCancel={() => setOpen(false)} onOk={onOk}
        confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="description" label="Description"><Input.TextArea rows={2} /></Form.Item>
          <Form.Item name="order_no" label="Order No"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item>
          <Form.Item name="is_active" label="Active" valuePropName="checked"><Checkbox /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- Metal Standards ------------------------- */
export function MetalStandardsPage() {
  const { data, isLoading } = useMetaList<any>("/metal-standards", "metal-standards");
  const create = useCreateMeta("/metal-standards", "metal-standards");
  const update = useUpdateMeta("/metal-standards", "metal-standards");
  const del = useDeleteMeta("/metal-standards", "metal-standards");
  const { data: types } = useProductTypeOptions();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Name", dataIndex: "name" },
    { title: "Product Type", render: (_v, r) => r.product_type?.label ?? "—" },
  ];

  function openAdd() { setEditing(null); form.resetFields(); setOpen(true); }
  function openEdit(row: any) {
    setEditing(row);
    form.setFieldsValue({ name: row.name, product_type_id: row.product_type?.id ?? null });
    setOpen(true);
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      if (editing) { await update.mutateAsync({ id: editing.id, payload: values }); message.success("Updated"); }
      else { await create.mutateAsync(values); message.success("Metal standard added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Metal Standards" columns={columns} data={data} loading={isLoading}
        addLabel="Add Metal Standards" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
      <Modal title={editing ? "Edit Metal Standard" : "Add Metal Standards"} open={open}
        onCancel={() => setOpen(false)} onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="product_type_id" label="Type" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" options={typeOpts(types)} />
          </Form.Item>
          <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- Purity ------------------------- */
export function PurityPage() {
  const { data, isLoading } = usePurities();
  const create = useCreatePurity();
  const update = useUpdatePurity();
  const del = useDeletePurity();
  const { data: types } = useProductTypeOptions();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  // Purity applies only to Silver & Silver Articles.
  const silverTypes = (types ?? []).filter((t) =>
    ["Silver", "Silver Articles"].includes(t.label),
  );

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Purity", dataIndex: "label" },
    { title: "Product Type", render: (_v, r) => <Tag color="green">{r.product_type?.label ?? "—"}</Tag> },
  ];

  function openAdd() { setEditing(null); form.resetFields(); setOpen(true); }
  function openEdit(row: any) {
    setEditing(row);
    form.setFieldsValue({ product_type_id: row.product_type?.id ?? null, value: Number(row.value) });
    setOpen(true);
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      const payload = { product_type_id: values.product_type_id, value: String(values.value), label: String(values.value) };
      if (editing) { await update.mutateAsync({ id: editing.id, payload }); message.success("Updated"); }
      else { await create.mutateAsync(payload); message.success("Purity added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Purity" columns={columns} data={data} loading={isLoading}
        addLabel="Add Purity" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete purity ${r.label}?`} />
      <Modal title={editing ? "Edit Purity" : "Add Purity"} open={open}
        onCancel={() => setOpen(false)} onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="product_type_id" label="Type" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" options={typeOpts(silverTypes)} />
          </Form.Item>
          <Form.Item name="value" label="Purity" rules={[{ required: true }]}>
            <InputNumber style={{ width: "100%" }} min={0} step={0.1} placeholder="e.g. 92.5" />
          </Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- Category ------------------------- */
export function CategoryPage() {
  const { data, isLoading } = useMetaList<any>("/product-categories", "product-categories");
  const create = useCreateCategory();
  const update = useUpdateCategory();
  const del = useDeleteMeta("/product-categories", "product-categories");
  const { data: types } = useProductTypeOptions();
  const { data: hsnCodes } = useHsnCodes();
  const canGst = useAuth().can("gst:settings");
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Name", dataIndex: "name" },
    { title: "Product Type", render: (_v, r) => r.product_type?.label ?? "—" },
    { title: "HSN Code", dataIndex: "hsn_code", render: (v) => v || <Tag color="orange">Not set</Tag> },
    { title: "Section", dataIndex: "section", render: (v) => v || "-" },
    { title: "Description", dataIndex: "description", render: (v) => v || "-" },
  ];

  function openAdd() {
    setEditing(null); form.resetFields();
    form.setFieldsValue({ visibility_mode: "WEB", order_no: 0 });
    setOpen(true);
  }
  function openEdit(row: any) {
    setEditing(row);
    form.setFieldsValue({ ...row, product_type_id: row.product_type?.id ?? null });
    setOpen(true);
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      // Left out without the GST permission: the category keeps its code.
      if (canGst) values.hsn_id = values.hsn_id ?? null; else delete values.hsn_id;
      if (editing) { await update.mutateAsync({ id: editing.id, payload: values }); message.success("Category updated"); }
      else { await create.mutateAsync(values); message.success("Category added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Category" columns={columns} data={data} loading={isLoading}
        addLabel="Add Category" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
      <Modal title={editing ? "Edit Category" : "Add Category"} open={open} onCancel={() => setOpen(false)}
        onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save" width={560}>
        <Form form={form} layout="vertical">
          <Form.Item name="product_type_id" label="Product Type" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" options={typeOpts(types)} />
          </Form.Item>
          <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="hsn_id" label="HSN Code" extra={canGst ? "Printed on new bills for every piece of this category. Bills already saved keep their code." : "Only a user who may change GST settings can set it."}>
            <Select allowClear showSearch optionFilterProp="label" disabled={!canGst} placeholder="The product type's code"
              options={(hsnCodes ?? []).filter((x) => x.is_active || x.id === editing?.hsn_id).map((x) => ({ value: x.id, label: `${x.hsn_code} — ${x.hsn_name}` }))} />
          </Form.Item>
          <Form.Item name="section" label="Section"><Input /></Form.Item>
          <Form.Item name="description" label="Description"><Input.TextArea rows={2} /></Form.Item>
          <Form.Item name="visibility_mode" label="Visibility Mode">
            <Select options={[{ value: "WEB", label: "WEB" }, { value: "POS", label: "POS" }, { value: "BOTH", label: "BOTH" }]} />
          </Form.Item>
          <Form.Item name="order_no" label="Order No"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- Subcategory (multi-row add page) ------------------------- */
export function SubcategoryPage() {
  const { data, isLoading } = useMetaList<any>("/product-subcategories", "product-subcategories");
  const del = useDeleteMeta("/product-subcategories", "product-subcategories");
  const nav = useNavigate();
  const columns: ColumnsType<any> = [
    sno(),
    { title: "Name", dataIndex: "name" },
    { title: "Category", render: (_v, r) => r.category?.name ?? "—" },
    { title: "Product Type", render: (_v, r) => r.product_type?.label ?? "—" },
    { title: "Min Discount", dataIndex: "min_discount" },
    { title: "Max Discount", dataIndex: "max_discount" },
    { title: "Description", dataIndex: "description", render: (v) => v || "-" },
  ];
  return (
    <MetaListPage title="View Subcategory" columns={columns} data={data} loading={isLoading}
      addLabel="Add Subcategory" onAdd={() => nav("/products/meta/subcategory/add")}
      onEdit={(r) => nav(`/products/meta/subcategory/${r.id}/edit`)}
      onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
  );
}

/* ------------------------- Specifications (multi-row add page) ------------------------- */
export function SpecificationsPage() {
  const { data, isLoading } = useMetaList<any>("/product-specifications", "product-specifications");
  const del = useDeleteMeta("/product-specifications", "product-specifications");
  const nav = useNavigate();
  const columns: ColumnsType<any> = [
    sno(),
    { title: "Type", render: (_v, r) => r.product_type?.label ?? "—" },
    { title: "Category", render: (_v, r) => r.category?.name ?? "—" },
    { title: "Subcategory", render: (_v, r) => r.subcategory?.name ?? "—" },
    { title: "Name", dataIndex: "name" },
    { title: "Value", dataIndex: "value" },
  ];
  return (
    <MetaListPage title="View Specifications" columns={columns} data={data} loading={isLoading}
      addLabel="Add Specifications" onAdd={() => nav("/products/meta/specifications/add")}
      onEdit={(r) => nav(`/products/meta/specifications/${r.id}/edit`)}
      onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
  );
}

/* ------------------------- Product Label ------------------------- */
export function ProductLabelPage() {
  const { data, isLoading } = useMetaList<any>("/product-labels", "product-labels");
  const create = useCreateMeta("/product-labels", "product-labels");
  const update = useUpdateMeta("/product-labels", "product-labels");
  const del = useDeleteMeta("/product-labels", "product-labels");
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Name", dataIndex: "name" },
    { title: "Display Name", dataIndex: "display_name", render: (v) => v || "-" },
    { title: "Position", dataIndex: "position", render: (v) => v || "-" },
    { title: "Template", dataIndex: "template" },
  ];

  function openAdd() { setEditing(null); form.resetFields(); form.setFieldsValue({ template: "NA" }); setOpen(true); }
  function openEdit(row: any) { setEditing(row); form.setFieldsValue(row); setOpen(true); }
  async function onOk() {
    try {
      const values = await form.validateFields();
      if (editing) { await update.mutateAsync({ id: editing.id, payload: values }); message.success("Updated"); }
      else { await create.mutateAsync(values); message.success("Product label added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Product Label" columns={columns} data={data} loading={isLoading}
        addLabel="Add Product Label" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
      <Modal title={editing ? "Edit Product Label" : "Add Product Label"} open={open}
        onCancel={() => setOpen(false)} onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="display_name" label="Display Name"><Input /></Form.Item>
          <Form.Item name="position" label="Position">
            <Select allowClear options={["POSITION_1", "POSITION_2", "POSITION_3"].map((p) => ({ value: p, label: p }))} />
          </Form.Item>
          <Form.Item name="template" label="Template"><Input /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- Section ------------------------- */
export function SectionPage() {
  const { data, isLoading } = useMetaList<any>("/product-sections", "product-sections");
  const create = useCreateMeta("/product-sections", "product-sections");
  const update = useUpdateMeta("/product-sections", "product-sections");
  const del = useDeleteMeta("/product-sections", "product-sections");
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Section Name", dataIndex: "name" },
  ];

  function openAdd() { setEditing(null); form.resetFields(); setOpen(true); }
  function openEdit(row: any) {
    setEditing(row);
    form.setFieldsValue({ name: row.name });
    setOpen(true);
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      if (editing) { await update.mutateAsync({ id: editing.id, payload: values }); message.success("Section updated"); }
      else { await create.mutateAsync(values); message.success("Section added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View Section" columns={columns} data={data} loading={isLoading}
        addLabel="Add Section" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.name}?`} />
      <Modal title={editing ? "Edit Section" : "Add Section"} open={open}
        onCancel={() => setOpen(false)} onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="name" label="Section Name" rules={[{ required: true }]}><Input /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}

/* ------------------------- HSN Code ------------------------- */
export function HsnPage() {
  const { data, isLoading } = useMetaList<any>("/hsn-codes", "hsn-codes");
  const create = useCreateMeta("/hsn-codes", "hsn-codes");
  const update = useUpdateMeta("/hsn-codes", "hsn-codes");
  const del = useDeleteMeta("/hsn-codes", "hsn-codes");
  const { data: types } = useProductTypeOptions();
  const { data: taxes } = useTaxes();
  const { data: rates } = useGstRates();
  const codeOptions = [...new Map((rates ?? []).filter((x) => x.kind === "HSN" && !x.valid_to).map((x) => [x.code, `${x.code} — ${x.description}`]))]
    .map(([value, label]) => ({ value, label }));
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "HSN Name", dataIndex: "hsn_name" },
    { title: "HSN Code", dataIndex: "hsn_code" },
    { title: "Product Type", render: (_v, r) => r.product_type?.label ?? "—" },
    { title: "HSN Type", dataIndex: "hsn_type", render: (v) => <Tag color={v === "Receipt" ? "blue" : "gold"}>{v}</Tag> },
    { title: "Tax (%)", dataIndex: "tax_pct", render: (v) => `${Number(v)} %` },
    { title: "Status", dataIndex: "is_active", render: (v) => <Tag color={v ? "green" : "default"}>{v ? "Active" : "Switched off"}</Tag> },
    { title: "Note", dataIndex: "note", width: 260, render: (v) => v || "—" },
  ];

  function openAdd() { setEditing(null); form.resetFields(); form.setFieldsValue({ hsn_type: "Issue", tax_pct: 0, is_active: true }); setOpen(true); }
  function openEdit(row: any) {
    setEditing(row);
    form.setFieldsValue({
      product_type_id: row.product_type?.id ?? null,
      hsn_name: row.hsn_name, hsn_code: row.hsn_code, hsn_type: row.hsn_type,
      tax_id: row.tax?.id ?? null, tax_pct: Number(row.tax_pct), is_active: row.is_active, note: row.note,
    });
    setOpen(true);
  }
  function onTaxChange(taxId: number) {
    const t = (taxes ?? []).find((x) => x.id === taxId);
    if (t) form.setFieldsValue({ tax_pct: Number(t.rate) });
  }
  async function onOk() {
    try {
      const values = await form.validateFields();
      const payload = { ...values, tax_pct: String(values.tax_pct ?? 0) };
      if (editing) { await update.mutateAsync({ id: editing.id, payload }); message.success("HSN code updated"); }
      else { await create.mutateAsync(payload); message.success("HSN code added"); }
      setOpen(false);
    } catch (e) {
      if ((e as { errorFields?: unknown }).errorFields) return;
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <>
      <MetaListPage title="View HSN Code" columns={columns} data={data} loading={isLoading}
        manage="gst:settings" addLabel="Add HSN Code" onAdd={openAdd} onEdit={openEdit}
        onDelete={(r) => del.mutateAsync(r.id)} deleteTitle={(r) => `Delete ${r.hsn_name}?`} />
      <Modal title={editing ? "Edit HSN Code" : "Add HSN Code"} open={open} width={560}
        onCancel={() => setOpen(false)} onOk={onOk} confirmLoading={create.isPending || update.isPending} okText="Save">
        <Form form={form} layout="vertical">
          <Form.Item name="product_type_id" label="Product Type" rules={[{ required: true }]}>
            <Select showSearch optionFilterProp="label" options={typeOpts(types)} />
          </Form.Item>
          <Form.Item name="hsn_name" label="HSN Name" rules={[{ required: true }]}><Input /></Form.Item>
          <Form.Item name="hsn_type" label="HSN Type" rules={[{ required: true }]}>
            <Select options={["Issue", "Receipt"].map((v) => ({ value: v, label: v }))} />
          </Form.Item>
          <Form.Item name="hsn_code" label="HSN Code" rules={[{ required: true }]} extra="Only a code listed in Settings → GST → Codes and rates.">
            <Select showSearch optionFilterProp="label" options={codeOptions} />
          </Form.Item>
          <Form.Item name="tax_id" label="Tax">
            <Select showSearch optionFilterProp="label" allowClear onChange={onTaxChange}
              placeholder="Select tax"
              options={(taxes ?? []).filter((t) => t.is_active || t.id === editing?.tax?.id).map((t) => ({ value: t.id, label: t.label }))} />
          </Form.Item>
          <Form.Item name="tax_pct" label="Tax (%)" rules={[{ required: true }]}>
            <InputNumber style={{ width: "100%" }} min={0} step={0.25} />
          </Form.Item>
          <Form.Item name="is_active" label="Active" valuePropName="checked" extra="Switch a code off instead of deleting it; records that use it keep it."><Checkbox /></Form.Item>
          <Form.Item name="note" label="Note"><Input maxLength={200} /></Form.Item>
        </Form>
      </Modal>
    </>
  );
}
