/** /schemes (the chits: Customer Savings) and /schemes/enrol (a new enrolment). */
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, Col, DatePicker, Input, Row, Segmented, Select, Space, Tag, Tooltip, Typography } from "antd";
import { DollarOutlined, EyeOutlined, PlusOutlined, PrinterOutlined, SaveOutlined, UserAddOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid } from "@/components/FilterFields";
import { GoldButton } from "@/components/GoldButton";
import { RowActions } from "@/components/RowActions";
import { SummaryStrip } from "@/components/SummaryStrip";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { dateRangeError } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { CustomerPicker, NewCustomerModal, type Party } from "@/features/customers/CustomerPicker";
import { useEmployeeOptions } from "@/features/employees/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { EMPTY_CHIT_FILTERS, fetchChitsPage, useChits, useChitWrite, useSchemeTypes, type ChitFilters, type ChitRow } from "./api";
import { maturityDate } from "./schemeRules";
import { bonusText } from "./SchemeTypesPage";

const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", marginBottom: 4 }}>{children}</div>;
export const COLLECTION_TYPES = ["Direct", "Agent", "Online"];
export const ENROLMENT_TYPES = ["New", "Renewal", "Transfer"];
export const CREDIBILITY = { good: { label: "Good", color: "green" }, neutral: { label: "Neutral", color: "default" }, poor: { label: "Poor", color: "red" } } as const;

export function ChitStatus({ row }: { row: Pick<ChitRow, "status" | "progress" | "dues_overdue"> }) {
  const color = row.status === "cancelled" ? "default" : row.status === "closed" ? "blue"
    : row.progress.startsWith("Matured") ? "gold" : row.dues_overdue || row.progress.startsWith("Maturity") ? "red" : "green";
  return <Tag color={color}>{row.status === "active" ? row.progress : row.status === "closed" ? `Closed · ${row.progress}` : "Cancelled"}</Tag>;
}

function ChitRowActions({ row }: { row: ChitRow }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  return <RowActions items={[
    { key: "view", icon: <EyeOutlined />, label: "View", onClick: () => navigate(`/schemes/${row.id}`) },
    ...(row.status === "active" && can("scheme:collect") ? [{ key: "pay", icon: <DollarOutlined />, label: <b>Add Payment</b>, onClick: () => navigate(`/schemes/${row.id}?pay=1`) }] : []),
    { key: "passbook", icon: <PrinterOutlined />, label: "Print Passbook", onClick: () => window.open(`/schemes/${row.id}/passbook`, "_blank") },
  ]} />;
}

