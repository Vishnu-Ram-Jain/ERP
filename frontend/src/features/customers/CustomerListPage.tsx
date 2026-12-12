import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Checkbox, Dropdown, Select, Tag, Typography } from "antd";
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
import { DataTable, type DataColumn } from "@/components/DataTable";
import { FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import {
  EMPTY_CUSTOMER_FILTERS, fetchCustomersPage, suggestCustomerMobiles, useCustomers, useDeleteCustomer, type Customer, type CustomerFilters,
} from "./api";
import { ReferralDetailsModal } from "./ReferralDetailsModal";

const inr = (v: string | number | null) =>
  v == null ? "—" : `₹${Number(v).toLocaleString("en-IN")}`;
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

export function CustomerListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  // Filters, search, sort, page, page size and hidden columns survive opening a customer
  // and coming back (ERP-DEV-012/013).
  const list = useListState<CustomerFilters>("customers", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE },
    search: "",
    filters: EMPTY_CUSTOMER_FILTERS,
    hidden: [],
    filtersOpen: false,
  });
  const listQuery = { ...list.query, search: list.search, filters: list.filters };
  const [referralFor, setReferralFor] = useState<Customer | null>(null);
  const [draft, setDraft] = useState<CustomerFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof CustomerFilters>(k: K, v: CustomerFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));

  const { data, isFetching } = useCustomers(listQuery);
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
      excel: { kind: "int" },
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
    { key: "no_of_sales", title: "No of Sales", dataIndex: "no_of_sales", align: "right", excel: { kind: "int" } },
    { key: "sales_value", title: "Sales Value", align: "right", render: (r) => inr(r.sales_value), exportValue: (r) => String(r.sales_value), excel: { kind: "money" } },
    { key: "last_purchase_date", title: "Last Purchase", render: (r) => d(r.last_purchase_date), exportValue: (r) => d(r.last_purchase_date), excel: { kind: "date", value: (r) => r.last_purchase_date } },
    { key: "last_visit_date", title: "Last Visit", render: (r) => d(r.last_visit_date), exportValue: (r) => d(r.last_visit_date), excel: { kind: "date", value: (r) => r.last_visit_date } },
    { key: "txn_value", title: "Txn Value", align: "right", render: (r) => inr(r.txn_value), exportValue: (r) => String(r.txn_value), excel: { kind: "money" } },
    { key: "credit_value", title: "Credit Value", align: "right", render: (r) => inr(r.credit_value), exportValue: (r) => String(r.credit_value), excel: { kind: "money" } },
    { key: "debit_value", title: "Debit Value", align: "right", render: (r) => inr(r.debit_value), exportValue: (r) => String(r.debit_value), excel: { kind: "money" } },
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
    { key: "referral_count", title: "Referral Count", dataIndex: "referral_count", align: "right", excel: { kind: "int" } },
    { key: "referral_points", title: "Referral Points", dataIndex: "referral_points", align: "right", excel: { kind: "number" } },
    { key: "referral_value", title: "Referral Value", align: "right", render: (r) => inr(r.referral_value), exportValue: (r) => String(r.referral_value), excel: { kind: "money" } },
    { key: "religion", title: "Religion", render: (r) => r.religion?.label ?? "—", exportValue: (r) => r.religion?.label ?? "" },
    { key: "dob", title: "DOB", render: (r) => d(r.dob), exportValue: (r) => d(r.dob), excel: { kind: "date", value: (r) => r.dob } },
    { key: "anniversary_date", title: "Anniversary", render: (r) => d(r.anniversary_date), exportValue: (r) => d(r.anniversary_date), excel: { kind: "date", value: (r) => r.anniversary_date } },
    { key: "enroll_date", title: "Enroll Date", sorter: true, render: (r) => d(r.enroll_date), exportValue: (r) => d(r.enroll_date), excel: { kind: "date", value: (r) => r.enroll_date } },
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
        loading={isFetching}
        total={data?.total ?? 0}
        query={list.query}
        onQueryChange={list.setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search name, mobile, email, ID…"
        exportName="customers"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Customers",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchCustomersPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          // "Chit Customer" unticked filters nothing, so it is not counted.
          activeCount: activeFilterCount({ ...list.filters, chit_only: list.filters.chit_only || undefined }),
          onSearch: () => list.applyFilters(trimFilters(draft)),
          onReset: () => { setDraft(EMPTY_CUSTOMER_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="Name"><TextFilter value={draft.name} onChange={(v) => set("name", v)} /></FilterField>
              <FilterField label="Customer Code"><TextFilter value={draft.code} onChange={(v) => set("code", v)} /></FilterField>
              <FilterField label="Contact (Mobile)"><TypeAheadInput value={draft.mobile} onChange={(v) => set("mobile", v)} queryKey={["customer-mobile"]} fetchSuggestions={suggestCustomerMobiles} /></FilterField>
              <FilterField label="Customer Type"><TextFilter value={draft.customer_type} onChange={(v) => set("customer_type", v)} /></FilterField>
              <FilterField label="City"><TextFilter value={draft.city} onChange={(v) => set("city", v)} /></FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} onChange={(v) => set("status", v)}
                  options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }]} />
              </FilterField>
              <FilterField label="Chit">
                <Checkbox checked={draft.chit_only} onChange={(e) => set("chit_only", e.target.checked)} style={{ marginTop: 5 }}>
                  Chit Customer only
                </Checkbox>
              </FilterField>
            </FilterGrid>
          ),
        }}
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
