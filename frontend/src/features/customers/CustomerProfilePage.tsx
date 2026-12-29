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
import { EditOutlined, UserOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { REG_TYPE_LABEL } from "@/core/gstin";
import { BRAND } from "@/theme";
import { useCustomer } from "./api";
import { CustomerOrdersTab } from "@/features/orders/CustomerOrdersTab";
import { CustomerSchemeTab } from "@/features/schemes/CustomerSchemeTab";
import { CustomerBalanceTab, CustomerSalesTab } from "@/features/sales/CustomerSalesTabs";
import { CustomerWhatsAppTab } from "@/features/whatsapp/CustomerWhatsAppTab";

const d = (v: string | null) => (v ? dayjs(v).format("DD MMM YYYY") : "—");
const inr = (v: string | null) => (v == null ? "—" : `₹${Number(v).toLocaleString("en-IN")}`);

/** Placeholder tab for a module that isn't built yet. */
function ComingSoon({ module }: { module: string }) {
  return (
    <Empty
      description={`${module} information will appear here once the ${module} module is added.`}
    />
  );
}

export function CustomerProfilePage() {
  const { id } = useParams();
  const customerId = Number(id);
  const navigate = useNavigate();
  const { can } = useAuth();
  const { data: c, isLoading } = useCustomer(customerId);

  if (isLoading || !c) {
    return (
      <div style={{ display: "grid", placeItems: "center", padding: 80 }}>
        <Spin size="large" />
      </div>
    );
  }

  const overview = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="Unique ID">{c.code}</Descriptions.Item>
      <Descriptions.Item label="Customer Type">{c.customer_type?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Mobile">{c.mobile}</Descriptions.Item>
      <Descriptions.Item label="Email">{c.email || "—"}</Descriptions.Item>
      <Descriptions.Item label="Address" span={2}>{c.address || "—"}</Descriptions.Item>
      <Descriptions.Item label="Pincode">{c.pincode || "—"}</Descriptions.Item>
      <Descriptions.Item label="GSTIN">{c.gstin || "—"}</Descriptions.Item>
      <Descriptions.Item label="GST Registration Type">{REG_TYPE_LABEL[c.gst_reg_type ?? ""] ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="City / State / District">
        {[c.city, c.state, c.district].filter(Boolean).join(", ") || "—"}
      </Descriptions.Item>
      <Descriptions.Item label="Home Country">{c.home_country}</Descriptions.Item>
      <Descriptions.Item label="ID Proof">{c.id_proof || "—"}</Descriptions.Item>
      <Descriptions.Item label="Date of Birth">{d(c.dob)}</Descriptions.Item>
      <Descriptions.Item label="Anniversary">{d(c.anniversary_date)}</Descriptions.Item>
      <Descriptions.Item label="Religion">{c.religion?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="CRM Status">{c.crm_status?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Enquiry Source">{c.enquiry_source?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Enroll Date">{d(c.enroll_date)}</Descriptions.Item>
      <Descriptions.Item label="Created By">{c.created_by_name || "—"}</Descriptions.Item>
    </Descriptions>
  );

  const financials = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="No of Sales">{c.no_of_sales}</Descriptions.Item>
      <Descriptions.Item label="Sales Value">{inr(c.sales_value)}</Descriptions.Item>
      <Descriptions.Item label="Txn Value">{inr(c.txn_value)}</Descriptions.Item>
      <Descriptions.Item label="Credit Value">{inr(c.credit_value)}</Descriptions.Item>
      <Descriptions.Item label="Debit Value">{inr(c.debit_value)}</Descriptions.Item>
      <Descriptions.Item label="Last Purchase">{d(c.last_purchase_date)}</Descriptions.Item>
      <Descriptions.Item label="Last Visit">{d(c.last_visit_date)}</Descriptions.Item>
    </Descriptions>
  );

  const referrals = (
    <Descriptions bordered column={{ xs: 1, md: 2 }} size="middle">
      <Descriptions.Item label="Referred By">{c.referred_by?.label ?? "—"}</Descriptions.Item>
      <Descriptions.Item label="Referrer Name">{c.referrer_name || "—"}</Descriptions.Item>
      <Descriptions.Item label="Referrer Mobile">{c.referrer_mobile || "—"}</Descriptions.Item>
      <Descriptions.Item label="Referral Count">{c.referral_count}</Descriptions.Item>
      <Descriptions.Item label="Referral Points">{c.referral_points}</Descriptions.Item>
      <Descriptions.Item label="Referral Value">{inr(c.referral_value)}</Descriptions.Item>
    </Descriptions>
  );

  return (
    <div>
      <Space style={{ marginBottom: 16 }}>
        <BackButton fallback="/customers" />
      </Space>

      <Card style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "center" }}>
          <Avatar size={80} icon={<UserOutlined />} style={{ background: BRAND.primary }} />
          <div style={{ flex: 1, minWidth: 240 }}>
            <Space align="center" wrap>
              <Typography.Title level={3} style={{ margin: 0 }}>{c.name}</Typography.Title>
              <Tag color={c.is_active ? "green" : "red"}>{c.is_active ? "Active" : "Inactive"}</Tag>
              {c.is_chit_customer && <Tag color="gold">Chit</Tag>}
            </Space>
            <div style={{ marginTop: 8, color: "#64748b" }}>
              <Space split="·" wrap>
                <span>{c.code}</span>
                <span>{c.customer_type?.label ?? "Customer"}</span>
                <span>{c.mobile}</span>
              </Space>
            </div>
          </div>
          {can("customer:update") && (
            <Button type="primary" icon={<EditOutlined />} onClick={() => navigate(`/customers/${c.id}/edit`)}>
              Edit Customer
            </Button>
          )}
        </div>
      </Card>

      <Card>
        <Tabs
          items={[
            { key: "overview", label: "Overview", children: overview },
            { key: "financials", label: "Financials", children: financials },
            { key: "referrals", label: "Referrals", children: referrals },
            { key: "whatsapp", label: "WhatsApp", children: <CustomerWhatsAppTab customerId={c.id} /> },
            ...(can("sale:read") ? [{ key: "sales", label: "Sales", children: <CustomerSalesTab customerId={c.id} /> }] : []),
            { key: "balance", label: "Balance History", children: <CustomerBalanceTab customerId={c.id} customer={`${c.name} · ${c.mobile}`} /> },
            ...(can("order:read") ? [{ key: "orders", label: "Orders", children: <CustomerOrdersTab customerId={c.id} /> }] : []),
            { key: "repairs", label: "Repairs", children: <ComingSoon module="Repairs" /> },
            ...(can("scheme:read") ? [{ key: "savings", label: "Savings Scheme", children: <CustomerSchemeTab customerId={c.id} /> }] : []),
            { key: "advance", label: "Advance", children: <ComingSoon module="Advance" /> },
            { key: "visits", label: "Visits", children: <ComingSoon module="Visits" /> },
            { key: "kyc", label: "KYC", children: <ComingSoon module="KYC" /> },
          ]}
        />
      </Card>
    </div>
  );
}
