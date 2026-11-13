import { useNavigate, useParams } from "react-router-dom";
import {
  Avatar,
  Button,
  Card,
  Descriptions,
  Empty,
  List,
  Space,
  Spin,
  Tabs,
  Tag,
  Typography,
  Upload,
  message,
} from "antd";
import {
  ArrowLeftOutlined,
  DeleteOutlined,
  EditOutlined,
  FileOutlined,
  UploadOutlined,
  UserOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { downloadProtectedFile, useProtectedFileUrl } from "@/core/protectedFiles";
import { BRAND } from "@/theme";
import {
  useDeleteDocument,
  useDocuments,
  useEmployee,
  useUploadDocument,
  useUploadPhoto,
} from "./api";

const fmtDate = (d: string | null) => (d ? dayjs(d).format("DD MMM YYYY") : "—");

export function EmployeeProfilePage() {
  const { id } = useParams();
  const employeeId = Number(id);
  const navigate = useNavigate();
  const { can } = useAuth();
  const { data: emp, isLoading } = useEmployee(employeeId);
  const uploadPhoto = useUploadPhoto(employeeId);
  const { data: docs } = useDocuments(employeeId);
  const uploadDoc = useUploadDocument(employeeId);
  const deleteDoc = useDeleteDocument(employeeId);
  // Photos/documents are served only to logged-in users with access — fetched with the token.
  const photoUrl = useProtectedFileUrl(emp?.photo_path);

  const canEdit = can("employee:update");

  if (isLoading || !emp) {
    return (
      <div style={{ display: "grid", placeItems: "center", padding: 80 }}>
        <Spin size="large" />
      </div>
    );
  }

  async function onPhoto(file: File) {
    try {
      await uploadPhoto.mutateAsync(file);
      message.success("Photo updated");
    } catch (err) {
      message.error(errorMessage(err));
    }
    return false;
  }

  async function onDoc(file: File) {
    try {
      await uploadDoc.mutateAsync({ file, title: file.name });
      message.success("Document uploaded");
    } catch (err) {
      message.error(errorMessage(err));
    }
    return false;
  }

  const personal = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="Name">{emp.name}</Descriptions.Item>
      <Descriptions.Item label="Father / Husband">
        {emp.father_husband_name || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Gender">{emp.gender || "—"}</Descriptions.Item>
      <Descriptions.Item label="Date of Birth">{fmtDate(emp.dob)}</Descriptions.Item>
      <Descriptions.Item label="Contact Number">{emp.contact_number}</Descriptions.Item>
      <Descriptions.Item label="Alternate Mobile">{emp.alt_mobile || "—"}</Descriptions.Item>
      <Descriptions.Item label="Email">{emp.email || "—"}</Descriptions.Item>
      <Descriptions.Item label="Secondary Email">
        {emp.secondary_email || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Blood Group">
        {emp.blood_group?.label || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Emergency Contact">
        {emp.emergency_contact || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Department">{emp.department?.label || "—"}</Descriptions.Item>
      <Descriptions.Item label="Work Shift">{emp.work_shift?.label || "—"}</Descriptions.Item>
      <Descriptions.Item label="Branch">{emp.branch?.name || "—"}</Descriptions.Item>
      <Descriptions.Item label="Default Branch">
        {emp.default_branch?.name || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="PF UAN No">{emp.pf_uan_no || "—"}</Descriptions.Item>
      <Descriptions.Item label="ESI Ref No">{emp.esi_ref_no || "—"}</Descriptions.Item>
      <Descriptions.Item label="Department Head">
        {emp.is_department_head ? "Yes" : "No"}
      </Descriptions.Item>
    </Descriptions>
  );

  const residential = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="Address 1" span={2}>
        {emp.address1 || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Address 2" span={2}>
        {emp.address2 || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Pincode">{emp.pincode || "—"}</Descriptions.Item>
      <Descriptions.Item label="Country">{emp.country || "—"}</Descriptions.Item>
      <Descriptions.Item label="State">{emp.state || "—"}</Descriptions.Item>
      <Descriptions.Item label="District">{emp.district || "—"}</Descriptions.Item>
      <Descriptions.Item label="Latitude">{emp.latitude || "—"}</Descriptions.Item>
      <Descriptions.Item label="Longitude">{emp.longitude || "—"}</Descriptions.Item>
      <Descriptions.Item label="Digipin">{emp.digipin || "—"}</Descriptions.Item>
      <Descriptions.Item label="Travel Trackable">
        {emp.is_travel_trackable ? "Yes" : "No"}
      </Descriptions.Item>
    </Descriptions>
  );

  const salaryTab = emp.salary === null ? (
    <Empty description="You don't have permission to view salary details" />
  ) : (
    <Descriptions bordered column={1} size="middle">
      <Descriptions.Item label="Employee">{emp.name}</Descriptions.Item>
      <Descriptions.Item label="Salary">
        ₹{Number(emp.salary).toLocaleString("en-IN")}
      </Descriptions.Item>
      {emp.bank && (
        <>
          <Descriptions.Item label="Bank">{emp.bank.bank?.label || "—"}</Descriptions.Item>
          <Descriptions.Item label="Account Number">
            {emp.bank.account_number || "—"}
          </Descriptions.Item>
          <Descriptions.Item label="IFSC">{emp.bank.ifsc_code || "—"}</Descriptions.Item>
        </>
      )}
    </Descriptions>
  );

  const documentsTab = (
    <div>
      {canEdit && (
        <Upload beforeUpload={onDoc} showUploadList={false} accept="application/pdf,image/jpeg,image/png,image/webp">
          <Button icon={<UploadOutlined />} loading={uploadDoc.isPending}>
            Upload Document
          </Button>
        </Upload>
      )}
      <List
        style={{ marginTop: 16 }}
        bordered
        locale={{ emptyText: "No documents" }}
        dataSource={docs ?? []}
        renderItem={(d) => (
          <List.Item
            actions={[
              <a
                key="view"
                onClick={() =>
                  downloadProtectedFile(d.file_path, d.title).catch((err) =>
                    message.error(errorMessage(err, "Could not download the document")),
                  )
                }
              >
                Download
              </a>,
              ...(canEdit
                ? [
                    <Button
                      key="del"
                      type="text"
                      danger
                      icon={<DeleteOutlined />}
                      onClick={() => deleteDoc.mutate(d.id)}
                    />,
                  ]
                : []),
            ]}
          >
            <List.Item.Meta avatar={<FileOutlined />} title={d.title} />
          </List.Item>
        )}
      />
    </div>
  );

  return (
    <div>
      <Space style={{ marginBottom: 16 }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/employees")}>
          Back
        </Button>
      </Space>

      <Card style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "center" }}>
          <div style={{ textAlign: "center" }}>
            <Avatar
              size={96}
              src={photoUrl || undefined}
              icon={<UserOutlined />}
              style={{ background: BRAND.primary }}
            />
            {canEdit && (
              <div style={{ marginTop: 8 }}>
                <Upload beforeUpload={onPhoto} showUploadList={false} accept="image/jpeg,image/png,image/webp">
                  <Button size="small" type="link" loading={uploadPhoto.isPending}>
                    Change photo
                  </Button>
                </Upload>
              </div>
            )}
          </div>
          <div style={{ flex: 1, minWidth: 240 }}>
            <Space align="center" wrap>
              <Typography.Title level={3} style={{ margin: 0 }}>
                {emp.name}
              </Typography.Title>
              <Tag color={emp.is_active ? "green" : "red"}>
                {emp.is_active ? "Active" : "Inactive"}
              </Tag>
            </Space>
            <div style={{ marginTop: 8, color: "#64748b" }}>
              <Space split="·" wrap>
                <span>Code: {emp.code}</span>
                <span>{emp.designation?.label ?? "—"}</span>
                <span>DOJ: {fmtDate(emp.doj)}</span>
                <span>Reports to: {emp.reports_to?.name ?? "—"}</span>
              </Space>
            </div>
          </div>
          {canEdit && (
            <Button
              type="primary"
              icon={<EditOutlined />}
              onClick={() => navigate(`/employees/${emp.id}/edit`)}
            >
              Edit Employee
            </Button>
          )}
        </div>
      </Card>

      <Card>
        <Tabs
          items={[
            { key: "personal", label: "Personal Information", children: personal },
            { key: "residential", label: "Residential Information", children: residential },
            { key: "salary", label: "Salary Details", children: salaryTab },
            { key: "documents", label: "Document Details", children: documentsTab },
          ]}
        />
      </Card>
    </div>
  );
}
