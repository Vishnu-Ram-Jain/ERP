import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Checkbox, Dropdown, Tag, Typography } from "antd";
import {
  DeleteOutlined,
  DollarOutlined,
  EditOutlined,
  EyeOutlined,
  MoreOutlined,
  PlusOutlined,
  ShareAltOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn, type QueryState } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { useCustomers, useDeleteCustomer, type Customer } from "./api";
import { ReferralDetailsModal } from "./ReferralDetailsModal";

const inr = (v: string | number | null) =>
  v == null ? "—" : `₹${Number(v).toLocaleString("en-IN")}`;
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

export function CustomerListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const [query, setQuery] = useState<QueryState>({ page: 1, pageSize: 50 });
  const [search, setSearch] = useState("");
  const [chitOnly, setChitOnly] = useState(false);
  const [referralFor, setReferralFor] = useState<Customer | null>(null);

  const { data, isLoading } = useCustomers({ ...query, search, chitOnly });
  const del = useDeleteCustomer();

  function confirmDelete(row: Customer) {
    modal.confirm({
      title: `Delete ${row.name}?`,
      content: "The customer will be removed from active lists. This can be recovered by an admin.",
      okText: "Delete",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await del.mutateAsync(row.id);
          message.success("Customer deleted");
        } catch (err) {
          message.error(errorMessage(err));
        }
      },
    });
  }

  const soon = (label: string) => ({
    key: label,
    label: `${label} (soon)`,
    disabled: true,
  });

  const columns: DataColumn<Customer>[] = [
    {
      key: "sno",
      title: "S.No",
      alwaysVisible: true,
      width: 64,
      render: (_r, i) => i + 1,
    },
    {
      key: "action",
      title: "Action",
      alwaysVisible: true,
      width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Profile", onClick: () => navigate(`/customers/${row.id}`) },
          ...(can("customer:update")
            ? [{ key: "edit", icon: <EditOutlined />, label: "Edit", onClick: () => navigate(`/customers/${row.id}/edit`) }]
            : []),
          { key: "ref", icon: <ShareAltOutlined />, label: "Referral Details", onClick: () => setReferralFor(row) },
          { type: "divider" as const },
          { ...soon("Advance"), icon: <DollarOutlined /> },
          soon("Visit Assignment"),
          soon("Enquiry"),
          soon("View KYC"),
          ...(can("customer:delete")
            ? [
                { type: "divider" as const },
                { key: "del", icon: <DeleteOutlined />, label: "Delete", danger: true, onClick: () => confirmDelete(row) },
              ]
            : []),
        ];
        return (
          <Dropdown menu={{ items }} trigger={["click"]}>
            <Button size="small" type="primary" ghost icon={<MoreOutlined />} />
          </Dropdown>
        );
      },
    },
    { key: "name", title: "Name", sorter: true, render: (r) => <Link to={`/customers/${r.id}`}>{r.name}</Link>, exportValue: (r) => r.name },
    { key: "email", title: "Email", dataIndex: "email" },
    { key: "mobile", title: "Mobile", dataIndex: "mobile", sorter: true },
    { key: "customer_type", title: "Customer Type", render: (r) => (r.customer_type ? <Tag>{r.customer_type.label}</Tag> : "—"), exportValue: (r) => r.customer_type?.label ?? "" },
    { key: "no_of_sales", title: "No of Sales", dataIndex: "no_of_sales", align: "right" },
    { key: "sales_value", title: "Sales Value", align: "right", render: (r) => inr(r.sales_value), exportValue: (r) => String(r.sales_value) },
    { key: "last_purchase_date", title: "Last Purchase", render: (r) => d(r.last_purchase_date), exportValue: (r) => d(r.last_purchase_date) },
    { key: "last_visit_date", title: "Last Visit", render: (r) => d(r.last_visit_date), exportValue: (r) => d(r.last_visit_date) },
    { key: "txn_value", title: "Txn Value", align: "right", render: (r) => inr(r.txn_value), exportValue: (r) => String(r.txn_value) },
    { key: "credit_value", title: "Credit Value", align: "right", render: (r) => inr(r.credit_value), exportValue: (r) => String(r.credit_value) },
    { key: "debit_value", title: "Debit Value", align: "right", render: (r) => inr(r.debit_value), exportValue: (r) => String(r.debit_value) },
    { key: "home_country", title: "Home Country", dataIndex: "home_country" },
    { key: "address", title: "Address", dataIndex: "address", width: 220 },
    { key: "pincode", title: "Pincode", dataIndex: "pincode" },
    { key: "id_proof", title: "ID Proof", dataIndex: "id_proof" },
    { key: "code", title: "Unique ID", dataIndex: "code", sorter: true },
    { key: "crm_status", title: "CRM Status", render: (r) => r.crm_status?.label ?? "—", exportValue: (r) => r.crm_status?.label ?? "" },
    { key: "is_active", title: "Active", render: (r) => <Tag color={r.is_active ? "green" : "red"}>{r.is_active ? "Active" : "Inactive"}</Tag>, exportValue: (r) => (r.is_active ? "Active" : "Inactive") },
    { key: "enquiry_source", title: "Enquiry Source", render: (r) => r.enquiry_source?.label ?? "—", exportValue: (r) => r.enquiry_source?.label ?? "" },
    { key: "referred_by", title: "Referred By", render: (r) => r.referred_by?.label ?? "—", exportValue: (r) => r.referred_by?.label ?? "" },
    { key: "referrer_name", title: "Referrer Name", dataIndex: "referrer_name" },
    { key: "referrer_mobile", title: "Referrer Mobile", dataIndex: "referrer_mobile" },
    { key: "referral_count", title: "Referral Count", dataIndex: "referral_count", align: "right" },
    { key: "referral_points", title: "Referral Points", dataIndex: "referral_points", align: "right" },
    { key: "referral_value", title: "Referral Value", align: "right", render: (r) => inr(r.referral_value), exportValue: (r) => String(r.referral_value) },
    { key: "religion", title: "Religion", render: (r) => r.religion?.label ?? "—", exportValue: (r) => r.religion?.label ?? "" },
    { key: "dob", title: "DOB", render: (r) => d(r.dob), exportValue: (r) => d(r.dob) },
    { key: "anniversary_date", title: "Anniversary", render: (r) => d(r.anniversary_date), exportValue: (r) => d(r.anniversary_date) },
    { key: "enroll_date", title: "Enroll Date", sorter: true, render: (r) => d(r.enroll_date), exportValue: (r) => d(r.enroll_date) },
    { key: "created_by_name", title: "Created By", dataIndex: "created_by_name" },
  ];

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>
          Customer Details
        </Typography.Title>
      </div>

      <DataTable<Customer>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isLoading}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={search}
        onSearchChange={(s) => {
          setSearch(s);
          setQuery((q) => ({ ...q, page: 1 }));
        }}
        searchPlaceholder="Search name, mobile, email, ID…"
        exportName="customers"
        leftToolbar={
          <Checkbox
            checked={chitOnly}
            onChange={(e) => {
              setChitOnly(e.target.checked);
              setQuery((q) => ({ ...q, page: 1 }));
            }}
          >
            Chit Customer
          </Checkbox>
        }
        rightToolbar={
          can("customer:create") && (
            <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/customers/new")}>
              Add Customer
            </GoldButton>
          )
        }
      />

      <ReferralDetailsModal
        customer={referralFor}
        open={Boolean(referralFor)}
        onClose={() => setReferralFor(null)}
      />
    </div>
  );
}
