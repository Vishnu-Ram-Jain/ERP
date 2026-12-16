import { useEffect } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  App,
  Button,
  Card,
  Col,
  Form,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Typography,
} from "antd";
import { MinusCircleOutlined, PlusOutlined, SaveOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import {
  useCategoryOptions,
  useCreateMeta,
  useMetaList,
  useProductTypeOptions,
  useSubcategoryOptions,
  useUpdateMeta,
} from "./api";

const opts = (arr: { id: number; label?: string; name?: string }[] | undefined) =>
  (arr ?? []).map((x) => ({ value: x.id, label: x.label ?? x.name }));

/* ============================= Subcategory ============================= */
export function SubcategoryFormPage() {
  const { id } = useParams();
  const isEdit = Boolean(id);
  const nav = useNavigate();
  const { message } = App.useApp();
  const [form] = Form.useForm();

  const { data: types } = useProductTypeOptions();
  const { data: cats } = useCategoryOptions();
  const { data: list } = useMetaList<any>("/product-subcategories", "product-subcategories");
  const create = useCreateMeta("/product-subcategories", "product-subcategories");
  const update = useUpdateMeta("/product-subcategories", "product-subcategories");

  const editing = isEdit ? (list ?? []).find((s) => s.id === Number(id)) : null;
  useEffect(() => {
    if (isEdit && editing) {
      form.setFieldsValue({
        rows: [
          {
            product_type_id: editing.product_type?.id ?? null,
            category_id: editing.category?.id ?? null,
            name: editing.name,
            tag_prefix: editing.tag_prefix,
            min_discount: Number(editing.min_discount),
            max_discount: Number(editing.max_discount),
            description: editing.description,
          },
        ],
      });
    }
  }, [isEdit, editing, form]);

  async function onFinish(values: { rows: Record<string, unknown>[] }) {
    const rows = values.rows ?? [];
    try {
      if (isEdit) {
        // Short Code is no longer entered (ERP-DEV-014). The server replaces every field on
        // update, so the stored value is sent back unchanged (historical data; like the Tag
        // Prefix, it no longer takes part in new Tag Numbers).
        await update.mutateAsync({ id: Number(id), payload: { ...rows[0], short_code: editing?.short_code ?? "" } });
        message.success("Subcategory updated");
      } else {
        for (const r of rows) await create.mutateAsync(r);
        message.success(`${rows.length} subcategor${rows.length > 1 ? "ies" : "y"} added`);
      }
      nav("/products/meta/subcategory");
    } catch (e) {
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <Form form={form} layout="vertical" onFinish={onFinish} initialValues={{ rows: [{}] }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 16 }}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {isEdit ? "Edit Subcategory" : "Add Subcategory"}
        </Typography.Title>
        <Space>
          <Button onClick={() => nav("/products/meta/subcategory")}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} onClick={() => form.submit()}
            loading={create.isPending || update.isPending}>
            Save
          </Button>
        </Space>
      </div>
      <Card>
        <Form.List name="rows">
          {(fields, { add, remove }) => (
            <>
              {fields.map(({ key, name }) => (
                <Row gutter={12} key={key}>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "product_type_id"]} label="Type" rules={[{ required: true }]}>
                      <Select showSearch optionFilterProp="label" options={opts(types)} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "category_id"]} label="Category" rules={[{ required: true }]}>
                      <Select showSearch optionFilterProp="label" options={opts(cats)} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={8}>
                    <Form.Item name={[name, "name"]} label="Name" rules={[{ required: true }]}>
                      <Input />
                    </Form.Item>
                  </Col>
                  <Col xs={12} md={3}>
                    <Form.Item name={[name, "tag_prefix"]} label="Tag Prefix (legacy)"
                      tooltip="Legacy data, kept for reference. It is not used for new Tag Numbers: every new Tag Number is an 8-digit number generated automatically.">
                      <Input />
                    </Form.Item>
                  </Col>
                  <Col xs={6} md={1}>
                    <Form.Item name={[name, "min_discount"]} label="Min%">
                      <InputNumber min={0} style={{ width: "100%" }} />
                    </Form.Item>
                  </Col>
                  <Col xs={6} md={1}>
                    <Form.Item name={[name, "max_discount"]} label="Max%">
                      <InputNumber min={0} style={{ width: "100%" }} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "description"]} label="Description">
                      <Input />
                    </Form.Item>
                  </Col>
                  {!isEdit && (
                    <Col xs={24} md={2}>
                      <Form.Item label=" ">
                        <Button danger icon={<MinusCircleOutlined />} onClick={() => remove(name)}
                          disabled={fields.length === 1} />
                      </Form.Item>
                    </Col>
                  )}
                </Row>
              ))}
              {!isEdit && (
                <Button type="dashed" onClick={() => add({})} icon={<PlusOutlined />} block>
                  Add another row
                </Button>
              )}
            </>
          )}
        </Form.List>
      </Card>
    </Form>
  );
}

