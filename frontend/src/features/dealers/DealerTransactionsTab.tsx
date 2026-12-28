/**
 * Dealer Details -> Transactions: the dealer's ledger history (read-only). Every movement of the
 * balance (purchases, Dealer Transactions, dealer sale bills, Purchase Returns), reversals and
 * amendments included, in posting order. Running balances come from the complete ledger, so a
 * type filter, a search or a page never changes them. Purchases that never posted to the ledger
 * (Cash and Carry, historical, and such purchases cancelled) are listed as information rows with no
 * balance effect (owner 2026-12-17). The parent remounts this tab per dealer (key), so the list
 * state never carries over from another dealer.
 */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Alert, App, Select, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { DateFilter, FilterField, FilterGrid } from "@/components/FilterFields";
import { SummaryStrip } from "@/components/SummaryStrip";
import { useAuth } from "@/core/auth";
import { dateRangeError } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { fetchLedgerHistory, useLedgerHistory, type LedgerHistoryFilters, type LedgerHistoryRow } from "./api";
import { balanceColor, balanceText } from "./balance";
import { differentTransactionDate, documentLink, drCr, isInfoRow, isReversal, LEDGER_SOURCE_OPTIONS, revisionText } from "./ledgerHistory";

const EMPTY: LedgerHistoryFilters = { date_from: "", date_to: "", source_type: null };
const money = (v: string | null | undefined) => Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

function Balance({ value, metal }: { value: string; metal: string }) {
  return (
    <span>
      <b style={{ color: balanceColor(value) }}>{balanceText(value, "value")}</b>
      {" · "}
      <b style={{ color: balanceColor(metal) }}>{balanceText(metal, "metal")}</b>
    </span>
  );
}

