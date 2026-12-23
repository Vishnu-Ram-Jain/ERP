import { useState } from "react";
import { useGoBack } from "@/components/BackButton";
import { useNavigate, useParams } from "react-router-dom";
import {
  Button,
  Card,
  Checkbox,
  Col,
  DatePicker,
  Divider,
  Form,
  Input,
  InputNumber,
  Row,
  Space,
  Spin,
  Switch,
  Typography,
  App,
} from "antd";
import { SaveOutlined, SearchOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { LookupSelect } from "@/components/LookupSelect";
import { LOOKUP } from "@/features/lookups/api";
import { useCreateCustomer, useCustomer, useMobileCheck, useUpdateCustomer } from "./api";
import { isCheckableMobile, mobileTakenMessage } from "./mobile";
import { notSavedMessage, useWhatsAppCapture } from "@/features/whatsapp/WhatsAppCapture";
import { useDebouncedValue } from "@/core/useDebouncedValue";
import { isValidGstin, normaliseGstin } from "@/features/sales/saleRules";

const { Title } = Typography;

export function CustomerFormPage() {
  const { id } = useParams();
  const customerId = id ? Number(id) : undefined;
  const isEdit = Boolean(customerId);
  const navigate = useNavigate();
  const goBack = useGoBack("/customers");
  const { message } = App.useApp();
  const [form] = Form.useForm();
  const [pincodeLoading, setPincodeLoading] = useState(false);

  const { data: customer, isLoading } = useCustomer(customerId);
  const create = useCreateCustomer();
  const update = useUpdateCustomer(customerId ?? 0);

  // Phase 3, item 7: tell the user while typing if another customer already has the number.
  // Debounced; the query key holds the number, so only the latest answer is ever shown.
  const typedMobile: string | undefined = Form.useWatch("mobile", form);
  // WhatsApp number (D12): asked only when creating; on an existing customer it is changed on the profile.
  const wa = useWhatsAppCapture(isEdit ? null : typedMobile);
  const debouncedMobile = useDebouncedValue((typedMobile ?? "").trim(), 400);
  const mobileCheck = useMobileCheck(isCheckableMobile(debouncedMobile) ? debouncedMobile : null, customerId);
  const checkIsCurrent = debouncedMobile === (typedMobile ?? "").trim();
  const mobileTaken = checkIsCurrent && mobileCheck.data && !mobileCheck.data.available ? mobileCheck.data : null;

  const initialValues = customer
    ? {
        ...customer,
        dob: customer.dob ? dayjs(customer.dob) : null,
        anniversary_date: customer.anniversary_date ? dayjs(customer.anniversary_date) : null,
        enroll_date: customer.enroll_date ? dayjs(customer.enroll_date) : null,
        customer_type_id: customer.customer_type?.id ?? null,
        religion_id: customer.religion?.id ?? null,
        crm_status_id: customer.crm_status?.id ?? null,
        enquiry_source_id: customer.enquiry_source?.id ?? null,
        referred_by_id: customer.referred_by?.id ?? null,
        referral_points: Number(customer.referral_points),
        referral_value: Number(customer.referral_value),
      }
    : { home_country: "LOCAL", is_active: true, enroll_date: dayjs() };

  async function lookupPincode() {
    const pincode = form.getFieldValue("pincode");
    if (!pincode || String(pincode).length !== 6) {
      message.warning("Enter a 6-digit pincode first");
      return;
    }
    setPincodeLoading(true);
    try {
      const { data } = await api.get(`/geo/pincode/${pincode}`);
      form.setFieldsValue({ state: data.state, district: data.district });
      message.success(`${data.district}, ${data.state}`);
    } catch (err) {
      message.error(errorMessage(err, "Pincode lookup failed"));
    } finally {
      setPincodeLoading(false);
    }
  }

  async function onFinish(values: Record<string, unknown>) {
    if (mobileTaken) {
      message.error(mobileTakenMessage(mobileTaken));
      return;
    }
    if (!isEdit && wa.result.kind === "error") {
      message.error(wa.result.message);
      return;
    }
    const payload = {
      ...values,
      dob: values.dob ? dayjs(values.dob as dayjs.Dayjs).format("YYYY-MM-DD") : null,
      anniversary_date: values.anniversary_date
        ? dayjs(values.anniversary_date as dayjs.Dayjs).format("YYYY-MM-DD")
        : null,
      enroll_date: values.enroll_date
        ? dayjs(values.enroll_date as dayjs.Dayjs).format("YYYY-MM-DD")
        : null,
    };
    try {
      if (isEdit) {
        const updated = await update.mutateAsync(payload);
        message.success("Customer updated");
        navigate(`/customers/${updated.id}`);
      } else {
        const created = await create.mutateAsync(payload);
        message.success(`Customer created — ${created.code}`);
        const notSaved = await wa.afterCreate(created.id);
        if (notSaved) message.warning(notSavedMessage(notSaved), 8);
        navigate(`/customers/${created.id}`);
      }
    } catch (err) {
      message.error(errorMessage(err, "Could not save customer"));
    }
  }

  if (isEdit && isLoading) {
    return (
      <div style={{ display: "grid", placeItems: "center", padding: 80 }}>
        <Spin size="large" />
      </div>
    );
  }

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
        <Title level={3} style={{ margin: 0 }}>
          {isEdit ? "Edit Customer" : "Add Customer"}
        </Title>
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending || update.isPending} onClick={() => form.submit()}>
            Save
          </Button>
        </Space>
      </div>

      <Form form={form} layout="vertical" initialValues={initialValues} onFinish={onFinish} scrollToFirstError>
        <Card title="Basic Details" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="name" label="Name" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="mobile"
                label="Mobile"
                rules={[{ required: true }]}
                validateStatus={mobileTaken ? "error" : undefined}
                help={mobileTaken ? mobileTakenMessage(mobileTaken) : undefined}
                extra={checkIsCurrent && mobileCheck.isFetching ? "Checking the mobile number…" : undefined}
              >
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="email" label="Email">
                <Input type="email" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="customer_type_id" label="Customer Type">
                <LookupSelect category={LOOKUP.customerType} placeholder="Customer type" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="is_chit_customer" label="Chit Customer" valuePropName="checked">
                <Checkbox />
              </Form.Item>
            </Col>
            {!isEdit && wa.field && <Col xs={24}>{wa.field}</Col>}
          </Row>
        </Card>

        <Card title="Address" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="address" label="Address">
                <Input.TextArea rows={2} />
              </Form.Item>
            </Col>
            <Col xs={24} md={6}>
              <Form.Item label="Pincode" required>
                <Space.Compact style={{ width: "100%" }}>
                  <Form.Item name="pincode" noStyle rules={[{ required: true }]}>
                    <Input placeholder="6-digit pincode" />
                  </Form.Item>
                  <Button icon={<SearchOutlined />} loading={pincodeLoading} onClick={lookupPincode}>
                    Search
                  </Button>
                </Space.Compact>
              </Form.Item>
            </Col>
            <Col xs={24} md={6}>
              <Form.Item name="home_country" label="Home Country">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={6}>
              <Form.Item
                name="gstin"
                label="GSTIN"
                normalize={(v: string) => normaliseGstin(v ?? "")}
                rules={[{
                  validator: (_r, v: string) => (!v || isValidGstin(v) ? Promise.resolve()
                    : Promise.reject(new Error("Enter a valid 15-character GSTIN, e.g. 36ABCDE1234F1Z5"))),
                }]}
              >
                <Input placeholder="Optional (B2B bills)" maxLength={15} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="city" label="City">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="state" label="State">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="district" label="District">
                <Input />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card title="Personal & CRM" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="dob" label="Date of Birth">
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="anniversary_date" label="Anniversary Date">
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="religion_id" label="Religion">
                <LookupSelect category={LOOKUP.religion} placeholder="Religion" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="id_proof" label="ID Proof">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="crm_status_id" label="CRM Status">
                <LookupSelect category={LOOKUP.crmStatus} placeholder="CRM status" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="enquiry_source_id" label="Enquiry Source">
                <LookupSelect category={LOOKUP.enquirySource} placeholder="Enquiry source" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="enroll_date" label="Enroll Date">
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="is_active" label="Active" valuePropName="checked">
                <Switch />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card title="Referral" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="referred_by_id" label="Referred By">
                <LookupSelect category={LOOKUP.referredBy} placeholder="Referral source" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="referrer_name" label="Referrer Name">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="referrer_mobile" label="Referrer Mobile">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="referral_count" label="Referral Count">
                <InputNumber style={{ width: "100%" }} min={0} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="referral_points" label="Referral Points">
                <InputNumber style={{ width: "100%" }} min={0} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="referral_value" label="Referral Value">
                <InputNumber style={{ width: "100%" }} min={0} prefix="₹" />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Divider />
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={create.isPending || update.isPending} onClick={() => form.submit()}>
            Save
          </Button>
        </Space>
      </Form>
    </div>
  );
}