export function ChitsListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message } = App.useApp();
  const types = useSchemeTypes();
  const list = useListState<ChitFilters>("scheme-chits", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: undefined, sortDir: "asc" },
    search: "", filters: { ...EMPTY_CHIT_FILTERS, status: "active" }, hidden: [], filtersOpen: false,
  });
  const { query, setQuery } = list;
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    const progress = params.get("progress"), status = params.get("status");
    if (progress === null && status === null) return;
    list.applyFilters({ ...EMPTY_CHIT_FILTERS, status: status ?? "active", progress: progress ?? "" });
    setParams({}, { replace: true });
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useChits(listQuery);
  const [draft, setDraft] = useState(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof ChitFilters>(k: K, v: ChitFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);

  const columns: DataColumn<ChitRow>[] = [
    { key: "action", title: "Action", alwaysVisible: true, width: 72, render: (r) => <ChitRowActions row={r} /> },
    { key: "chit_no", title: "Chit ID", sorter: true, render: (r) => <Link to={`/schemes/${r.id}`}>{r.chit_no}</Link>, exportValue: (r) => r.chit_no },
    { key: "customer_name", title: "Customer", sorter: true, render: (r) => <div>{r.customer_name}<div style={{ color: "#94a3b8", fontSize: 12 }}>{r.customer_mobile}</div></div>, exportValue: (r) => `${r.customer_name} ${r.customer_mobile}` },
    { key: "scheme_name", title: "Scheme", sorter: true, render: (r) => <div>{r.scheme_name}<div style={{ fontSize: 11, color: "#64748b" }}>{r.kind === "weight" ? "Weight" : "Money"} · {r.adjustment_type}</div></div>, exportValue: (r) => r.scheme_name },
    { key: "enrol_date", title: "Enrolled", sorter: true, render: (r) => fmtDate(r.enrol_date), exportValue: (r) => fmtDate(r.enrol_date), excel: { kind: "date", value: (r) => r.enrol_date } },
    { key: "maturity_date", title: "Matures", sorter: true, render: (r) => fmtDate(r.maturity_date), exportValue: (r) => fmtDate(r.maturity_date), excel: { kind: "date", value: (r) => r.maturity_date } },
    { key: "instalment", title: "Instalment", align: "right", sorter: true, render: (r) => fmtMoney(r.instalment), exportValue: (r) => r.instalment, excel: { kind: "money" } },
    { key: "dues_paid", title: "Dues", align: "right", sorter: true, render: (r) => `${r.dues_paid}/${r.months}`, exportValue: (r) => `${r.dues_paid}/${r.months}` },
    { key: "principal", title: "Paid (₹)", align: "right", sorter: true, render: (r) => fmtMoney(r.principal), exportValue: (r) => r.principal, excel: { kind: "money" } },
    { key: "grams", title: "Grams", align: "right", sorter: true, render: (r) => r.grams ?? "—", exportValue: (r) => r.grams ?? "" },
    { key: "status", title: "Status", sorter: true, render: (r) => <ChitStatus row={r} />, exportValue: (r) => r.progress },
    { key: "credibility", title: "Credibility", sorter: true, render: (r) => <Tag color={CREDIBILITY[r.credibility].color}>{CREDIBILITY[r.credibility].label}</Tag>, exportValue: (r) => r.credibility },
    { key: "disb_no", title: "Dis. ID", render: (r) => r.disb_no || "—", exportValue: (r) => r.disb_no, defaultHidden: true },
    { key: "gift_status", title: "Gift", render: (r) => r.gift_status, exportValue: (r) => r.gift_status },
    { key: "employee_name", title: "Employee", sorter: true, render: (r) => r.employee_name || "—", exportValue: (r) => r.employee_name, defaultHidden: true },
    { key: "source_ref", title: "Old Chit ID", render: (r) => r.source_ref || "—", exportValue: (r) => r.source_ref, defaultHidden: true },
  ];

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Savings Scheme / Customer Savings</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Customer Savings</Typography.Title>
      </div>
      <DataTable<ChitRow>
        rowKey="id" columns={columns} data={data?.items ?? []} loading={isFetching} total={data?.total ?? 0}
        query={query} onQueryChange={setQuery} search={list.search} onSearchChange={list.setSearch}
        searchPlaceholder="Search Chit ID, customer, mobile, scheme…" exportName="scheme-chits" pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden} onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Savings Scheme",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchChitsPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen, onOpenChange: list.setFiltersOpen, activeCount: activeFilterCount(list.filters),
          onSearch: () => (rangeError ? void message.error(rangeError) : list.applyFilters(draft)),
          onReset: () => { setDraft({ ...EMPTY_CHIT_FILTERS, status: "active" }); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="Scheme"><Select allowClear style={{ width: "100%" }} value={draft.scheme_type_id || undefined} onChange={(v) => set("scheme_type_id", v ? String(v) : "")}
                options={(types.data ?? []).map((t) => ({ value: String(t.id), label: `${t.name} (${t.group_code})` }))} /></FilterField>
              <FilterField label="Type"><Select style={{ width: "100%" }} value={draft.kind} onChange={(v) => set("kind", v)}
                options={[{ value: "", label: "Money and Weight" }, { value: "money", label: "Money" }, { value: "weight", label: "Weight" }]} /></FilterField>
              <FilterField label="Progress"><Select style={{ width: "100%" }} value={draft.progress} onChange={(v) => set("progress", v)}
                options={[{ value: "", label: "Any" }, { value: "overdue", label: "Overdue" }, { value: "awaiting", label: "Fully paid – awaiting maturity" }, { value: "matured", label: "Matured – ready to close" }, { value: "maturity_passed", label: "Maturity date reached" }]} /></FilterField>
              <FilterField label="Enrolled from"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Enrolled to"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
            </FilterGrid>
          ),
        }}
        leftToolbar={<Segmented size="small" value={list.filters.status} onChange={(v) => list.applyFilters({ ...list.filters, status: String(v) })}
          options={[{ value: "active", label: "Active" }, { value: "closed", label: "Closed" }, { value: "cancelled", label: "Cancelled" }, { value: "", label: "All" }]} />}
        rightToolbar={can("scheme:enrol") ? <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/schemes/enrol")}>New Enrolment</GoldButton> : undefined}
      />
      {data && <SummaryStrip title="Summary — all matching chits" items={[
        { label: "Chits", value: String(data.summary.count) },
        { label: "Paid in", value: `₹${fmtMoney(data.summary.principal)}`, tone: "gold" },
        { label: "Grams saved (Weight)", value: `${data.summary.grams} g`, tone: "emerald" },
      ]} />}
    </div>
  );
}

