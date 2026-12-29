import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Select, Tooltip, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import { DeleteOutlined, EditOutlined, EyeOutlined, PlusOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { GoldButton } from "@/components/GoldButton";
import { useStateNames } from "@/components/StateField";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { LOOKUP, useLookup } from "@/features/lookups/api";
import { useProductTypeOptions } from "@/features/products/api";
import { EMPTY_DEALER_FILTERS, fetchDealersPage, suggestDealerContacts, useDealers, useDeleteDealer, type Dealer, type DealerFilters } from "./api";
import { balanceColor, balanceText } from "./balance";
import { DealerFilterSelect } from "@/components/EntityFilterSelect";

const inr = (v: string) => `₹${Number(v).toLocaleString("en-IN")}`;
const gm = (v: string) => `${Number(v).toLocaleString("en-IN")}`;
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

export function DealerListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  // Filters, search, sort, page, page size and hidden columns survive opening a dealer
  // and coming back (ERP-DEV-012/013).
  const list = useListState<DealerFilters>("dealers", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE },
    search: "",
    filters: EMPTY_DEALER_FILTERS,
    hidden: [],
    filtersOpen: false,
  });
  const listQuery = { ...list.query, search: list.search, filters: list.filters };
  const { data: types } = useLookup(LOOKUP.dealerType);
  const { data: metals } = useProductTypeOptions();
  const states = useStateNames();
  const { data, isFetching } = useDealers(listQuery);
  const del = useDeleteDealer();
  const [draft, setDraft] = useState<DealerFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof DealerFilters>(k: K, v: DealerFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);

  function applyDraft() {
    if (rangeError) { message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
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
    { key: "sno", title: "S.No", alwaysVisible: true, width: 64, render: (_r, i) => i + 1, excel: { kind: "int" } },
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
          <RowActions items={items} />
        );
      },
    },
    { key: "unique_id", title: "Unique ID", dataIndex: "unique_id", sorter: true },
    { key: "name", title: "Dealer Name", sorter: true, render: (r) => <Link to={`/dealers/${r.id}`}>{r.name}</Link>, exportValue: (r) => r.name },
    { key: "short_code", title: "Short Code", dataIndex: "short_code", sorter: true },
    { key: "type", title: "Type", render: (r) => (r.type ? <Tag>{r.type.label}</Tag> : "—"), exportValue: (r) => r.type?.label ?? "" },
    { key: "metal_type", title: "Metal Type", render: (r) => (r.metal_type ? <Tag color="green">{r.metal_type.label}</Tag> : "—"), exportValue: (r) => r.metal_type?.label ?? "" },
    { key: "contact_number", title: "Contact", dataIndex: "contact_number" },
    { key: "enroll_date", title: "Enrollment Date", sorter: true, render: (r) => d(r.enroll_date), exportValue: (r) => d(r.enroll_date), excel: { kind: "date", value: (r) => r.enroll_date } },
    { key: "address1", title: "Address", dataIndex: "address1", width: 200 },
    { key: "gst_missing", title: "GST Details", render: (r) => (r.gst_missing.length ? <Tooltip title={`Missing: ${r.gst_missing.join(", ")}`}><Tag color="orange">Missing</Tag></Tooltip> : <Tag color="green">Complete</Tag>), exportValue: (r) => (r.gst_missing.length ? `Missing: ${r.gst_missing.join(", ")}` : "Complete") },
    { key: "id_proof", title: "ID Proof", render: (r) => (r.proof_type ? `${r.proof_type.label}: ${r.id_proof_number}` : r.id_proof_number || "—"), exportValue: (r) => r.id_proof_number },
    // Current Balance (ERP-DEV-011): opening + dealer ledger, value and metal kept apart.
    { key: "balance_value", title: "Current Balance (Value)", align: "right", render: (r) => <span style={{ color: balanceColor(r.balance_value), fontWeight: 600 }}>{balanceText(r.balance_value, "value")}</span>, exportValue: (r) => r.balance_value, excel: { kind: "money" } },
    { key: "balance_metal", title: "Current Balance (Metal)", align: "right", render: (r) => <span style={{ color: balanceColor(r.balance_metal), fontWeight: 600 }}>{balanceText(r.balance_metal, "metal")}</span>, exportValue: (r) => r.balance_metal, excel: { kind: "weight" } },
    { key: "credit_value", title: "Opening Credit Value", align: "right", render: (r) => inr(r.credit_value), exportValue: (r) => r.credit_value, excel: { kind: "money" } },
    { key: "debit_value", title: "Opening Debit Value", align: "right", render: (r) => inr(r.debit_value), exportValue: (r) => r.debit_value, excel: { kind: "money" } },
    { key: "min_debit_value", title: "Min Debit", align: "right", render: (r) => inr(r.min_debit_value), exportValue: (r) => r.min_debit_value, excel: { kind: "money" } },
    { key: "max_debit_value", title: "Max Debit", align: "right", render: (r) => inr(r.max_debit_value), exportValue: (r) => r.max_debit_value, excel: { kind: "money" } },
    { key: "min_credit_value", title: "Min Credit", align: "right", render: (r) => inr(r.min_credit_value), exportValue: (r) => r.min_credit_value, excel: { kind: "money" } },
    { key: "max_credit_value", title: "Max Credit", align: "right", render: (r) => inr(r.max_credit_value), exportValue: (r) => r.max_credit_value, excel: { kind: "money" } },
    { key: "landline", title: "Landline", dataIndex: "landline" },
    { key: "credit_metal", title: "Opening Credit Metal", align: "right", render: (r) => gm(r.credit_metal), exportValue: (r) => r.credit_metal, excel: { kind: "weight" } },
    { key: "debit_metal", title: "Opening Debit Metal", align: "right", render: (r) => gm(r.debit_metal), exportValue: (r) => r.debit_metal, excel: { kind: "weight" } },
    { key: "state", title: "State", dataIndex: "state" },
    { key: "district", title: "District", dataIndex: "district" },
    { key: "taluk", title: "Taluk", dataIndex: "taluk" },
    { key: "dealer_tax", title: "Dealer Tax", align: "right", dataIndex: "dealer_tax", excel: { kind: "number" } },
    { key: "smith_tax", title: "Smith Tax", align: "right", dataIndex: "smith_tax", excel: { kind: "number" } },
    { key: "bill_adjust_type", title: "Bill Adjust Type", render: (r) => r.bill_adjust_type?.label ?? "—", exportValue: (r) => r.bill_adjust_type?.label ?? "" },
  ];

  // Totals over every dealer matching the filters (backend aggregate), not only this page.
  const t = data?.totals;

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>
          View Dealer Details
        </Typography.Title>
      </div>

      <DataTable<Dealer>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={list.query}
        onQueryChange={list.setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search name, short code, ID, contact…"
        exportName="dealers"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Dealers",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchDealersPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_DEALER_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="Dealer"><DealerFilterSelect value={draft.dealer_id} onChange={(v) => set("dealer_id", v)} /></FilterField>
              <FilterField label="Short Code"><TextFilter value={draft.short_code} onChange={(v) => set("short_code", v)} /></FilterField>
              <FilterField label="Contact Number"><TypeAheadInput value={draft.contact_number} onChange={(v) => set("contact_number", v)} queryKey={["dealer-contact"]} fetchSuggestions={suggestDealerContacts} /></FilterField>
              <FilterField label="City (District or Taluk)"><TextFilter value={draft.city} onChange={(v) => set("city", v)} /></FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} onChange={(v) => set("status", v)}
                  options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "inactive", label: "Inactive" }]} />
              </FilterField>
              <FilterField label="GST Details">
                <Select style={{ width: "100%" }} value={draft.gst_missing} onChange={(v) => set("gst_missing", v)}
                  options={[{ value: "", label: "All" }, { value: "yes", label: "Missing details" }]} />
              </FilterField>
              <FilterField label="Type">
                <Select allowClear placeholder="All" style={{ width: "100%" }} value={draft.type_id ?? undefined}
                  options={(types ?? []).map((x) => ({ value: x.id, label: x.label }))} onChange={(v) => set("type_id", v ?? null)} />
              </FilterField>
              <FilterField label="Metal Type">
                <Select allowClear placeholder="All" style={{ width: "100%" }} value={draft.metal_type_id ?? undefined}
                  options={(metals ?? []).map((x) => ({ value: x.id, label: x.label }))} onChange={(v) => set("metal_type_id", v ?? null)} />
              </FilterField>
              <FilterField label="Address"><TextFilter value={draft.address} onChange={(v) => set("address", v)} /></FilterField>
              <FilterField label="State">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }} value={draft.state || undefined}
                  options={states} onChange={(v) => set("state", v ?? "")} />
              </FilterField>
              <FilterField label="District"><TextFilter value={draft.district} onChange={(v) => set("district", v)} /></FilterField>
              <FilterField label="Taluk"><TextFilter value={draft.taluk} onChange={(v) => set("taluk", v)} /></FilterField>
              <FilterField label="Enrolled From"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Enrolled To"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              {rangeError && <div style={{ width: "100%", color: "#dc2626", fontSize: 12, padding: "0 6px" }}>{rangeError}</div>}
            </FilterGrid>
          ),
        }}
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
          <Typography.Text strong>Total (all matching dealers):</Typography.Text>
          <span>Count: <b>{t.count}</b></span>
          <span>Current Balance: <b style={{ color: balanceColor(t.balance_value) }}>{balanceText(t.balance_value, "value")}</b></span>
          <span>Current Metal: <b style={{ color: balanceColor(t.balance_metal) }}>{balanceText(t.balance_metal, "metal")}</b></span>
          <span>Opening Value CR / DR: <b>{inr(t.credit_value)}</b> / <b>{inr(t.debit_value)}</b></span>
          <span>Opening Metal CR / DR: <b>{gm(t.credit_metal)} gm</b> / <b>{gm(t.debit_metal)} gm</b></span>
        </div>
      )}
    </div>
  );
}
