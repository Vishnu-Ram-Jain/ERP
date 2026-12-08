import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Dropdown, Segmented, Select, Space, Tag, Typography } from "antd";
import {
  CloseCircleOutlined, DeleteOutlined, EditOutlined, EyeOutlined, HistoryOutlined, LockOutlined,
  MoreOutlined, PlusOutlined, SendOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn, type QueryState } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { useCancelPurchase, useDeletePurchase, usePostPurchase, usePurchases, type Purchase } from "./api";
import { confirmCancelPurchase } from "./cancelPurchase";
import { PurchaseHistoryDrawer } from "./PurchaseHistoryDrawer";

const wt = (v: string) => Number(v).toFixed(3);
const money = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const dt = (v: string) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");
// A purchase recorded before the settlement rules keeps its original calculation.
const legacy = (r: Purchase) => r.calc_version == null;
const NA = <Typography.Text type="secondary">—</Typography.Text>;

const SORT_OPTS = [
  { value: "transaction_date", label: "Txn Date" },
  { value: "receipt_no", label: "Receipt No" },
  { value: "invoice_no", label: "Invoice No" },
];

export function PurchaseListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const [query, setQuery] = useState<QueryState>({ page: 1, pageSize: 50, sortBy: "transaction_date", sortDir: "desc" });
  const [search, setSearch] = useState("");
  const { data, isLoading } = usePurchases({ ...query, search });
  const del = useDeletePurchase();
  const post = usePostPurchase();
  const cancel = useCancelPurchase();
  const [history, setHistory] = useState<Purchase | null>(null);
  const label = (r: Purchase) => r.receipt_no ?? `Draft #${r.id}`;

  // Only drafts are deleted; a posted purchase is cancelled (see confirmCancelPurchase).
  function confirmDelete(row: Purchase) {
    modal.confirm({
      title: `Delete draft ${label(row)}?`,
      content: "This draft has not been posted and will be removed.",
      okText: "Delete", okButtonProps: { danger: true },
      onOk: async () => {
        try { await del.mutateAsync(row.id); message.success("Draft deleted"); }
        catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  function confirmPost(row: Purchase) {
    modal.confirm({
      title: "Post this purchase?",
      content: "A Receipt No will be issued and the purchase will be locked. After posting only an authorised user can amend it.",
      okText: "Post", icon: <SendOutlined />,
      onOk: async () => {
        try { const p = await post.mutateAsync(row.id); message.success(`Posted — Receipt No ${p.receipt_no}`); }
        catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  const two = (a: string, b: string) => (
    <div><div>{a || "—"}</div>{b && <div style={{ color: "#94a3b8", fontSize: 12 }}>{b}</div>}</div>
  );

  const columns: DataColumn<Purchase>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1 },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const open = () => navigate(`/dealers-purchase/${row.id}/edit`);
        const posted = row.status === "posted";
        const draft = row.status === "draft";
        const items = [
          ...(draft && can("purchase:update") ? [{ key: "edit", icon: <EditOutlined />, label: "Edit Draft", onClick: open }] : []),
          ...(draft && can("purchase:post") ? [{ key: "post", icon: <SendOutlined />, label: "Post", onClick: () => confirmPost(row) }] : []),
          ...(posted && can("purchase:amend") ? [{ key: "amend", icon: <EditOutlined />, label: "Amend (authorised)", onClick: open }] : []),
          { key: "view", icon: <EyeOutlined />, label: "View", onClick: open },
          ...(!draft ? [{ key: "hist", icon: <HistoryOutlined />, label: "Change History", onClick: () => setHistory(row) }] : []),
          ...(posted && can("purchase:cancel") ? [{ type: "divider" as const }, { key: "cancel", icon: <CloseCircleOutlined />, label: "Cancel Purchase", danger: true, onClick: () => confirmCancelPurchase({ modal, message }, cancel, row) }] : []),
          ...(draft && can("purchase:delete") ? [{ type: "divider" as const }, { key: "del", icon: <DeleteOutlined />, label: "Delete Draft", danger: true, onClick: () => confirmDelete(row) }] : []),
        ];
        return <Dropdown menu={{ items }} trigger={["click"]}><Button size="small" type="primary" ghost icon={<MoreOutlined />} /></Dropdown>;
      },
    },
    {
      key: "status", title: "Status", width: 100,
      render: (r) => (r.status === "posted"
        ? <Tag color="green" icon={<LockOutlined />}>Posted</Tag>
        : r.status === "cancelled"
          ? <Tag color="red" icon={<CloseCircleOutlined />}>Cancelled</Tag>
          : <Tag color="gold">Draft</Tag>),
      exportValue: (r) => r.status,
    },
    { key: "transaction_date", title: "Transaction Date", sorter: true, render: (r) => d(r.transaction_date), exportValue: (r) => d(r.transaction_date) },
    { key: "invoice_no", title: "Invoice No", sorter: true, render: (r) => <Link to={`/dealers-purchase/${r.id}/edit`}>{r.invoice_no || label(r)}</Link>, exportValue: (r) => r.invoice_no },
    { key: "dealer", title: "Dealer / S.Code", width: 160, render: (r) => two(r.dealer?.name ?? "—", r.dealer?.short_code ?? ""), exportValue: (r) => `${r.dealer?.name ?? ""} ${r.dealer?.short_code ?? ""}` },
    { key: "contact", title: "Contact", render: (r) => r.dealer?.contact_number ?? "—", exportValue: (r) => r.dealer?.contact_number ?? "" },
    { key: "receipt_no", title: "Receipt No", render: (r) => r.receipt_no ?? <Typography.Text type="secondary">— on posting</Typography.Text>, exportValue: (r) => r.receipt_no ?? "" },
    { key: "product_type", title: "Product Type", render: (r) => r.product_type?.label ?? "—", exportValue: (r) => r.product_type?.label ?? "" },
    { key: "cat_sub", title: "Category / Sub Category", width: 200, render: (r) => two(r.category_display, r.subcategory_display), exportValue: (r) => `${r.category_display} / ${r.subcategory_display}` },
    { key: "floor_sec", title: "Floor / Section", width: 180, render: (r) => two(r.floor_display, r.section_display), exportValue: (r) => `${r.floor_display} / ${r.section_display}` },
    { key: "received_type", title: "Received Type", dataIndex: "received_type" },
    { key: "gross_wt", title: "Gross Wt", align: "right", render: (r) => wt(r.gross_wt), exportValue: (r) => r.gross_wt },
    { key: "net_wt", title: "Net Wt", align: "right", render: (r) => wt(r.net_wt), exportValue: (r) => r.net_wt },
    { key: "tot_piece_rate", title: "Tot Piece Rate", align: "right", render: (r) => money(r.tot_piece_rate), exportValue: (r) => r.tot_piece_rate },
    { key: "pure_wt", title: "Pure Wt", align: "right", render: (r) => wt(r.pure_wt), exportValue: (r) => r.pure_wt },
    // Bill Value and Metal Rate belong to the historical calculation only (calc_version null).
    { key: "bill_value", title: "Bill Value", align: "right", render: (r) => (legacy(r) ? money(r.bill_value) : NA), exportValue: (r) => (legacy(r) ? r.bill_value : "") },
    { key: "settle_pure_wt", title: "Settlement Pure Wt", align: "right", render: (r) => (legacy(r) ? NA : wt(r.settle_pure_wt)), exportValue: (r) => (legacy(r) ? "" : r.settle_pure_wt) },
    { key: "total_cost_value", title: "Total Cost (Value)", align: "right", render: (r) => (legacy(r) ? NA : money(r.total_cost_value)), exportValue: (r) => (legacy(r) ? "" : r.total_cost_value) },
    { key: "tax_amount", title: "Tax", align: "right", render: (r) => money(r.tax_amount), exportValue: (r) => r.tax_amount },
    { key: "total_with_tax", title: "Total With Tax", align: "right", render: (r) => money(r.total_with_tax), exportValue: (r) => r.total_with_tax },
    { key: "pay_amount", title: "Net Payable", align: "right", render: (r) => money(r.pay_amount), exportValue: (r) => r.pay_amount },
    // Credit: the chosen mode; Cash and Carry: its one payment mode, or "Split" for several.
    { key: "payment_mode", title: "Payment Mode", render: (r) => r.payment_mode || "—", exportValue: (r) => r.payment_mode },
    { key: "current_rate", title: "Metal Rate", align: "right", render: (r) => (legacy(r) ? money(r.current_rate) : NA), exportValue: (r) => (legacy(r) ? r.current_rate : "") },
    { key: "updated_at", title: "Updated At", render: (r) => dt(r.updated_at), exportValue: (r) => dt(r.updated_at) },
  ];

  const s = data?.summary;

  return (
    <div>
      <div style={{ marginBottom: 12 }}>
        <Typography.Text type="secondary">Dealer / Purchase</Typography.Text>
        <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Purchase List</Typography.Title>
      </div>

      <DataTable<Purchase>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isLoading}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={search}
        onSearchChange={(v) => { setSearch(v); setQuery((q) => ({ ...q, page: 1 })); }}
        searchPlaceholder="Search Receipt No, Invoice No…"
        exportName="purchase-list"
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select size="small" style={{ width: 140 }} value={query.sortBy} options={SORT_OPTS} onChange={(v) => setQuery((q) => ({ ...q, sortBy: v }))} />
            <Segmented size="small" value={query.sortDir === "asc" ? "Asc" : "Desc"} options={["Desc", "Asc"]} onChange={(v) => setQuery((q) => ({ ...q, sortDir: v === "Asc" ? "asc" : "desc" }))} />
          </Space>
        }
        rightToolbar={
          can("purchase:create") && (
            <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/dealers-purchase/add")}>
              Add Purchase
            </GoldButton>
          )
        }
      />

      {s && (
        <SummaryStrip
          title="Purchase Summary — Page Total"
          items={[
            { label: "G.Wt", value: wt(s.gross_wt) },
            { label: "N.Wt", value: wt(s.net_wt) },
            { label: "Pure.Wt", value: wt(s.pure_wt), tone: "emerald" },
            { label: "Bill Value (historical)", value: `₹${money(s.bill_value)}` },
            { label: "Total Cost (Value)", value: `₹${money(s.total_cost_value)}` },
            { label: "Total With Tax", value: `₹${money(s.total_with_tax)}`, tone: "gold" },
          ]}
        />
      )}

      <PurchaseHistoryDrawer purchaseId={history?.id} receiptNo={history?.receipt_no} open={Boolean(history)} onClose={() => setHistory(null)} />
    </div>
  );
}