/* ============================= Specifications ============================= */
export function SpecificationFormPage() {
  const { id } = useParams();
  const isEdit = Boolean(id);
  const nav = useNavigate();
  const { message } = App.useApp();
  const [form] = Form.useForm();

  const { data: types } = useProductTypeOptions();
  const { data: cats } = useCategoryOptions();
  const { data: subs } = useSubcategoryOptions();
  const { data: list } = useMetaList<any>("/product-specifications", "product-specifications");
  const create = useCreateMeta("/product-specifications", "product-specifications");
  const update = useUpdateMeta("/product-specifications", "product-specifications");

  const editing = isEdit ? (list ?? []).find((s) => s.id === Number(id)) : null;
  useEffect(() => {
    if (isEdit && editing) {
      form.setFieldsValue({
        rows: [
          {
            product_type_id: editing.product_type?.id ?? null,
            category_id: editing.category?.id ?? null,
            subcategory_id: editing.subcategory?.id ?? null,
            name: editing.name,
            value: editing.value,
          },
        ],
      });
    }
  }, [isEdit, editing, form]);

  async function onFinish(values: { rows: Record<string, unknown>[] }) {
    const rows = values.rows ?? [];
    try {
      if (isEdit) {
        await update.mutateAsync({ id: Number(id), payload: rows[0] });
        message.success("Specification updated");
      } else {
        for (const r of rows) await create.mutateAsync(r);
        message.success(`${rows.length} specification${rows.length > 1 ? "s" : ""} added`);
      }
      nav("/products/meta/specifications");
    } catch (e) {
      message.error(errorMessage(e, "Could not save"));
    }
  }

  return (
    <Form form={form} layout="vertical" onFinish={onFinish} initialValues={{ rows: [{}] }}>
      <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 16 }}>
        <Typography.Title level={3} style={{ margin: 0 }}>
          {isEdit ? "Edit Specification" : "Add Specifications"}
        </Typography.Title>
        <Space>
          <Button onClick={() => nav("/products/meta/specifications")}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} onClick={() => form.submit()}
            loading={create.isPending || update.isPending}>
            Save
          </Button>
        </Space>
      </div>
      <Card>
        <Form.List name="rows">
          {(fields, { add, remove }) => (
            <>
              {fields.map(({ key, name }) => (
                <Row gutter={12} key={key}>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "product_type_id"]} label="Metal Type" rules={[{ required: true }]}>
                      <Select showSearch optionFilterProp="label" options={opts(types)} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "category_id"]} label="Category">
                      <Select allowClear showSearch optionFilterProp="label" options={opts(cats)} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={5}>
                    <Form.Item name={[name, "subcategory_id"]} label="Subcategory">
                      <Select allowClear showSearch optionFilterProp="label" options={opts(subs)} />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={3}>
                    <Form.Item name={[name, "name"]} label="Name" rules={[{ required: true }]}>
                      <Input placeholder="Ex: Size_5" />
                    </Form.Item>
                  </Col>
                  <Col xs={24} md={3}>
                    <Form.Item name={[name, "value"]} label="Value" rules={[{ required: true }]}>
                      <Input placeholder="Ex: 5" />
                    </Form.Item>
                  </Col>
                  {!isEdit && (
                    <Col xs={24} md={2}>
                      <Form.Item label=" ">
                        <Button danger icon={<MinusCircleOutlined />} onClick={() => remove(name)}
                          disabled={fields.length === 1} />
                      </Form.Item>
                    </Col>
                  )}
                </Row>
              ))}
              {!isEdit && (
                <Button type="dashed" onClick={() => add({})} icon={<PlusOutlined />} block>
                  Add another row
                </Button>
              )}
            </>
          )}
        </Form.List>
      </Card>
    </Form>
  );
}
