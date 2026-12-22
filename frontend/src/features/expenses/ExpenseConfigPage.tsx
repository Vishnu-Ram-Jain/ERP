import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { App, Button, Card, Form, Input, Modal, Select, Space, Switch, Tabs, Tag, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { EditOutlined, PlusOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { type Category, type Subcategory, useCategories, useSaveCategory, useSaveSubcategory, useSubcategories } from "./api";

const ActiveTag = ({ on }: { on: boolean }) => <Tag color={on ? "green" : "default"}>{on ? "Active" : "Inactive"}</Tag>;

/** Expenses -> Expense Categories / Subcategories (owner 2026-12-18). A category or subcategory
 * is deactivated, never deleted: expenses already saved under it keep it. */
export function ExpenseConfigPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "categories";
  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>Expense Categories</Typography.Title>
      <Tabs
        activeKey={tab}
        onChange={(k) => setParams({ tab: k }, { replace: true })}
        items={[
          { key: "categories", label: "Categories", children: <CategoriesTab /> },
          { key: "subcategories", label: "Subcategories", children: <SubcategoriesTab /> },
        ]}
      />
    </Card>
  );
}

function CategoriesTab() {
  const { can } = useAuth();
  const manage = can("expense_meta:manage");
  const { data, isFetching } = useCategories();
  const [editing, setEditing] = useState<Category | "new" | null>(null);
  const [search, setSearch] = useState("");
  const rows = useMemo(() => (data ?? []).filter((c) => c.name.toLowerCase().includes(search.trim().toLowerCase())), [data, search]);
  const columns: ColumnsType<Category> = [
    { title: "Category", dataIndex: "name" },
    { title: "Description", dataIndex: "description" },
    { title: "Status", width: 110, render: (_, r) => <ActiveTag on={r.is_active} /> },
    ...(manage ? [{ title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center" as const, fixed: "left" as const,
      render: (_: unknown, r: Category) => <RowActions items={[{ key: "edit", icon: <EditOutlined />, label: "Edit category", onClick: () => setEditing(r) }]} /> }] : []),
  ];
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Input.Search allowClear placeholder="Search category" onChange={(e) => setSearch(e.target.value)} style={{ width: 260 }} />
        {manage && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>Add Category</Button>}
      </Space>
      <Table<Category> rowKey="id" size="small" loading={isFetching} columns={columns} dataSource={rows} pagination={{ pageSize: 50 }} />
      {editing && <CategoryModal row={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
    </Space>
  );
}

function CategoryModal({ row, onClose }: { row: Category | null; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSaveCategory();
  const [form] = Form.useForm<{ name: string; description: string; is_active: boolean }>();
  async function submit() {
    const v = await form.validateFields();
    try {
      await save.mutateAsync({ id: row?.id, name: v.name.trim(), description: (v.description ?? "").trim(), is_active: v.is_active });
      message.success(`Category ${v.name.trim()} saved.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not save the category."));
    }
  }
  return (
    <Modal open title={row ? `Edit ${row.name}` : "Add Category"} onCancel={onClose} onOk={submit} okText="Save"
      okButtonProps={{ loading: save.isPending }} destroyOnClose>
      <Form form={form} layout="vertical" initialValues={{ name: row?.name ?? "", description: row?.description ?? "", is_active: row?.is_active ?? true }}>
        <Form.Item name="name" label="Category" rules={[{ required: true, whitespace: true, message: "Enter the category." }]}>
          <Input maxLength={120} autoFocus />
        </Form.Item>
        <Form.Item name="description" label="Description"><Input.TextArea rows={2} maxLength={500} /></Form.Item>
        <Form.Item name="is_active" label="Active" valuePropName="checked"
          extra="An inactive category is not offered for new expenses; saved expenses keep it."><Switch /></Form.Item>
      </Form>
    </Modal>
  );
}

function SubcategoriesTab() {
  const { can } = useAuth();
  const manage = can("expense_meta:manage");
  const { data, isFetching } = useSubcategories();
  const { data: cats } = useCategories();
  const [editing, setEditing] = useState<Subcategory | "new" | null>(null);
  const [category, setCategory] = useState<number | undefined>();
  const rows = (data ?? []).filter((s) => !category || s.category.id === category);
  const columns: ColumnsType<Subcategory> = [
    { title: "Category", render: (_, r) => r.category.name },
    { title: "Subcategory", dataIndex: "name" },
    { title: "Description", dataIndex: "description" },
    { title: "Status", width: 110, render: (_, r) => <ActiveTag on={r.is_active} /> },
    ...(manage ? [{ title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center" as const, fixed: "left" as const,
      render: (_: unknown, r: Subcategory) => <RowActions items={[{ key: "edit", icon: <EditOutlined />, label: "Edit subcategory", onClick: () => setEditing(r) }]} /> }] : []),
  ];
  return (
    <Space direction="vertical" style={{ width: "100%" }}>
      <Space wrap>
        <Select allowClear placeholder="All categories" style={{ width: 240 }} value={category} onChange={setCategory}
          options={(cats ?? []).map((c) => ({ value: c.id, label: c.name }))} showSearch optionFilterProp="label" />
        {manage && <Button type="primary" icon={<PlusOutlined />} onClick={() => setEditing("new")}>Add Subcategory</Button>}
      </Space>
      <Table<Subcategory> rowKey="id" size="small" loading={isFetching} columns={columns} dataSource={rows} pagination={{ pageSize: 50 }} />
      {editing && <SubcategoryModal row={editing === "new" ? null : editing} categories={cats ?? []} onClose={() => setEditing(null)} />}
    </Space>
  );
}

function SubcategoryModal({ row, categories, onClose }: { row: Subcategory | null; categories: Category[]; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useSaveSubcategory();
  const [form] = Form.useForm<{ category_id: number; name: string; description: string; is_active: boolean }>();
  async function submit() {
    const v = await form.validateFields();
    try {
      await save.mutateAsync({ id: row?.id, category_id: v.category_id, name: v.name.trim(),
        description: (v.description ?? "").trim(), is_active: v.is_active });
      message.success(`Subcategory ${v.name.trim()} saved.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not save the subcategory."));
    }
  }
  const options = categories.filter((c) => c.is_active || c.id === row?.category.id).map((c) => ({ value: c.id, label: c.name }));
  return (
    <Modal open title={row ? `Edit ${row.name}` : "Add Subcategory"} onCancel={onClose} onOk={submit} okText="Save"
      okButtonProps={{ loading: save.isPending }} destroyOnClose>
      <Form form={form} layout="vertical"
        initialValues={{ category_id: row?.category.id, name: row?.name ?? "", description: row?.description ?? "", is_active: row?.is_active ?? true }}>
        <Form.Item name="category_id" label="Category" rules={[{ required: true, message: "Choose the category." }]}>
          <Select options={options} showSearch optionFilterProp="label" />
        </Form.Item>
        <Form.Item name="name" label="Subcategory" rules={[{ required: true, whitespace: true, message: "Enter the subcategory." }]}>
          <Input maxLength={120} />
        </Form.Item>
        <Form.Item name="description" label="Description"><Input.TextArea rows={2} maxLength={500} /></Form.Item>
        <Form.Item name="is_active" label="Active" valuePropName="checked"><Switch /></Form.Item>
      </Form>
    </Modal>
  );
}
