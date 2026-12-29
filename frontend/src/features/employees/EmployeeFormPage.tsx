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
  Select,
  Space,
  Spin,
  Switch,
  Typography,
  message,
} from "antd";
import { SaveOutlined, SearchOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { api, errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { LookupSelect } from "@/components/LookupSelect";
import { StateField, useSetState } from "@/components/StateField";
import { useBranchNames } from "@/features/branches/api";
import { LOOKUP } from "@/features/lookups/api";
import {
  useCreateEmployee,
  useEmployee,
  useEmployeeOptions,
  useUpdateEmployee,
} from "./api";

const { Title } = Typography;

export function EmployeeFormPage() {
  const { id } = useParams();
  const employeeId = id ? Number(id) : undefined;
  const isEdit = Boolean(employeeId);
  const navigate = useNavigate();
  const goBack = useGoBack("/employees");
  const { can } = useAuth();
  const [form] = Form.useForm();
  const [pincodeLoading, setPincodeLoading] = useState(false);
  const setState = useSetState(form);

  const { data: employee, isLoading: loadingEmployee } = useEmployee(employeeId);
  const { data: branches } = useBranchNames();
  const branchOptions = (branches ?? []).map((b) => ({ value: b.id, label: b.name }));
  const several = branchOptions.length > 1;
  const home = Form.useWatch("branch_id", form);
  const { data: options } = useEmployeeOptions();
  const create = useCreateEmployee();
  const update = useUpdateEmployee(employeeId ?? 0);

  const canSeeSalary = can("employee.salary:read");
  const canSeeBank = can("employee.bank:read");

  // Build initial values once employee (edit) is loaded.
  const initialValues = employee
    ? {
        ...employee,
        dob: employee.dob ? dayjs(employee.dob) : null,
        doj: employee.doj ? dayjs(employee.doj) : null,
        blood_group_id: employee.blood_group?.id ?? null,
        department_id: employee.department?.id ?? null,
        designation_id: employee.designation?.id ?? null,
        work_shift_id: employee.work_shift?.id ?? null,
        branch_id: employee.branch?.id,
        default_branch_id: employee.default_branch?.id,
        branch_ids: employee.branch_ids,
        reports_to_id: employee.reports_to?.id ?? null,
        bank: {
          bank_id: employee.bank?.bank?.id ?? null,
          account_number: employee.bank?.account_number ?? "",
          ifsc_code: employee.bank?.ifsc_code ?? "",
        },
        salary: { salary: employee.salary ? Number(employee.salary) : null },
      }
    : { country: "India", is_department_head: false, is_travel_trackable: false };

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
    const payload = {
      ...values,
      // With one branch nothing is asked: it is also the default one.
      default_branch_id: several ? values.default_branch_id : values.branch_id,
      dob: values.dob ? dayjs(values.dob as dayjs.Dayjs).format("YYYY-MM-DD") : null,
      doj: values.doj ? dayjs(values.doj as dayjs.Dayjs).format("YYYY-MM-DD") : null,
    };
    try {
      if (isEdit) {
        const updated = await update.mutateAsync(payload);
        message.success("Employee updated");
        navigate(`/employees/${updated.id}`);
      } else {
        const created = await create.mutateAsync(payload);
        message.success(`Employee created — code ${created.code}`);
        navigate(`/employees/${created.id}`);
      }
    } catch (err) {
      message.error(errorMessage(err, "Could not save employee"));
    }
  }

  if (isEdit && loadingEmployee) {
    return (
      <div style={{ display: "grid", placeItems: "center", padding: 80 }}>
        <Spin size="large" />
      </div>
    );
  }

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 16,
        }}
      >
        <Title level={3} style={{ margin: 0 }}>
          {isEdit ? "Edit Employee" : "Add Employee Details"}
        </Title>
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={create.isPending || update.isPending}
            onClick={() => form.submit()}
          >
            Save
          </Button>
        </Space>
      </div>

      <Form
        form={form}
        layout="vertical"
        initialValues={initialValues}
        onFinish={onFinish}
        requiredMark
        scrollToFirstError
      >
        <Card title="Personal Details" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item name="name" label="Name" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="father_husband_name" label="Father / Husband Name">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="gender" label="Gender">
                <Select
                  allowClear
                  options={["Male", "Female", "Other"].map((g) => ({
                    value: g,
                    label: g,
                  }))}
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="dob" label="Date of Birth" rules={[{ required: true }]}>
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="contact_number"
                label="Contact Number"
                rules={[{ required: true }]}
              >
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="alt_mobile" label="Alternate Mobile">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="email" label="Email">
                <Input type="email" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="secondary_email" label="Secondary Email">
                <Input type="email" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="blood_group_id" label="Blood Group">
                <LookupSelect category={LOOKUP.bloodGroup} placeholder="Blood group" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="emergency_contact" label="Emergency Contact Number">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="is_department_head"
                label="Is Department Head"
                valuePropName="checked"
              >
                <Checkbox />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card title="Company Information" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={8}>
              <Form.Item
                name="reports_to_id"
                label="Reports To"
                tooltip="Leave blank for the owner / top of the hierarchy"
              >
                <Select
                  allowClear
                  showSearch
                  optionFilterProp="label"
                  placeholder="Select (blank = top of hierarchy)"
                  options={(options ?? [])
                    .filter((o) => o.id !== employeeId)
                    .map((o) => ({
                      value: o.id,
                      label: `${o.name} (${o.code})`,
                    }))}
                />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="branch_id" label="Branch" rules={[{ required: true }]}>
                <Select options={branchOptions} />
              </Form.Item>
            </Col>
            {several && (<>
              <Col xs={24} md={8}>
                <Form.Item name="branch_ids" label="Also works in" tooltip="The branches this person may see and work in, besides the one on the left.">
                  <Select mode="multiple" disabled={!can("branch:manage")} options={branchOptions.map((b) => ({ ...b, disabled: b.value === home }))} />
                </Form.Item>
              </Col>
              <Col xs={24} md={8}>
                <Form.Item name="default_branch_id" label="Default Branch" rules={[{ required: true }]} tooltip="The branch that is open after the login.">
                  <Select options={branchOptions} />
                </Form.Item>
              </Col>
            </>)}
            <Col xs={24} md={8}>
              <Form.Item name="department_id" label="Department" rules={[{ required: true }]}>
                <LookupSelect category={LOOKUP.department} placeholder="Department" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="designation_id"
                label="Designation"
                rules={[{ required: true }]}
              >
                <LookupSelect category={LOOKUP.designation} placeholder="Designation" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="work_shift_id" label="Work Shift" rules={[{ required: true }]}>
                <LookupSelect category={LOOKUP.workShift} placeholder="Work shift" />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="pf_uan_no" label="PF UAN No">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="esi_ref_no" label="ESI Ref No">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="doj" label="Date of Joining" rules={[{ required: true }]}>
                <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        <Card title="Residential Address" style={{ marginBottom: 16 }}>
          <Row gutter={16}>
            <Col xs={24} md={12}>
              <Form.Item name="address1" label="Address 1" rules={[{ required: true }]}>
                <Input.TextArea rows={2} />
              </Form.Item>
            </Col>
            <Col xs={24} md={12}>
              <Form.Item name="address2" label="Address 2">
                <Input.TextArea rows={2} />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item label="Pincode" required>
                <Space.Compact style={{ width: "100%" }}>
                  <Form.Item name="pincode" noStyle rules={[{ required: true }]}>
                    <Input placeholder="6-digit pincode" />
                  </Form.Item>
                  <Button
                    icon={<SearchOutlined />}
                    loading={pincodeLoading}
                    onClick={lookupPincode}
                  >
                    Search
                  </Button>
                </Space.Compact>
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="country" label="Country" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <StateField countryField="country" required />
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="district" label="District" rules={[{ required: true }]}>
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="latitude" label="Latitude">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="longitude" label="Longitude">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item name="digipin" label="Digipin">
                <Input />
              </Form.Item>
            </Col>
            <Col xs={24} md={8}>
              <Form.Item
                name="is_travel_trackable"
                label="Is Travel Trackable"
                valuePropName="checked"
              >
                <Switch />
              </Form.Item>
            </Col>
          </Row>
        </Card>

        {canSeeBank && (
          <Card title="Bank Details" style={{ marginBottom: 16 }}>
            <Row gutter={16}>
              <Col xs={24} md={8}>
                <Form.Item name={["bank", "bank_id"]} label="Bank">
                  <LookupSelect category={LOOKUP.bank} placeholder="Select bank" />
                </Form.Item>
              </Col>
              <Col xs={24} md={8}>
                <Form.Item name={["bank", "account_number"]} label="Account Number">
                  <Input />
                </Form.Item>
              </Col>
              <Col xs={24} md={8}>
                <Form.Item name={["bank", "ifsc_code"]} label="IFSC Code">
                  <Input />
                </Form.Item>
              </Col>
            </Row>
          </Card>
        )}

        {canSeeSalary && (
          <Card title="Employee Salary Details" style={{ marginBottom: 16 }}>
            <Row gutter={16}>
              <Col xs={24} md={8}>
                <Form.Item label="Employee Name">
                  <Input value={employee?.name} disabled placeholder="—" />
                </Form.Item>
              </Col>
              <Col xs={24} md={8}>
                <Form.Item name={["salary", "salary"]} label="Salary">
                  <InputNumber
                    style={{ width: "100%" }}
                    min={0}
                    prefix="₹"
                    precision={2}
                  />
                </Form.Item>
              </Col>
            </Row>
          </Card>
        )}

        <Divider />
        <Space>
          <Button onClick={goBack}>Cancel</Button>
          <Button
            type="primary"
            icon={<SaveOutlined />}
            loading={create.isPending || update.isPending}
            onClick={() => form.submit()}
          >
            Save
          </Button>
        </Space>
      </Form>
    </div>
  );
}
