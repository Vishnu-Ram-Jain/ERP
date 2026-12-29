import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Input, Segmented, Select, Space, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import { CloseCircleOutlined, EditOutlined, EyeOutlined, PlusOutlined, PrinterOutlined, RollbackOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { dateRangeError, trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { suggestDealerContacts } from "@/features/dealers/api";
import {
  EMPTY_TXN_FILTERS, fetchDealerTxnsPage, useCancelDealerTxn, useDealerTxns, type DealerTxn, type DealerTxnFilters,
} from "./api";
import { DealerFilterSelect } from "@/components/EntityFilterSelect";

const wt = (v: string) => Number(v).toFixed(3);
const money = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
export const DIRECTION_LABEL: Record<string, string> = { pay: "Pay (to dealer)", receive: "Receive (from dealer)", adjust: "Adjust (set-off)" };
/** What its print is called. */
export const PRINT_LABEL: Record<string, string> = { pay: "Payment Voucher", receive: "Receipt", adjust: "Set-off Note" };

/** Open a Dealer Transaction's Payment Voucher / Receipt (A4; printing saves nothing). */
export function printDealerTxn(t: { id: number } | number) {
  window.open(`/dealers-transaction/${typeof t === "number" ? t : t.id}/print`, "_blank");
}

const SORT_OPTS = [
  { value: "txn_date", label: "Txn Date" },
  { value: "txn_no", label: "Transaction ID" },
  { value: "dealer", label: "Dealer" },
];

/** Confirm + reason dialog: a cancellation reverses the transaction's ledger entries. Final. */
export function confirmCancelTxn(
  app: ReturnType<typeof App.useApp>, cancel: ReturnType<typeof useCancelDealerTxn>,
  t: { id: number; txn_no: string; version: number }, onDone?: () => void,
) {
  let reason = "";
  app.modal.confirm({
    title: `Cancel dealer transaction ${t.txn_no}?`,
    width: 480,
    content: (
      <div>
        <p style={{ marginBottom: 6 }}>
          Its settlements are reversed in the dealer ledger, so the balances it settled become outstanding again.
          The transaction is kept, with its Transaction ID, for history. This cannot be undone.
        </p>
        <Input.TextArea rows={2} placeholder="Reason (required)" onChange={(e) => { reason = e.target.value; }} />
      </div>
    ),
    okText: "Cancel Transaction", okButtonProps: { danger: true }, cancelText: "Keep",
    onOk: async () => {
      if (reason.trim().length < 5) {
        app.message.error("Enter a reason (min 5 characters).");
        throw new Error("reason required");
      }
      try {
        const r = await cancel.mutateAsync({ id: t.id, version: t.version, reason: reason.trim() });
        app.message.success(`Dealer transaction ${r.txn_no} cancelled`);
        onDone?.();
      } catch (e) { app.message.error(errorMessage(e)); }
    },
  });
}

export function DealerTransactionListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const app = App.useApp();
  const list = useListState<DealerTxnFilters>("dealer-transactions", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "txn_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_TXN_FILTERS,
    hidden: [],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const { data, isFetching } = useDealerTxns(listQuery);
  const cancel = useCancelDealerTxn();
  const [draft, setDraft] = useState<DealerTxnFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof DealerTxnFilters>(k: K, v: DealerTxnFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const rangeError = dateRangeError(draft.date_from, draft.date_to);

  function applyDraft() {
    if (rangeError) { app.message.error(rangeError); return; }
    list.applyFilters(trimFilters(draft));
  }

  const columns: DataColumn<DealerTxn>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const active = row.status === "active" && !row.owner_purchase_id;   // silver of a purchase: changed only there
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View", onClick: () => navigate(`/dealers-transaction/${row.id}`) },
          { key: "print", icon: <PrinterOutlined />, label: `Print ${PRINT_LABEL[row.direction]}`, onClick: () => printDealerTxn(row.id) },
          ...(active && can("dealer_transaction:update")
            ? [{ key: "edit", icon: <EditOutlined />, label: "Edit", onClick: () => navigate(`/dealers-transaction/${row.id}/edit`) }] : []),
          ...(active && can("dealer_transaction:cancel")
            ? [{ type: "divider" as const }, { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Transaction", danger: true, onClick: () => confirmCancelTxn(app, cancel, row) }] : []),
        ];
        return <RowActions items={items} />;
      },
    },
    {
      key: "status", title: "Status", width: 100,
      render: (r) => (r.status === "active" ? <Tag color="green">Active</Tag> : <Tag color="red">Cancelled</Tag>),
      exportValue: (r) => (r.status === "active" ? "Active" : "Cancelled"),
    },
    { key: "txn_date", title: "Txn Date", sorter: true, render: (r) => d(r.txn_date), exportValue: (r) => d(r.txn_date), excel: { kind: "date", value: (r) => r.txn_date } },
    { key: "txn_no", title: "Transaction ID", sorter: true, render: (r) => <Link to={`/dealers-transaction/${r.id}`}>{r.txn_no}</Link>, exportValue: (r) => r.txn_no },
    { key: "dealer", title: "Dealer / S.Code", width: 160, sorter: true, render: (r) => <div><div>{r.dealer_name}</div><div style={{ color: "#94a3b8", fontSize: 12 }}>{r.short_code}</div></div>, exportValue: (r) => `${r.dealer_name} ${r.short_code}` },
    { key: "direction", title: "Type", render: (r) => DIRECTION_LABEL[r.direction] ?? r.direction, exportValue: (r) => DIRECTION_LABEL[r.direction] ?? r.direction },
    { key: "value_settled", title: "Value Settled", align: "right", render: (r) => money(r.value_settled), exportValue: (r) => r.value_settled, excel: { kind: "money" } },
    { key: "metal_settled", title: "Metal Settled (g)", align: "right", render: (r) => wt(r.metal_settled), exportValue: (r) => r.metal_settled, excel: { kind: "weight" } },
    { key: "money_total", title: "Money", align: "right", render: (r) => money(r.money_total), exportValue: (r) => r.money_total, excel: { kind: "money" } },
    { key: "metal_total", title: "Metal (pure g)", align: "right", render: (r) => wt(r.metal_total), exportValue: (r) => r.metal_total, excel: { kind: "weight" } },
    { key: "conversion_rate", title: "Conv. Rate", align: "right", render: (r) => (r.conversion_rate ? money(r.conversion_rate) : "—"), exportValue: (r) => r.conversion_rate ?? "", excel: { kind: "money", value: (r) => r.conversion_rate } },
    { key: "version", title: "Version", align: "right", width: 80, render: (r) => r.version, exportValue: (r) => String(r.version), excel: { kind: "int" } },
    { key: "remark", title: "Remark", render: (r) => r.remark || "—", exportValue: (r) => r.remark },
    { key: "created_by_name", title: "Entered By", render: (r) => r.created_by_name || "—", exportValue: (r) => r.created_by_name },
  ];

  const s = data?.summary;
  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Dealer / Dealer Transaction</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Dealer Transactions</Typography.Title>
      </div>
      <DataTable<DealerTxn>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search Transaction ID, dealer, contact…"
        exportName="dealer-transactions"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Dealer Transactions",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchDealerTxnsPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          activeCount: activeFilterCount(list.filters),
          onSearch: applyDraft,
          onReset: () => { setDraft(EMPTY_TXN_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="From Date"><DateFilter value={draft.date_from} onChange={(v) => set("date_from", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="To Date"><DateFilter value={draft.date_to} onChange={(v) => set("date_to", v)} status={rangeError ? "error" : undefined} /></FilterField>
              <FilterField label="Transaction ID"><TextFilter value={draft.txn_no} onChange={(v) => set("txn_no", v)} /></FilterField>
              <FilterField label="Dealer"><DealerFilterSelect value={draft.dealer_id} onChange={(v) => set("dealer_id", v)} /></FilterField>
              <FilterField label="Contact Number"><TypeAheadInput value={draft.contact_number} onChange={(v) => set("contact_number", v)} queryKey={["dealer-contact"]} fetchSuggestions={suggestDealerContacts} /></FilterField>
              <FilterField label="Type">
                <Select style={{ width: "100%" }} value={draft.direction} onChange={(v) => set("direction", v)}
                  options={[{ value: "", label: "All" }, { value: "pay", label: "Pay" }, { value: "receive", label: "Receive" }, { value: "adjust", label: "Adjust" }]} />
              </FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} onChange={(v) => set("status", v)}
                  options={[{ value: "", label: "All" }, { value: "active", label: "Active" }, { value: "cancelled", label: "Cancelled" }]} />
              </FilterField>
              {rangeError && <div style={{ width: "100%", color: "#dc2626", fontSize: 12, padding: "0 6px" }}>{rangeError}</div>}
            </FilterGrid>
          ),
        }}
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select size="small" style={{ width: 150 }} value={query.sortBy} options={SORT_OPTS} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortBy: v }))} />
            <Segmented size="small" value={query.sortDir === "asc" ? "Asc" : "Desc"} options={["Desc", "Asc"]} onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortDir: v === "Asc" ? "asc" : "desc" }))} />
          </Space>
        }
        rightToolbar={
          <Space>
            {(can("purchase_return:read") || can("purchase_return:create")) && (
              <Button icon={<RollbackOutlined />} onClick={() => navigate("/purchase-returns")}>Purchase Return</Button>
            )}
            {can("dealer_transaction:create") && (
              <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/dealers-transaction/add")}>Add Transaction</GoldButton>
            )}
          </Space>
        }
      />
      {s && (
        <SummaryStrip
          title="Summary — all matching transactions (cancelled excluded)"
          items={[
            { label: "Transactions", value: String(s.count) },
            { label: "Value Settled", value: `₹${money(s.value_settled)}`, tone: "gold" },
            { label: "Metal Settled", value: `${wt(s.metal_settled)} g`, tone: "emerald" },
            { label: "Money", value: `₹${money(s.money_total)}` },
            { label: "Metal (pure)", value: `${wt(s.metal_total)} g` },
          ]}
        />
      )}
    </div>
  );
}
