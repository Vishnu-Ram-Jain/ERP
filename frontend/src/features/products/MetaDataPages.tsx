import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  App,
  Button,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Tag,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { ChangeCode, HsnList } from "@/features/gst/HsnList";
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
  const [recode, setRecode] = useState<any>(null);
  const [form] = Form.useForm();

  const columns: ColumnsType<any> = [
    sno(),
    { title: "Name", dataIndex: "name" },
    { title: "Product Type", render: (_v, r) => r.product_type?.label ?? "—" },
    { title: "HSN Code", dataIndex: "hsn_code", render: (v) => v || <Tag color="orange">Not set</Tag> },
    { title: "Section", dataIndex: "section", render: (v) => v || "-" },
    { title: "Description", dataIndex: "description", render: (v) => v || "-" },
  ];

  const current = (hsnCodes ?? []).find((x) => x.id === editing?.hsn_id);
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
      // Chosen once; after that it changes only with Change code, which also corrects purchases and bills.
      if (editing?.hsn_id) delete values.hsn_id;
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
          {editing?.hsn_id ? (
            <Form.Item label="HSN Code" extra="For stock, purchases and bills of this category.">
              <Space><b>{editing.hsn_code}</b>{canGst && current && <Button size="small" onClick={() => { setOpen(false); setRecode({ row: current, category: editing }); }}>Change code</Button>}</Space>
            </Form.Item>
          ) : (
            <Form.Item name="hsn_id" label="HSN Code" rules={[{ required: canGst || !editing, message: "Choose the HSN code" }]}
              extra={canGst ? "For stock, purchases and bills of this category." : "Only a user who may change GST settings can choose it, so ask them to add the category."}>
              <Select showSearch optionFilterProp="label" disabled={!canGst} placeholder="Choose"
                options={(hsnCodes ?? []).filter((x) => x.is_active).map((x) => ({ value: x.id, label: `${x.hsn_code} — ${x.hsn_name}` }))} />
            </Form.Item>
          )}
          <Form.Item name="section" label="Section"><Input /></Form.Item>
          <Form.Item name="description" label="Description"><Input.TextArea rows={2} /></Form.Item>
          <Form.Item name="visibility_mode" label="Visibility Mode">
            <Select options={[{ value: "WEB", label: "WEB" }, { value: "POS", label: "POS" }, { value: "BOTH", label: "BOTH" }]} />
          </Form.Item>
          <Form.Item name="order_no" label="Order No"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item>
        </Form>
      </Modal>
      {recode && <ChangeCode row={recode.row} category={recode.category} onClose={() => setRecode(null)} />}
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
/** The same list as Settings → GST → Codes and rates. */
export function HsnPage() {
  return <HsnList />;
}
