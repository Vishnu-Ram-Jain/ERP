import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Dropdown, Input, Segmented, Select, Space, Switch, Tag, Typography } from "antd";
import {
  CloudDownloadOutlined,
  DeleteOutlined,
  EyeOutlined,
  MoreOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { DataTable, type DataColumn, type QueryState } from "@/components/DataTable";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { useInventory, useDeleteProduct, type Product } from "./api";
import { purchaseRateDisplay, purchaseRateText } from "./assetDisplay";

/** A Non-Tag entry's Purchase Rate, formatted as this list always has. */
const plainRate = (v: string) => Number(v).toFixed(2);

const inr = (v: string) => `₹${Number(v).toLocaleString("en-IN")}`;
const wt = (v: string) => Number(v).toFixed(3);
// Piece assets have no weight: show "—" instead of a gram figure (export keeps the raw value).
const pwt = (r: Product, v: string) => (r.transaction_type === "piece" ? "—" : wt(v));
const txn = (r: Product) => (r.transaction_type === "piece" ? <Tag color="blue">Piece</Tag> : r.transaction_type === "gm" ? "gm" : "—");
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

const SORT_OPTS = [
  { value: "inward_date", label: "Inward Date" },
  { value: "tag_number", label: "Tag Number" },
  { value: "name", label: "Product Name" },
  { value: "net_wt", label: "Net Weight" },
  { value: "total_amount", label: "Total Amount" },
];

export function InventoryListPage() {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const [query, setQuery] = useState<QueryState>({
    page: 1, pageSize: 50, sortBy: "inward_date", sortDir: "desc",
  });
  const [search, setSearch] = useState("");
  const [summaryOn, setSummaryOn] = useState(false);

  const { data, isLoading } = useInventory({ ...query, search });
  const del = useDeleteProduct();

  function confirmDelete(row: Product) {
    let reason = "";
    modal.confirm({
      title: `Void tag ${row.tag_number}?`,
      content: (
        <div>
          <p style={{ marginBottom: 6 }}>
            The piece leaves stock and its Tag Number is retired (never reused). If it was tagged
            from a receipt, that line's Pending Qty goes back up so it can be tagged again.
          </p>
          <Input.TextArea rows={2} placeholder="Reason (required)" onChange={(e) => { reason = e.target.value; }} />
        </div>
      ),
      okText: "Void Tag", okButtonProps: { danger: true },
      onOk: async () => {
        if (reason.trim().length < 5) {
          message.error("Enter a reason (min 5 characters).");
          throw new Error("reason required"); // keeps the dialog open
        }
        try { await del.mutateAsync({ id: row.id, reason: reason.trim() }); message.success(`Tag ${row.tag_number} voided`); }
        catch (e) { message.error(errorMessage(e)); }
      },
    });
  }

  function exportLiveStock() {
    const rows = data?.items ?? [];
    const cols = ["tag_number", "name", "product_type", "purity", "gross_wt", "net_wt", "pure_wt", "avail_wt", "total_amount", "dealer"];
    const header = cols.join(",");
    const lines = rows.map((r) =>
      [r.tag_number, r.name, r.product_type?.label ?? "", r.purity?.label ?? "",
       r.gross_wt, r.net_wt, r.pure_wt, r.avail_wt, r.total_amount, r.dealer?.name ?? ""]
        .map((v) => `"${String(v).replace(/"/g, '""')}"`).join(","),
    );
    const blob = new Blob([[header, ...lines].join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = "live-inventory-stock.csv"; a.click();
    URL.revokeObjectURL(url);
  }

  const columns: DataColumn<Product>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1 },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Asset", onClick: () => navigate(`/products/products/inventory/${row.id}/view`) },
          ...(can("inventory:delete") ? [{ type: "divider" as const }, { key: "del", icon: <DeleteOutlined />, label: "Void Tag", danger: true, onClick: () => confirmDelete(row) }] : []),
        ];
        return <Dropdown menu={{ items }} trigger={["click"]}><Button size="small" type="primary" ghost icon={<MoreOutlined />} /></Dropdown>;
      },
    },
    { key: "inward_date", title: "Inward Date", sorter: true, render: (r) => d(r.inward_date), exportValue: (r) => d(r.inward_date) },
    { key: "tag_number", title: "Tag Number", sorter: true, render: (r) => <Link to={`/products/products/inventory/${r.id}/view`}>{r.tag_number}</Link>, exportValue: (r) => r.tag_number },
    { key: "receipt_number", title: "Receipt No", render: (r) => r.receipt_number || "—", exportValue: (r) => r.receipt_number },
    { key: "transaction_type", title: "Txn Type", render: (r) => txn(r), exportValue: (r) => r.transaction_type ?? "" },
    { key: "age_days", title: "Age(D)", dataIndex: "age_days", width: 70 },
    { key: "name", title: "Product Name", sorter: true, dataIndex: "name", width: 180 },
    { key: "pcs", title: "Pcs", dataIndex: "pcs", align: "right" },
    { key: "pcs_rate", title: "Pcs Rate", align: "right", render: (r) => Number(r.pcs_rate).toLocaleString("en-IN"), exportValue: (r) => r.pcs_rate },
    { key: "dealer", title: "Dealer", render: (r) => r.dealer?.name ?? "—", exportValue: (r) => r.dealer?.name ?? "" },
    {
      // INV-015: Piece "₹X / piece"; gm and legacy "₹X / g (pure)" (the line's Rate/Grm);
      // a Non-Tag entry keeps its plain Purchase Rate. Same text as Asset Details.
      key: "purchase_rate", title: "Purchase Rate", align: "right",
      render: (r) => purchaseRateText(r, plainRate),
      // Exports keep the plain amount (a number in spreadsheets), as before.
      exportValue: (r) => purchaseRateDisplay(r).amount,
    },
    { key: "gross_wt", title: "G.Wt", align: "right", render: (r) => pwt(r, r.gross_wt), exportValue: (r) => r.gross_wt },
    { key: "less_wt", title: "L.Wt", align: "right", render: (r) => pwt(r, r.less_wt), exportValue: (r) => r.less_wt },
    { key: "net_wt", title: "N.Wt", align: "right", sorter: true, render: (r) => pwt(r, r.net_wt), exportValue: (r) => r.net_wt },
    { key: "pure_wt", title: "Pure.Wt", align: "right", render: (r) => pwt(r, r.pure_wt), exportValue: (r) => r.pure_wt },
    { key: "avail_wt", title: "Avail.Wt", align: "right", render: (r) => pwt(r, r.avail_wt), exportValue: (r) => r.avail_wt },
    { key: "product_type", title: "Type", render: (r) => r.product_type?.label ?? "—", exportValue: (r) => r.product_type?.label ?? "" },
    { key: "category", title: "Category", render: (r) => r.category?.name ?? "—", exportValue: (r) => r.category?.name ?? "" },
    { key: "subcategory", title: "Subcategory", render: (r) => r.subcategory?.name ?? "—", exportValue: (r) => r.subcategory?.name ?? "" },
    { key: "purity", title: "Purity", render: (r) => (r.purity ? <Tag color="green">{r.purity.label}</Tag> : "—"), exportValue: (r) => r.purity?.label ?? "" },
    { key: "net_mc", title: "Net M.C", align: "right", render: (r) => Number(r.net_mc).toFixed(2), exportValue: (r) => r.net_mc },
    { key: "mc", title: "MC / Type", render: (r) => `${Number(r.mc).toFixed(2)} ${r.mc_type}`, exportValue: (r) => `${r.mc} ${r.mc_type}` },
    { key: "wastage", title: "Wst", render: (r) => `${Number(r.wastage).toFixed(3)} ${r.wastage_type}`, exportValue: (r) => `${r.wastage} ${r.wastage_type}` },
    { key: "hm_with_tax", title: "HM With Tax", align: "right", render: (r) => Number(r.hm_with_tax).toFixed(2), exportValue: (r) => r.hm_with_tax },
    { key: "total_amount", title: "Total Amount", align: "right", sorter: true, render: (r) => inr(r.total_amount), exportValue: (r) => r.total_amount },
    { key: "inward_type", title: "Inward Type", render: (r) => r.inward_type?.label ?? "—", exportValue: (r) => r.inward_type?.label ?? "" },
    { key: "floor", title: "Floor", render: (r) => r.floor?.label ?? "—", exportValue: (r) => r.floor?.label ?? "" },
    { key: "section", title: "Section", render: (r) => r.section?.label ?? "—", exportValue: (r) => r.section?.label ?? "" },
    { key: "weight_range", title: "Weight Range", render: (r) => r.weight_range?.label ?? "—", exportValue: (r) => r.weight_range?.label ?? "" },
    { key: "rfid_tag_number", title: "RFID Tag", dataIndex: "rfid_tag_number" },
    { key: "huid", title: "HUID", dataIndex: "huid" },
    { key: "added_by_name", title: "Added By", dataIndex: "added_by_name" },
    { key: "purchase_order_number", title: "PO Number", dataIndex: "purchase_order_number" },
    { key: "order_type", title: "Order Type", render: (r) => r.order_type?.label ?? "—", exportValue: (r) => r.order_type?.label ?? "" },
    { key: "likes", title: "Likes", dataIndex: "likes", align: "right" },
    { key: "wish", title: "Wish", dataIndex: "wish", align: "right" },
    { key: "brand", title: "Brand", dataIndex: "brand" },
    { key: "description", title: "Description", dataIndex: "description", width: 180 },
    { key: "placeholder1", title: "Placeholder 1", dataIndex: "placeholder1" },
    { key: "placeholder2", title: "Placeholder 2", dataIndex: "placeholder2" },
    { key: "product_video", title: "Product Video", dataIndex: "product_video" },
  ];

  const s = data?.summary;

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Typography.Title level={3} style={{ marginBottom: 0 }}>Inventory List</Typography.Title>
      </div>

      <DataTable<Product>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isLoading}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={search}
        onSearchChange={(v) => { setSearch(v); setQuery((q) => ({ ...q, page: 1 })); }}
        searchPlaceholder="Search tag, receipt no, name, HUID…"
        exportName="inventory"
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select
              size="small" style={{ width: 150 }}
              value={query.sortBy}
              options={SORT_OPTS}
              onChange={(v) => setQuery((q) => ({ ...q, sortBy: v }))}
            />
            <Segmented
              size="small"
              value={query.sortDir === "asc" ? "Asc" : "Desc"}
              options={["Desc", "Asc"]}
              onChange={(v) => setQuery((q) => ({ ...q, sortDir: v === "Asc" ? "asc" : "desc" }))}
            />
            <Button size="small" icon={<CloudDownloadOutlined />} onClick={exportLiveStock}>
              Live Stock
            </Button>
            <span style={{ color: "#64748b", marginLeft: 8 }}>Summary</span>
            <Switch size="small" checked={summaryOn} onChange={setSummaryOn} />
          </Space>
        }
        rightToolbar={
          can("inventory:create") && (
            <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/products/products/inventory/add")}>
              Add Product
            </GoldButton>
          )
        }
      />

      {summaryOn && s && (
        <SummaryStrip
          title="Summary"
          items={[
            { label: "Count", value: s.count },
            { label: "Pcs", value: s.total_pcs },
            { label: "G.Wt", value: wt(s.total_gross_wt) },
            { label: "N.Wt", value: wt(s.total_net_wt) },
            { label: "Pure.Wt", value: wt(s.total_pure_wt), tone: "emerald" },
            { label: "Total", value: inr(s.total_amount), tone: "gold" },
          ]}
        />
      )}
    </div>
  );
}
