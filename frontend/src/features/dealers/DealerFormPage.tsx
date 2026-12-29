import { useState } from "react";
import { useGoBack } from "@/components/BackButton";
import { useNavigate, useParams } from "react-router-dom";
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
  Spin,
  Typography,
} from "antd";
import { SaveOutlined, SearchOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { GstFields, gstPayload } from "@/components/GstFields";
import { StateField, useSetState } from "@/components/StateField";
import { LookupSelect } from "@/components/LookupSelect";
import { LOOKUP } from "@/features/lookups/api";
import { useProductTypeOptions } from "@/features/products/api";
import { firstEntry } from "@/features/products/masterData";
import { useCreateDealer, useDealer, useUpdateDealer } from "./api";

const { Title } = Typography;

export function DealerFormPage() {
  const { id } = useParams();
  const dealerId = id ? Number(id) : undefined;
  const isEdit = Boolean(dealerId);
  const navigate = useNavigate();
  const goBack = useGoBack("/dealers");
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [pincodeLoading, setPincodeLoading] = useState(false);
  const setState = useSetState(form, "gstin_number");

  const { data: dealer, isLoading } = useDealer(dealerId);
  const { data: metalTypes } = useProductTypeOptions();
  const create = useCreateDealer();
  const update = useUpdateDealer(dealerId ?? 0);

  const initialValues = dealer
    ? {
        ...dealer,
        enroll_date: dealer.enroll_date ? dayjs(dealer.enroll_date) : null,
        type_id: dealer.type?.id ?? null,
        metal_type_id: dealer.metal_type?.id ?? null,
        proof_type_id: dealer.proof_type?.id ?? null,
        bill_adjust_type_id: dealer.bill_adjust_type?.id ?? null,
        cr_dr_value_type: Number(dealer.debit_value) > 0 ? "debit" : "credit",
        value_amount: Number(dealer.debit_value) > 0 ? Number(dealer.debit_value) : Number(dealer.credit_value),
        cr_dr_metal_type: Number(dealer.debit_metal) > 0 ? "debit" : "credit",
        metal_amount: Number(dealer.debit_metal) > 0 ? Number(dealer.debit_metal) : Number(dealer.credit_metal),
        min_credit_value: Number(dealer.min_credit_value),
        max_credit_value: Number(dealer.max_credit_value),
        min_debit_value: Number(dealer.min_debit_value),
        max_debit_value: Number(dealer.max_debit_value),
        dealer_tax: Number(dealer.dealer_tax),
        smith_tax: Number(dealer.smith_tax),
      }
    : {
        country: "India",
        country_code: "+91",
        enroll_date: dayjs(),
        cr_dr_value_type: "credit",
        value_amount: 0,
        cr_dr_metal_type: "credit",
        metal_amount: 0,
      };

  async function lookupPincode() {
    const pincode = form.getFieldValue("pincode");
    if (!pincode || String(pincode).length !== 6) {
      message.warning("Enter a 6-digit pincode first");
      return;
    }
    setPincodeLoading(true);
    try {
      const { data } = await api.get(`/geo/pincode/${pincode}`);
      setState(data.state);
      form.setFieldValue("district", data.district);
      message.success(`${data.district}, ${data.state}`);
    } catch (err) {
      message.error(errorMessage(err, "Pincode lookup failed"));
    } finally {
      setPincodeLoading(false);
    }
  }

  async function onFinish(values: Record<string, unknown>) {
    const valType = values.cr_dr_value_type as string;
    const valAmt = Number(values.value_amount ?? 0);
    const metType = values.cr_dr_metal_type as string;
    const metAmt = Number(values.metal_amount ?? 0);

    const payload: Record<string, unknown> = {
      ...values,
      ...gstPayload(values),
      enroll_date: values.enroll_date ? dayjs(values.enroll_date as dayjs.Dayjs).format("YYYY-MM-DD") : null,
      credit_value: valType === "credit" ? valAmt : 0,
      debit_value: valType === "debit" ? valAmt : 0,
      credit_metal: metType === "credit" ? metAmt : 0,
      debit_metal: metType === "debit" ? metAmt : 0,
    };
    delete payload.cr_dr_value_type;
    delete payload.value_amount;
    delete payload.cr_dr_metal_type;
    delete payload.metal_amount;

    try {
      if (isEdit) {
        const updated = await update.mutateAsync(payload);
        message.success("Dealer updated");
        navigate(`/dealers/${updated.id}`);
      } else {
        const created = await create.mutateAsync(payload);
        message.success(`Dealer created — ${created.unique_id}`);
        navigate(`/dealers/${created.id}`);
      }
    } catch (err) {
      message.error(errorMessage(err, "Could not save dealer"));
    }
  }

  if (isEdit && isLoading) {
    return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  }

  const crdrOptions = [
    { value: "credit", label: "Credit" },
    { value: "debit", label: "Debit" },
  ];

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
        <Title level={3} style={{ margin: 0 }}>{isEdit ? "Edit Dealer" : "Add Dealer Details"}</Title>
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending || update.isPending} onClick={() => form.submit()}>Save</Button>
        </Space>
      </div>

      <Form form={form} layout="vertical" initialValues={initialValues} onFinish={onFinish} scrollToFirstError>
        <Card title="Dealer Details" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={6}><Form.Item name="name" label="Name" rules={[{ required: true }]}><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="type_id" label="Type" rules={[{ required: true }]}><LookupSelect category={LOOKUP.dealerType} placeholder="Type" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="short_code" label="Short Code" rules={[{ required: true, min: 4, message: "More than 3 characters" }]}><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="metal_type_id" label="Product Type (Primary Metal)" rules={[{ required: true }]}><Select showSearch optionFilterProp="label" placeholder="Product type" notFoundContent={firstEntry(metalTypes, "Product Type")} options={(metalTypes ?? []).map((m) => ({ value: m.id, label: m.label }))} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="contact_number" label="Contact Number" rules={[{ required: true }]}><Input addonBefore="+91" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="email" label="Email Id"><Input type="email" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="landline" label="Landline"><Input placeholder="e.g. 0427267624" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="enroll_date" label="Enrollment Date" rules={[{ required: true }]}><DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" /></Form.Item></Col>
          </Row>
        </Card>

        <Card title="Opening Balance" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={6}><Form.Item name="cr_dr_value_type" label="Opening Balance CR/DR (Value)"><Select options={crdrOptions} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="value_amount" label="Opening Balance Value"><InputNumber style={{ width: "100%" }} min={0} prefix="₹" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="cr_dr_metal_type" label="Opening Balance CR/DR (Metal)"><Select options={crdrOptions} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="metal_amount" label="Opening Balance Metal (gm)"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="min_credit_value" label="Min Credit Value"><InputNumber style={{ width: "100%" }} min={0} prefix="₹" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="max_credit_value" label="Max Credit Value"><InputNumber style={{ width: "100%" }} min={0} prefix="₹" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="min_debit_value" label="Min Debit Value"><InputNumber style={{ width: "100%" }} min={0} prefix="₹" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="max_debit_value" label="Max Debit Value"><InputNumber style={{ width: "100%" }} min={0} prefix="₹" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="dealer_tax" label="Dealer Tax (%)"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="smith_tax" label="Smith Tax (%)"><InputNumber style={{ width: "100%" }} min={0} /></Form.Item></Col>
          </Row>
        </Card>

        <Card title="Address" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={6}><Form.Item name="address1" label="Address 1"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="address2" label="Address 2"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="landmark" label="Landmark"><Input /></Form.Item></Col>
            <Col xs={24} md={6}>
              <Form.Item label="Pincode">
                <Space.Compact style={{ width: "100%" }}>
                  <Form.Item name="pincode" noStyle><Input placeholder="Search Pincode" /></Form.Item>
                  <Button icon={<SearchOutlined />} loading={pincodeLoading} onClick={lookupPincode}>Search</Button>
                </Space.Compact>
              </Form.Item>
            </Col>
            <Col xs={24} md={6}><Form.Item name="country" label="Country" rules={[{ required: true }]}><Input /></Form.Item></Col>
            <Col xs={24} md={6}><StateField countryField="country" gstinField="gstin_number" required /></Col>
            <Col xs={24} md={6}><Form.Item name="district" label="District" rules={[{ required: true }]}><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="taluk" label="Taluk"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="latitude" label="Latitude"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="longitude" label="Longitude"><Input /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="digi_pincode" label="Digi Pincode"><Input /></Form.Item></Col>
            <Col xs={24} md={12}><Form.Item name="description" label="Description"><Input /></Form.Item></Col>
          </Row>
        </Card>

        <Card title="Identity & Tax" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={6}><Form.Item name="proof_type_id" label="ID Proof Type"><LookupSelect category={LOOKUP.proofType} placeholder="Proof type" /></Form.Item></Col>
            <Col xs={24} md={6}><Form.Item name="id_proof_number" label="ID Proof Number"><Input placeholder="e.g. MH1420110062821" /></Form.Item></Col>
            <GstFields gstinField="gstin_number" stored={dealer?.gstin_number} md={6} />
            <Col xs={24} md={6}><Form.Item name="bill_adjust_type_id" label="Bill Adjust Type"><LookupSelect category={LOOKUP.billAdjustType} placeholder="Bill adjust type" /></Form.Item></Col>
          </Row>
        </Card>

        <Divider />
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending || update.isPending} onClick={() => form.submit()}>Save</Button>
        </Space>
      </Form>
    </div>
  );
}