export function EnrolPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message } = App.useApp();
  const types = (useSchemeTypes().data ?? []).filter((t) => t.status === "active");
  const employees = useEmployeeOptions();
  const [customer, setCustomer] = useState<Party | null>(null);
  const [newCustomer, setNewCustomer] = useState(false);
  const [typeId, setTypeId] = useState<number | null>(null);
  const [instalment, setInstalment] = useState("");
  const today = dayjs().format("YYYY-MM-DD");
  const [enrolDate, setEnrolDate] = useState(today);
  const [employeeId, setEmployeeId] = useState<number | null>(null);
  const [collection, setCollection] = useState("Direct");
  const [enrolment, setEnrolment] = useState("New");
  const [credibility, setCredibility] = useState<"good" | "neutral" | "poor">("neutral");
  const [sourceRef, setSourceRef] = useState("");
  const [remark, setRemark] = useState("");
  const keyRef = useRef(newIdempotencyKey());
  const write = useChitWrite();
  const t = types.find((x) => x.id === typeId) ?? null;
  const amount = Number(instalment);
  const amountError = t && instalment && (!(amount >= Number(t.min_due)) || amount > Number(t.max_due)) ? `Between ₹${fmtMoney(t.min_due)} and ₹${fmtMoney(t.max_due)}` : "";

  async function save() {
    if (!customer) { message.error("Select the customer."); return; }
    if (!t) { message.error("Choose the scheme."); return; }
    if (!instalment || amountError) { message.error(amountError || "Enter the instalment."); return; }
    try {
      const c = await write.mutateAsync({ path: "/chits", key: keyRef.current, body: {
        scheme_type_id: t.id, customer_id: customer.id, instalment, enrol_date: enrolDate, employee_id: employeeId,
        collection_type: collection, enrolment_type: enrolment, credibility, source_ref: sourceRef, remark } });
      message.success(`Enrolled: Chit ID ${c.chit_no}`);
      navigate(`/schemes/${c.id}`);
    } catch (e) {
      if ((e as { response?: unknown }).response) keyRef.current = newIdempotencyKey();
      message.error(errorMessage(e), 6);
    }
  }

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Savings Scheme / New Enrolment</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>New Enrolment</Typography.Title>
      </div>
      {!types.length && <Alert type="warning" showIcon style={{ marginBottom: 12 }} message="No active scheme type. Create one under Savings Scheme / Scheme Types and set it Active." />}
      <Card size="small">
        <Row gutter={[16, 12]}>
          <Col xs={24} lg={9}><L>Customer *</L>
            <Space.Compact style={{ width: "100%" }}>
              <CustomerPicker value={customer} onChange={setCustomer} />
              {can("customer:create") && <Tooltip title="New Customer"><Button icon={<UserAddOutlined />} aria-label="New Customer" onClick={() => setNewCustomer(true)} /></Tooltip>}
            </Space.Compact></Col>
          <Col xs={24} lg={9}><L>Scheme *</L>
            <Select showSearch optionFilterProp="label" style={{ width: "100%" }} value={typeId ?? undefined} onChange={(v) => { setTypeId(v); }}
              options={types.map((x) => ({ value: x.id, label: `${x.name} (${x.group_code}) · ${x.kind === "weight" ? "Weight" : "Money"} · ${x.months} months`, disabled: x.capacity_left <= 0 }))} /></Col>
          <Col xs={12} lg={6}><L>Instalment (₹) *</L>
            <Input inputMode="decimal" value={instalment} status={amountError ? "error" : undefined} onChange={(e) => setInstalment(e.target.value)} />
            {amountError && <div style={{ fontSize: 11, color: "#dc2626" }}>{amountError}</div>}</Col>
          {t && <Col xs={24}><Alert type="info" showIcon message={<span>
            {t.months} monthly instalments · {t.kind === "weight" ? "each converted to grams at the day's 99.9 rate" : "Money"} · Bonus at maturity: {bonusText(t)} ·
            {" "}{t.late_rule === "flexible" ? "late payments keep the bonus" : `each due within ${t.late_days} days for the bonus`} · Adjustment {t.adjustment_type} ·
            {" "}Matures {fmtDate(maturityDate(enrolDate, t.months))} · Next Chit ID {t.group_code}{String(10000 - t.capacity_left).padStart(4, "0")} ({t.capacity_left.toLocaleString("en-IN")} left)
          </span>} /></Col>}
          <Col xs={12} lg={5}><L>Enrolment date</L>
            <DatePicker style={{ width: "100%" }} format="DD-MM-YYYY" allowClear={false} value={dayjs(enrolDate)} disabled={!can("scheme:import")}
              disabledDate={(d) => d.format("YYYY-MM-DD") > today} onChange={(d) => setEnrolDate(d ? d.format("YYYY-MM-DD") : today)} />
            {enrolDate < today && <div style={{ fontSize: 11, color: "#b45309" }}>An existing chit (earlier date)</div>}</Col>
          <Col xs={12} lg={5}><L>Employee</L>
            <Select showSearch allowClear style={{ width: "100%" }} optionFilterProp="label" value={employeeId ?? undefined} onChange={(v) => setEmployeeId(v ?? null)}
              options={(employees.data ?? []).map((e) => ({ value: e.id, label: e.name }))} /></Col>
          <Col xs={12} lg={4}><L>Collection type</L><Select style={{ width: "100%" }} value={collection} onChange={setCollection} options={COLLECTION_TYPES.map((v) => ({ value: v, label: v }))} /></Col>
          <Col xs={12} lg={4}><L>Enrolment type</L><Select style={{ width: "100%" }} value={enrolment} onChange={setEnrolment} options={ENROLMENT_TYPES.map((v) => ({ value: v, label: v }))} /></Col>
          <Col xs={12} lg={3}><L>Credibility</L><Select style={{ width: "100%" }} value={credibility} onChange={setCredibility}
            options={Object.entries(CREDIBILITY).map(([value, c]) => ({ value, label: c.label }))} /></Col>
          <Col xs={12} lg={3}><L>Old Chit ID</L><Input maxLength={40} value={sourceRef} onChange={(e) => setSourceRef(e.target.value)} placeholder="if any" /></Col>
          <Col xs={24}><L>Remark</L><Input.TextArea rows={2} maxLength={1000} value={remark} onChange={(e) => setRemark(e.target.value)} /></Col>
        </Row>
      </Card>
      <Space style={{ marginTop: 12 }}>
        <Button onClick={() => navigate("/schemes")}>Cancel</Button>
        <GoldButton icon={<SaveOutlined />} loading={write.isPending} onClick={save}>Enrol</GoldButton>
      </Space>
      <NewCustomerModal open={newCustomer} onClose={() => setNewCustomer(false)} onCreated={(c) => { setCustomer(c); setNewCustomer(false); }} />
    </div>
  );
}
