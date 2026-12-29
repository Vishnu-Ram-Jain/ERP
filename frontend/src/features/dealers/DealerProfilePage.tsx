import { useNavigate, useParams } from "react-router-dom";
import { BackButton } from "@/components/BackButton";
import {
  Avatar,
  Button,
  Card,
  Descriptions,
  Empty,
  Space,
  Spin,
  Tabs,
  Tag,
  Typography,
} from "antd";
import { EditOutlined, ShopOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { REG_TYPE_LABEL } from "@/core/gstin";
import { BRAND } from "@/theme";
import { useDealer } from "./api";
import { balanceColor, balanceText } from "./balance";
import { DealerTransactionsTab } from "./DealerTransactionsTab";

const d = (v: string | null) => (v ? dayjs(v).format("DD MMM YYYY") : "—");
const inr = (v: string) => `₹${Number(v).toLocaleString("en-IN")}`;
const gm = (v: string) => `${Number(v).toLocaleString("en-IN")} gm`;

function ComingSoon({ module }: { module: string }) {
  return <Empty description={`${module} will appear here once the Product & Payment modules are added.`} />;
}

export function DealerProfilePage() {
  const { id } = useParams();
  const dealerId = Number(id);
  const navigate = useNavigate();
  const { can } = useAuth();
  const { data: dl, isLoading } = useDealer(dealerId);

  if (isLoading || !dl) {
    return <div style={{ display: "grid", placeItems: "center", padding: 80 }}><Spin size="large" /></div>;
  }

  const master = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="Unique ID">{dl.unique_id}</Descriptions.Item>
      <Descriptions.Item label="Short Code">{dl.short_code}</Descriptions.Item>
      <Descriptions.Item label="Type">{dl.type?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Metal Type">{dl.metal_type?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Contact">{dl.country_code} {dl.contact_number}</Descriptions.Item>
      <Descriptions.Item label="Landline">{dl.landline || "—"}</Descriptions.Item>
      <Descriptions.Item label="Email">{dl.email || "—"}</Descriptions.Item>
      <Descriptions.Item label="Enrollment Date">{d(dl.enroll_date)}</Descriptions.Item>
      <Descriptions.Item label="Address" span={2}>
        {[dl.address1, dl.address2, dl.landmark].filter(Boolean).join(", ") || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Pincode">{dl.pincode || "—"}</Descriptions.Item>
      <Descriptions.Item label="Country / State / District / Taluk">
        {[dl.country, dl.state, dl.district, dl.taluk].filter(Boolean).join(", ") || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="ID Proof">
        {dl.proof_type ? `${dl.proof_type.label}: ${dl.id_proof_number}` : dl.id_proof_number || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="GSTIN">{dl.gstin_number || "—"}</Descriptions.Item>
      <Descriptions.Item label="GST Registration Type">{REG_TYPE_LABEL[dl.gst_reg_type ?? ""] ?? "—"}</Descriptions.Item>
      {dl.gst_missing.length > 0 && <Descriptions.Item label="GST Details Missing"><Typography.Text type="warning">{dl.gst_missing.join(", ")}</Typography.Text></Descriptions.Item>}
      <Descriptions.Item label="Bill Adjust Type">{dl.bill_adjust_type?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Description">{dl.description || "—"}</Descriptions.Item>
    </Descriptions>
  );

  const financials = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      {/* ERP-DEV-011: Current Balance = Opening Balance + dealer ledger (purchases posted on Credit). */}
      <Descriptions.Item label="Current Balance (Value)">
        <b style={{ color: balanceColor(dl.balance_value) }}>{balanceText(dl.balance_value, "value")}</b>
      </Descriptions.Item>
      <Descriptions.Item label="Current Balance (Metal)">
        <b style={{ color: balanceColor(dl.balance_metal) }}>{balanceText(dl.balance_metal, "metal")}</b>
      </Descriptions.Item>
      <Descriptions.Item label="Opening Balance: Credit Value">{inr(dl.credit_value)}</Descriptions.Item>
      <Descriptions.Item label="Opening Balance: Debit Value">{inr(dl.debit_value)}</Descriptions.Item>
      <Descriptions.Item label="Opening Balance: Credit Metal">{gm(dl.credit_metal)}</Descriptions.Item>
      <Descriptions.Item label="Opening Balance: Debit Metal">{gm(dl.debit_metal)}</Descriptions.Item>
      <Descriptions.Item label="Min / Max Credit">{inr(dl.min_credit_value)} / {inr(dl.max_credit_value)}</Descriptions.Item>
      <Descriptions.Item label="Min / Max Debit">{inr(dl.min_debit_value)} / {inr(dl.max_debit_value)}</Descriptions.Item>
      <Descriptions.Item label="Dealer Tax">{dl.dealer_tax}%</Descriptions.Item>
      <Descriptions.Item label="Smith Tax">{dl.smith_tax}%</Descriptions.Item>
    </Descriptions>
  );

  return (
    <div>
      <Space style={{ marginBottom: 16 }}>
        <BackButton fallback="/dealers" />
      </Space>

      <Card style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "center" }}>
          <Avatar size={80} icon={<ShopOutlined />} style={{ background: BRAND.primary }} />
          <div style={{ flex: 1, minWidth: 240 }}>
            <Space align="center" wrap>
              <Typography.Title level={3} style={{ margin: 0 }}>{dl.name}</Typography.Title>
              <Tag color={dl.is_active ? "green" : "red"}>{dl.is_active ? "Active" : "Inactive"}</Tag>
            </Space>
            <div style={{ marginTop: 8, color: "#64748b" }}>
              <Space split="·" wrap>
                <span>{dl.unique_id}</span>
                <span>Code: {dl.short_code}</span>
                <span>{dl.type?.label ?? "Dealer"}</span>
                <span>{dl.metal_type?.label ?? "—"}</span>
              </Space>
            </div>
          </div>
          {can("dealer:update") && (
            <Button type="primary" icon={<EditOutlined />} onClick={() => navigate(`/dealers/${dl.id}/edit`)}>Edit Dealer</Button>
          )}
        </div>
      </Card>

      <Card>
        <Tabs
          items={[
            { key: "master", label: "Dealer Info", children: master },
            { key: "financials", label: "Credit / Debit", children: financials },
            { key: "invoice", label: "Purchase Invoice", children: <ComingSoon module="Purchase invoices" /> },
            { key: "approved", label: "Approved List", children: <ComingSoon module="Dealer approved list" /> },
            { key: "txn", label: "Transactions", children: <DealerTransactionsTab key={dl.id} dealerId={dl.id} shortCode={dl.short_code} /> },
          ]}
        />
      </Card>
    </div>
  );
}
