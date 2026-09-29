import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  App,
  Button,
  Col,
  Collapse,
  DatePicker,
  Dropdown,
  Input,
  Row,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import {
  DeleteOutlined,
  EditOutlined,
  EyeOutlined,
  MoreOutlined,
  PlusOutlined,
  ReloadOutlined,
  SearchOutlined,
} from "@ant-design/icons";
import dayjs, { type Dayjs } from "dayjs";
import { DataTable, type DataColumn, type QueryState } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { LOOKUP, useLookup } from "@/features/lookups/api";
import { useProductTypeOptions } from "@/features/products/api";
import { useDealers, useDeleteDealer, type Dealer, type DealerFilters } from "./api";

const inr = (v: string) => `₹${Number(v).toLocaleString("en-IN")}`;
const gm = (v: string) => `${Number(v).toLocaleString("en-IN")}`;
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

export function DealerListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const [query, setQuery] = useState<QueryState>({ page: 1, pageSize: 50 });
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState<DealerFilters>({});
  const [draft, setDraft] = useState<DealerFilters & { dates?: [Dayjs, Dayjs] | null }>({});

  const { data: types } = useLookup(LOOKUP.dealerType);
  const { data: metals } = useProductTypeOptions();
  const { data, isLoading } = useDealers({ ...query, search, ...filters });
  const del = useDeleteDealer();

  function applyFilters() {
    const { dates, ...rest } = draft;
    setFilters({
      ...rest,
      date_from: dates?.[0] ? dates[0].format("YYYY-MM-DD") : undefined,
      date_to: dates?.[1] ? dates[1].format("YYYY-MM-DD") : undefined,
    });
    setQuery((q) => ({ ...q, page: 1 }));
  }
  function resetFilters() {
    setDraft({});
    setFilters({});
    setQuery((q) => ({ ...q, page: 1 }));
  }

  function confirmDelete(row: Dealer) {
    modal.confirm({
      title: `Delete ${row.name}?`,
      content: "The dealer will be removed from active lists. Recoverable by an admin.",
      okText: "Delete",
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await del.mutateAsync(row.id);
          message.success("Dealer deleted");
        } catch (err) {
          message.error(errorMessage(err));
        }
      },
    });
  }

  const columns: DataColumn<Dealer>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 64, render: (_r, i) => (query.page - 1) * query.pageSize + i + 1 },
    {
      key: "action",
      title: "Action",
      alwaysVisible: true,
      width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Profile", onClick: () => navigate(`/dealers/${row.id}`) },
          ...(can("dealer:update") ? [{ key: "edit", icon: <EditOutlined />, label: "Edit", onClick: () => navigate(`/dealers/${row.id}/edit`) }] : []),
          ...(can("dealer:delete") ? [{ type: "divider" as const }, { key: "del", icon: <DeleteOutlined />, label: "Delete", danger: true, onClick: () => confirmDelete(row) }] : []),
        ];
        return (
          <Dropdown menu={{ items }} trigger={["click"]}>
            <Button size="small" type="primary" ghost icon={<MoreOutlined />} />
          </Dropdown>
        );
      },
    },
    { key: "unique_id", title: "Unique ID", dataIndex: "unique_id", sorter: true },
    { key: "name", title: "Dealer Name", sorter: true, render: (r) => <Link to={`/dealers/${r.id}`}>{r.name}</Link>, exportValue: (r) => r.name },
    { key: "short_code", title: "Short Code", dataIndex: "short_code", sorter: true },
    { key: "type", title: "Type", render: (r) => (r.type ? <Tag>{r.type.label}</Tag> : "—"), exportValue: (r) => r.type?.label ?? "" },
    { key: "metal_type", title: "Metal Type", render: (r) => (r.metal_type ? <Tag color="green">{r.metal_type.label}</Tag> : "—"), exportValue: (r) => r.metal_type?.label ?? "" },
    { key: "contact_number", title: "Contact", dataIndex: "contact_number" },
    { key: "enroll_date", title: "Enrollment Date", sorter: true, render: (r) => d(r.enroll_date), exportValue: (r) => d(r.enroll_date) },
    { key: "address1", title: "Address", dataIndex: "address1", width: 200 },
    { key: "id_proof", title: "ID Proof", render: (r) => (r.proof_type ? `${r.proof_type.label}: ${r.id_proof_number}` : r.id_proof_number || "—"), exportValue: (r) => r.id_proof_number },
    { key: "credit_value", title: "Credit Value", align: "right", render: (r) => inr(r.credit_value), exportValue: (r) => r.credit_value },
    { key: "debit_value", title: "Debit Value", align: "right", render: (r) => inr(r.debit_value), exportValue: (r) => r.debit_value },
    { key: "min_debit_value", title: "Min Debit", align: "right", render: (r) => inr(r.min_debit_value), exportValue: (r) => r.min_debit_value },
    { key: "max_debit_value", title: "Max Debit", align: "right", render: (r) => inr(r.max_debit_value), exportValue: (r) => r.max_debit_value },
    { key: "min_credit_value", title: "Min Credit", align: "right", render: (r) => inr(r.min_credit_value), exportValue: (r) => r.min_credit_value },
    { key: "max_credit_value", title: "Max Credit", align: "right", render: (r) => inr(r.max_credit_value), exportValue: (r) => r.max_credit_value },
    { key: "landline", title: "Landline", dataIndex: "landline" },
    { key: "credit_metal", title: "Credit Metal", align: "right", render: (r) => gm(r.credit_metal), exportValue: (r) => r.credit_metal },
    { key: "debit_metal", title: "Debit Metal", align: "right", render: (r) => gm(r.debit_metal), exportValue: (r) => r.debit_metal },
    { key: "state", title: "State", dataIndex: "state" },
    { key: "district", title: "District", dataIndex: "district" },
    { key: "taluk", title: "Taluk", dataIndex: "taluk" },
    { key: "dealer_tax", title: "Dealer Tax", align: "right", dataIndex: "dealer_tax" },
    { key: "smith_tax", title: "Smith Tax", align: "right", dataIndex: "smith_tax" },
    { key: "bill_adjust_type", title: "Bill Adjust Type", render: (r) => r.bill_adjust_type?.label ?? "—", exportValue: (r) => r.bill_adjust_type?.label ?? "" },
  ];

  const t = data?.page_totals;

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>
          View Dealer Details
        </Typography.Title>
      </div>

      <Collapse
        style={{ marginBottom: 16 }}
        items={[
          {
            key: "filters",
            label: "Search / Filter",
            children: (
              <Row gutter={[12, 12]}>
                <Col xs={24} md={6}><Input placeholder="Dealer Name" value={draft.name} onChange={(e) => setDraft((s) => ({ ...s, name: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="Contact Number" value={draft.contact_number} onChange={(e) => setDraft((s) => ({ ...s, contact_number: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Select allowClear placeholder="Type" style={{ width: "100%" }} value={draft.type_id} options={(types ?? []).map((x) => ({ value: x.id, label: x.label }))} onChange={(v) => setDraft((s) => ({ ...s, type_id: v }))} /></Col>
                <Col xs={24} md={6}><Select allowClear placeholder="Metal Type" style={{ width: "100%" }} value={draft.metal_type_id} options={(metals ?? []).map((x) => ({ value: x.id, label: x.label }))} onChange={(v) => setDraft((s) => ({ ...s, metal_type_id: v }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="Short Code" value={draft.short_code} onChange={(e) => setDraft((s) => ({ ...s, short_code: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="Address" value={draft.address} onChange={(e) => setDraft((s) => ({ ...s, address: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="State" value={draft.state} onChange={(e) => setDraft((s) => ({ ...s, state: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="District" value={draft.district} onChange={(e) => setDraft((s) => ({ ...s, district: e.target.value }))} /></Col>
                <Col xs={24} md={6}><Input placeholder="Taluk" value={draft.taluk} onChange={(e) => setDraft((s) => ({ ...s, taluk: e.target.value }))} /></Col>
                <Col xs={24} md={12}>
                  <DatePicker.RangePicker
                    style={{ width: "100%" }}
                    format="DD-MM-YYYY"
                    placeholder={["Enrollment From", "Enrollment To"]}
                    value={draft.dates ?? null}
                    onChange={(v) => setDraft((s) => ({ ...s, dates: v as [Dayjs, Dayjs] | null }))}
                  />
                </Col>
                <Col xs={24} md={6}>
                  <Space>
                    <Button type="primary" icon={<SearchOutlined />} onClick={applyFilters}>Search</Button>
                    <Button icon={<ReloadOutlined />} onClick={resetFilters}>Reset</Button>
                  </Space>
                </Col>
              </Row>
            ),
          },
        ]}
      />

      <DataTable<Dealer>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isLoading}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={search}
        onSearchChange={(s) => { setSearch(s); setQuery((q) => ({ ...q, page: 1 })); }}
        searchPlaceholder="Search name, short code, ID, contact…"
        exportName="dealers"
        rightToolbar={
          can("dealer:create") && (
            <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/dealers/new")}>
              Add Dealer
            </GoldButton>
          )
        }
      />

      {t && (
        <div style={{ marginTop: 12, padding: "10px 16px", background: "#f0fdfa", border: "1px solid #99f6e4", borderRadius: 8, display: "flex", gap: 24, flexWrap: "wrap" }}>
          <Typography.Text strong>Page Total:</Typography.Text>
          <span>Count: <b>{t.count}</b></span>
          <span>Value CR: <b>{inr(t.credit_value)}</b></span>
          <span>Value DR: <b>{inr(t.debit_value)}</b></span>
          <span>Metal CR: <b>{gm(t.credit_metal)} gm</b></span>
          <span>Metal DR: <b>{gm(t.debit_metal)} gm</b></span>
        </div>
      )}
    </div>
  );
}