export function DealerTransactionsTab({ dealerId, shortCode }: { dealerId: number; shortCode: string }) {
  const { can } = useAuth();
  const app = App.useApp();
  const list = useListState<LedgerHistoryFilters>(`dealer-ledger-${dealerId}`, {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE },
    search: "",
    filters: EMPTY,
    hidden: ["transaction_date"],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const q = { page: query.page, pageSize: query.pageSize, search: list.search, filters: list.filters,
              sortBy: query.sortBy, sortDir: query.sortDir };
  const { data, isFetching } = useLedgerHistory(dealerId, q);
  const [draft, setDraft] = useState<LedgerHistoryFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const rangeError = dateRangeError(draft.date_from, draft.date_to);
  const periodShown = Boolean(list.filters.date_from || list.filters.date_to);

  const columns: DataColumn<LedgerHistoryRow>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => (query.page - 1) * query.pageSize + i + 1, excel: { kind: "int" } },
    {
      key: "posting_date", title: "Posting Date", width: 130,
      render: (r) => {
        const txn = differentTransactionDate(r.posting_date, r.transaction_date);
        return <div>{d(r.posting_date)}{txn && <div style={{ color: "#94a3b8", fontSize: 12 }}>Txn date {d(txn)}</div>}</div>;
      },
      exportValue: (r) => d(r.posting_date), excel: { kind: "date", value: (r) => r.posting_date },
    },
    { key: "transaction_date", title: "Transaction Date", defaultHidden: true, render: (r) => d(r.transaction_date), exportValue: (r) => d(r.transaction_date), excel: { kind: "date", value: (r) => r.transaction_date } },
    { key: "type", title: "Document Type", width: 150, render: (r) => r.source_label, exportValue: (r) => r.source_label },
    {
      key: "doc", title: "Document No", width: 150,
      render: (r) => {
        const to = r.can_open && documentLink(r.source_type, r.source_id, (p) => can(p));
        return to ? <Link to={to}>{r.source_ref || `#${r.source_id}`}</Link> : (r.source_ref || `#${r.source_id}`);
      },
      exportValue: (r) => r.source_ref,
    },
    ...(data?.items.some((r) => r.branch_name)
      ? [{ key: "branch", title: "Branch", sorter: false, render: (r: LedgerHistoryRow) => r.branch_name, exportValue: (r: LedgerHistoryRow) => r.branch_name }] : []),
    {
      key: "entry", title: "Entry", width: 230,
      render: (r) => (
        <div style={isReversal(r) ? { color: "#64748b" } : undefined}>
          {r.operation_label}
          {isReversal(r) && <Tag style={{ marginLeft: 6 }}>Reversal</Tag>}
          {isInfoRow(r) && <Tag color="blue" style={{ marginLeft: 6 }}>No balance effect</Tag>}
          {isInfoRow(r) && <div style={{ fontSize: 12, color: "#94a3b8" }}>Net Payable ₹{money(r.info_amount)} · Paid at purchase ₹{money(r.info_paid)}</div>}
          {revisionText(r.source_type, r.amendment_no) && <div style={{ fontSize: 12, color: "#94a3b8" }}>{revisionText(r.source_type, r.amendment_no)}</div>}
        </div>
      ),
      exportValue: (r) => r.operation_label + (isReversal(r) ? " (reversal)" : "")
        + (isInfoRow(r) ? ` (no balance effect; Net Payable ${money(r.info_amount)}, paid ${money(r.info_paid)})` : ""),
    },
    { key: "dr_value", title: "Dr (₹)", align: "right", render: (r) => drCr(r.value, 2).dr, exportValue: (r) => drCr(r.value, 2).dr, excel: { kind: "money", value: (r) => (Number(r.value) < 0 ? -Number(r.value) : null) } },
    { key: "cr_value", title: "Cr (₹)", align: "right", render: (r) => drCr(r.value, 2).cr, exportValue: (r) => drCr(r.value, 2).cr, excel: { kind: "money", value: (r) => (Number(r.value) > 0 ? Number(r.value) : null) } },
    { key: "dr_metal", title: "Dr (g)", align: "right", render: (r) => drCr(r.metal, 3).dr, exportValue: (r) => drCr(r.metal, 3).dr, excel: { kind: "weight", value: (r) => (Number(r.metal) < 0 ? -Number(r.metal) : null) } },
    { key: "cr_metal", title: "Cr (g)", align: "right", render: (r) => drCr(r.metal, 3).cr, exportValue: (r) => drCr(r.metal, 3).cr, excel: { kind: "weight", value: (r) => (Number(r.metal) > 0 ? Number(r.metal) : null) } },
    { key: "running_value", title: "Balance (₹)", align: "right", width: 150, render: (r) => <span style={{ color: balanceColor(r.running_value) }}>{balanceText(r.running_value, "value")}</span>, exportValue: (r) => balanceText(r.running_value, "value") },
    { key: "running_metal", title: "Balance (g)", align: "right", width: 140, render: (r) => <span style={{ color: balanceColor(r.running_metal) }}>{balanceText(r.running_metal, "metal")}</span>, exportValue: (r) => balanceText(r.running_metal, "metal") },
    { key: "narration", title: "Narration", width: 260, render: (r) => r.narration || "—", exportValue: (r) => r.narration },
    { key: "actor_name", title: "User", render: (r) => r.actor_name || "—", exportValue: (r) => r.actor_name },
  ];

  // Header-click sorting (owner 2026-12-20) is done by the server after the running balances are worked
  // out in posting order: each entry keeps its own balance whatever the order shown.
  return (
    <div>
      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message="Every movement of this dealer's balance, in the order it was posted. Balances always include every entry, whatever the filters or page."
        description="Opening balance = the Dealer Master Credit / Debit. Cash and Carry purchases (paid at purchase) and purchases entered before ledger tracking started never post to the ledger: they are listed for information with no balance effect." />
      <SummaryStrip title="Balances" items={[
        { label: "Opening (Dealer Master)", value: data ? <Balance value={data.opening_value} metal={data.opening_metal} /> : "—" },
        ...(periodShown ? [{ label: "Brought forward", value: data ? <Balance value={data.brought_forward_value} metal={data.brought_forward_metal} /> : "—" }] : []),
        { label: "Debits shown", value: data ? `₹${drCr(-Number(data.debit_value), 2).dr || "0.00"} · ${drCr(-Number(data.debit_metal), 3).dr || "0.000"} g` : "—" },
        { label: "Credits shown", value: data ? `₹${drCr(data.credit_value, 2).cr || "0.00"} · ${drCr(data.credit_metal, 3).cr || "0.000"} g` : "—" },
        ...(periodShown ? [{ label: "Period closing", value: data ? <Balance value={data.closing_value} metal={data.closing_metal} /> : "—" }] : []),
        { label: "Current Balance", tone: "gold" as const, value: data ? <Balance value={data.current_value} metal={data.current_metal} /> : "—" },
      ]} />
      <div style={{ marginTop: 12 }}>
        <DataTable<LedgerHistoryRow>
          rowKey="key"
          columns={columns}
          data={data?.items ?? []}
          loading={isFetching}
          total={data?.total ?? 0}
          query={query}
          onQueryChange={setQuery}
          search={list.search}
          onSearchChange={list.setSearch}
          searchPlaceholder="Search document no or narration…"
          exportName={`dealer-transactions-${shortCode}`}
          pageSizes={PAGE_SIZES}
          hiddenColumns={list.hidden}
          onHiddenColumnsChange={list.setHidden}
          emptyText={<Typography.Text type="secondary">No entries{activeFilterCount(list.filters) || list.search ? " match the filters" : " yet"}.</Typography.Text>}
          excel={{
            module: `Dealer Transactions ${shortCode}`,
            fetchAll: async (onProgress) => {
              const { fetchAllRows } = await import("@/core/listExport");
              return fetchAllRows((page, pageSize) => fetchLedgerHistory(dealerId, { ...q, page, pageSize }), (r) => r.key, { onProgress });
            },
          }}
          filterPanel={{
            open: list.filtersOpen,
            onOpenChange: list.setFiltersOpen,
            activeCount: activeFilterCount(list.filters),
            onSearch: () => {
              if (rangeError) { app.message.error(rangeError); return; }
              list.applyFilters(draft);
            },
            onReset: () => { setDraft(EMPTY); list.resetFilters(); },
            content: (
              <FilterGrid>
                <FilterField label="Posting Date From"><DateFilter value={draft.date_from} onChange={(v) => setDraft((f) => ({ ...f, date_from: v }))} status={rangeError ? "error" : undefined} /></FilterField>
                <FilterField label="Posting Date To"><DateFilter value={draft.date_to} onChange={(v) => setDraft((f) => ({ ...f, date_to: v }))} status={rangeError ? "error" : undefined} /></FilterField>
                <FilterField label="Document Type">
                  <Select allowClear placeholder="All" style={{ width: "100%" }} value={draft.source_type ?? undefined}
                    options={LEDGER_SOURCE_OPTIONS} onChange={(v) => setDraft((f) => ({ ...f, source_type: v ?? null }))} />
                </FilterField>
              </FilterGrid>
            ),
          }}
        />
      </div>
    </div>
  );
}
