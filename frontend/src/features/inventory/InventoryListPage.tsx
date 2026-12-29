import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { App, Button, Input, Segmented, Select, Space, Switch, Tag, Typography } from "antd";
import { RowActions } from "@/components/RowActions";
import {
  EditOutlined,
  DeleteOutlined,
  EyeOutlined,
  PlusOutlined,
  PrinterOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { useSeveralBranches } from "@/components/BranchSelect";
import { DataTable, type DataColumn } from "@/components/DataTable";
import { FilterField, FilterGrid, TextFilter } from "@/components/FilterFields";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { SummaryStrip } from "@/components/SummaryStrip";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { trimFilters } from "@/core/listFilters";
import { activeFilterCount, DEFAULT_PAGE_SIZE, PAGE_SIZES, useListState } from "@/core/listState";
import { useCategoryOptions, useProductTypeOptions, useSections, useSubcategoryOptions } from "@/features/products/api";
import {
  EMPTY_INVENTORY_FILTERS, fetchInventoryPage, suggestTagNumbers, useInventory, useDeleteProduct,
  type InventoryFilters, type Product,
} from "./api";
import { HIDDEN, dealerLabel, purchaseRateDisplay, purchaseRateText } from "./assetDisplay";
import { saleMcText } from "./tagRows";
import { canEditAsset } from "./assetEdit";
import { openTagPrintPreview } from "@/features/tagPrint/openPreview";
import { purchaseValueText, salePriceText } from "./purchaseValue";
import { OtherBranchesStock } from "./OtherBranchesStock";
import { DealerFilterSelect } from "@/components/EntityFilterSelect";

/** A Non-Tag entry's Purchase Rate, formatted as this list always has. */
const plainRate = (v: string) => Number(v).toFixed(2);

// null: a cost hidden without sale:view_cost (a Piece item's price; owner 2026-12-24).
const inr = (v: string | null) => (v === null ? HIDDEN : `₹${Number(v).toLocaleString("en-IN")}`);
const wt = (v: string) => Number(v).toFixed(3);
// Piece assets have no weight: show "—" instead of a gram figure (export keeps the raw value).
const pwt = (r: Product, v: string) => (r.transaction_type === "piece" ? "—" : wt(v));
const txn = (r: Product) => (r.transaction_type === "piece" ? <Tag color="blue">Piece</Tag> : r.transaction_type === "gm" ? "gm" : "—");
const d = (v: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");

const STOCK_STATUS: Record<string, string> = { in_stock: "In Stock", sold: "Sold", gifted: "Gifted", reversed: "Reversed", returned: "Returned", voided: "Voided", in_transit: "On the way", lost: "Lost" };
const STATUS_OPTS = [
  { value: "in_stock", label: "In Stock" },
  { value: "sold", label: "Sold" },
  { value: "gifted", label: "Given as a gift" },
  { value: "reversed", label: "Reversed (purchase cancelled)" },
  { value: "returned", label: "Returned to dealer" },
  { value: "voided", label: "Voided" },
  { value: "in_transit", label: "On the way to another branch" },
  { value: "lost", label: "Lost on the way" },
  { value: "all", label: "All" },
];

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
  // Tag printing (P5): the shared Tag Print Preview opens in a new tab, so this list keeps its
  // filters, page and selection. The server classifies print vs reprint and checks every tag.
  const canTagPrint = can("tag_print:print", "tag_print:reprint");
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  // Filters, search, sort, page, page size and hidden columns survive opening an asset
  // and coming back (ERP-DEV-012/013).
  const list = useListState<InventoryFilters>("inventory", {
    query: { page: 1, pageSize: DEFAULT_PAGE_SIZE, sortBy: "inward_date", sortDir: "desc" },
    search: "",
    filters: EMPTY_INVENTORY_FILTERS,
    hidden: ["stock_status"],
    filtersOpen: false,
  });
  const { query, setQuery } = list;
  const listQuery = { ...query, search: list.search, filters: list.filters };
  const [summaryOn, setSummaryOn] = useState(false);
  const [others, setOthers] = useState(false);
  const asks = useSeveralBranches() && can("stock:other_branches");
  const [draft, setDraft] = useState<InventoryFilters>(list.filters);
  useEffect(() => { setDraft(list.filters); }, [list.filters]);
  const set = <K extends keyof InventoryFilters>(k: K, v: InventoryFilters[K]) => setDraft((f) => ({ ...f, [k]: v }));
  const categories = useCategoryOptions();
  const subcategories = useSubcategoryOptions();
  const sections = useSections();
  const productTypes = useProductTypeOptions();

  const { data, isFetching } = useInventory(listQuery);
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

  const columns: DataColumn<Product>[] = [
    { key: "sno", title: "S.No", alwaysVisible: true, width: 60, render: (_r, i) => i + 1, excel: { kind: "int" } },
    {
      key: "action", title: "Action", alwaysVisible: true, width: 72,
      render: (row) => {
        const items = [
          { key: "view", icon: <EyeOutlined />, label: "View Asset", onClick: () => navigate(`/products/products/inventory/${row.id}/view`) },
          ...(canTagPrint && row.status === "in_stock" ? [{ key: "print_tag", icon: <PrinterOutlined />, label: "Print / Reprint Tag", onClick: () => openTagPrintPreview([row.id], "/products/products/inventory") }] : []),
          ...(can("inventory:update") && canEditAsset(row) ? [{ key: "edit", icon: <EditOutlined />, label: "Edit", onClick: () => navigate(`/products/products/inventory/${row.id}/edit`) }] : []),
          ...(can("inventory:delete") ? [{ type: "divider" as const }, { key: "del", icon: <DeleteOutlined />, label: "Void Tag", danger: true, onClick: () => confirmDelete(row) }] : []),
        ];
        return <RowActions items={items} />;
      },
    },
    { key: "inward_date", title: "Inward Date", sorter: true, render: (r) => d(r.inward_date), exportValue: (r) => d(r.inward_date), excel: { kind: "date", value: (r) => r.inward_date } },
    {
      key: "tag_number", title: "Tag Number", sorter: true, exportValue: (r) => r.tag_number,
      render: (r) => (
        <Space size={4}>
          <Link to={`/products/products/inventory/${r.id}/view`}>{r.tag_number}</Link>
          {r.status !== "in_stock" && <Tag color={r.status === "voided" ? "red" : r.status === "sold" ? "blue" : "orange"}>{STOCK_STATUS[r.status] ?? r.status}</Tag>}
        </Space>
      ),
    },
    { key: "stock_status", title: "Stock Status", defaultHidden: true, render: (r) => STOCK_STATUS[r.status] ?? r.status, exportValue: (r) => STOCK_STATUS[r.status] ?? r.status },
    { key: "receipt_number", title: "Purchase ID", render: (r) => (r.source_order && can("order:read") ? <Link to={`/products/orders/${r.source_order.id}`}>{r.receipt_number}</Link> : r.receipt_number || "—"), exportValue: (r) => r.receipt_number },
    {
      key: "linked_order", title: "Order", exportValue: (r) => r.linked_order?.order_no ?? "",
      render: (r) => (r.linked_order ? <Space size={4}>{can("order:read") ? <Link to={`/products/orders/${r.linked_order.id}`}>{r.linked_order.order_no}</Link> : r.linked_order.order_no}{r.linked_order.reserved && <Tag color="gold">Reserved</Tag>}</Space> : "—"),
    },
    { key: "transaction_type", title: "Txn Type", render: (r) => txn(r), exportValue: (r) => r.transaction_type ?? "" },
    { key: "age_days", title: "Age(D)", dataIndex: "age_days", width: 70, excel: { kind: "int" } },
    { key: "name", title: "Product Name", sorter: true, dataIndex: "name", width: 180 },
    { key: "pcs", title: "Pcs", dataIndex: "pcs", align: "right", excel: { kind: "int" } },
    { key: "pcs_rate", title: "Pcs Rate", align: "right", render: (r) => (r.pcs_rate === null ? HIDDEN : Number(r.pcs_rate).toLocaleString("en-IN")), exportValue: (r) => r.pcs_rate ?? "", excel: { kind: "money" } },
    // Sales Stage 2: Sale Rate (weight piece; 0 = priced at sale) / Sale Piece Price (Piece line).
    { key: "sale_price", title: "Sale Value / Price", align: "right", render: (r) => (r.sale_price == null ? salePriceText(null) : inr(r.sale_price)),
      exportValue: (r) => r.sale_price ?? salePriceText(null), excel: { kind: "money" } },
    // Internal cost: only for sale:view_cost (the server sends null to everyone else).
    ...(can("sale:view_cost") ? [{ key: "purchase_value", title: "Purchase Value", align: "right" as const,
      render: (r: Product) => (r.purchase_value == null ? purchaseValueText(null) : inr(r.purchase_value)),
      exportValue: (r: Product) => r.purchase_value ?? purchaseValueText(null), excel: { kind: "money" as const } },
    { key: "gst_cost", title: "GST in cost", align: "right" as const, defaultHidden: true, render: (r: Product) => inr(r.gst_cost ?? "0"),
      exportValue: (r: Product) => r.gst_cost ?? "", excel: { kind: "money" as const } }] : []),
    { key: "dealer", title: "Dealer", render: (r) => dealerLabel(r) || "—", exportValue: (r) => dealerLabel(r) },
    {
      // INV-015: Piece "₹X / piece"; gm and legacy "₹X / g (pure)" (the line's Rate/Grm);
      // a Non-Tag entry keeps its plain Purchase Rate. Same text as Asset Details.
      key: "purchase_rate", title: "Purchase Rate", align: "right",
      render: (r) => purchaseRateText(r, plainRate),
      // Exports keep the plain amount (a number in spreadsheets), as before.
      exportValue: (r) => purchaseRateDisplay(r).amount ?? "",
      excel: { kind: "money", value: (r) => purchaseRateDisplay(r).amount ?? "" },
    },
    { key: "gross_wt", title: "G.Wt", align: "right", render: (r) => pwt(r, r.gross_wt), exportValue: (r) => r.gross_wt, excel: { kind: "weight" } },
    { key: "less_wt", title: "L.Wt", align: "right", render: (r) => pwt(r, r.less_wt), exportValue: (r) => r.less_wt, excel: { kind: "weight" } },
    { key: "net_wt", title: "N.Wt", align: "right", sorter: true, render: (r) => pwt(r, r.net_wt), exportValue: (r) => r.net_wt, excel: { kind: "weight" } },
    { key: "pure_wt", title: "Pure.Wt", align: "right", render: (r) => pwt(r, r.pure_wt), exportValue: (r) => r.pure_wt, excel: { kind: "weight" } },
    { key: "avail_wt", title: "Avail.Wt", align: "right", render: (r) => pwt(r, r.avail_wt), exportValue: (r) => r.avail_wt, excel: { kind: "weight" } },
    { key: "product_type", title: "Type", render: (r) => r.product_type?.label ?? "—", exportValue: (r) => r.product_type?.label ?? "" },
    { key: "category", title: "Category", render: (r) => r.category?.name ?? "—", exportValue: (r) => r.category?.name ?? "" },
    { key: "subcategory", title: "Subcategory", render: (r) => r.subcategory?.name ?? "—", exportValue: (r) => r.subcategory?.name ?? "" },
    { key: "purity", title: "Purity", render: (r) => (r.purity ? <Tag color="green">{r.purity.label}</Tag> : "—"), exportValue: (r) => r.purity?.label ?? "" },
    { key: "net_mc", title: "Total P.MC", align: "right", render: (r) => Number(r.net_mc).toFixed(2), exportValue: (r) => r.net_mc, excel: { kind: "money" } },
    { key: "mc", title: "P.MC / Type", render: (r) => `${Number(r.mc).toFixed(2)} ${r.mc_type}`, exportValue: (r) => `${r.mc} ${r.mc_type}` },
    { key: "sale_mc", title: "Sale MC / Type", render: (r) => saleMcText(r.sale_mc, r.sale_mc_type ?? r.mc_type), exportValue: (r) => saleMcText(r.sale_mc, r.sale_mc_type ?? r.mc_type) },
    { key: "wastage", title: "P.Wst", render: (r) => `${Number(r.wastage).toFixed(3)} ${r.wastage_type}`, exportValue: (r) => `${r.wastage} ${r.wastage_type}` },
    { key: "sale_wastage", title: "Sale Wst", render: (r) => `${Number(r.sale_wastage ?? 0).toFixed(3)} ${r.sale_wastage_type ?? "%"}`, exportValue: (r) => `${r.sale_wastage ?? 0} ${r.sale_wastage_type ?? "%"}` },
    { key: "total_amount", title: "Total Amount", align: "right", sorter: true, render: (r) => inr(r.total_amount), exportValue: (r) => r.total_amount ?? "", excel: { kind: "money" } },
    { key: "inward_type", title: "Inward Type", render: (r) => r.inward_type?.label ?? "—", exportValue: (r) => r.inward_type?.label ?? "" },
    { key: "section", title: "Section", render: (r) => r.section?.label ?? "—", exportValue: (r) => r.section?.label ?? "" },
    { key: "weight_range", title: "Weight Range", render: (r) => r.weight_range?.label ?? "—", exportValue: (r) => r.weight_range?.label ?? "" },
    { key: "tray_no", title: "Tray No", sorter: true, render: (r) => r.tray_no || "—", exportValue: (r) => r.tray_no ?? "" },
    { key: "rfid_tag_number", title: "RFID Tag", dataIndex: "rfid_tag_number" },
    { key: "huid", title: "HUID", dataIndex: "huid" },
    { key: "added_by_name", title: "Added By", dataIndex: "added_by_name" },
    { key: "purchase_order_number", title: "PO Number", dataIndex: "purchase_order_number" },
    { key: "order_type", title: "Order Type", render: (r) => r.order_type?.label ?? "—", exportValue: (r) => r.order_type?.label ?? "" },
    { key: "likes", title: "Likes", dataIndex: "likes", align: "right", excel: { kind: "int" } },
    { key: "wish", title: "Wish", dataIndex: "wish", align: "right", excel: { kind: "int" } },
    { key: "brand", title: "Brand", dataIndex: "brand" },
    { key: "description", title: "Description", dataIndex: "description", width: 180 },
    { key: "placeholder1", title: "Placeholder 1", dataIndex: "placeholder1" },
    { key: "placeholder2", title: "Placeholder 2", dataIndex: "placeholder2" },
    { key: "product_video", title: "Product Video", dataIndex: "product_video" },
  ];

  const s = data?.summary;

  const heading = (
    <div style={{ marginBottom: 16 }}>
      <Typography.Title level={3} style={{ marginBottom: 0 }}>Inventory List</Typography.Title>
      {asks && <Segmented style={{ marginTop: 8 }} value={others ? "others" : "own"} onChange={(v) => setOthers(v === "others")}
        options={[{ value: "own", label: "This branch" }, { value: "others", label: "Other branches" }]} />}
    </div>
  );
  if (asks && others) return <div>{heading}<OtherBranchesStock /></div>;

  return (
    <div>
      {heading}

      <DataTable<Product>
        rowKey="id"
        columns={columns}
        data={data?.items ?? []}
        loading={isFetching}
        total={data?.total ?? 0}
        query={query}
        onQueryChange={setQuery}
        search={list.search}
        onSearchChange={list.setSearch}
        searchPlaceholder="Search tag, Purchase ID, name, HUID…"
        exportName="inventory"
        pageSizes={PAGE_SIZES}
        hiddenColumns={list.hidden}
        onHiddenColumnsChange={list.setHidden}
        excel={{
          module: "Inventory",
          fetchAll: async (onProgress) => {
            const { fetchAllRows } = await import("@/core/listExport");
            return fetchAllRows((page, pageSize) => fetchInventoryPage({ ...listQuery, page, pageSize }), (r) => r.id, { onProgress });
          },
        }}
        filterPanel={{
          open: list.filtersOpen,
          onOpenChange: list.setFiltersOpen,
          // In Stock is the normal view, so it is not counted as a filter.
          activeCount: activeFilterCount({ ...list.filters, status: list.filters.status === "in_stock" ? "" : list.filters.status }),
          onSearch: () => list.applyFilters(trimFilters(draft)),
          onReset: () => { setDraft(EMPTY_INVENTORY_FILTERS); list.resetFilters(); },
          content: (
            <FilterGrid>
              <FilterField label="Tag No"><TypeAheadInput value={draft.tag_number} onChange={(v) => set("tag_number", v)} queryKey={["tag-number", draft.status]} fetchSuggestions={(q, signal) => suggestTagNumbers(q, draft.status, signal)} /></FilterField>
              <FilterField label="Purchase ID"><TextFilter value={draft.receipt_no} onChange={(v) => set("receipt_no", v)} placeholder="Current or earlier number" /></FilterField>
              <FilterField label="Tray No"><TextFilter value={draft.tray_no} onChange={(v) => set("tray_no", v)} placeholder="e.g. T01" /></FilterField>
              <FilterField label="Dealer"><DealerFilterSelect value={draft.dealer_id} onChange={(v) => set("dealer_id", v)} /></FilterField>
              <FilterField label="Category">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.category_id ?? undefined} loading={categories.isLoading}
                  options={(categories.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(v) => setDraft((f) => ({ ...f, category_id: v ?? null, subcategory_id: null }))} />
              </FilterField>
              <FilterField label="Subcategory">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.subcategory_id ?? undefined} loading={subcategories.isLoading}
                  options={(subcategories.data ?? [])
                    .filter((c) => !draft.category_id || c.category?.id === draft.category_id)
                    .map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(v) => set("subcategory_id", v ?? null)} />
              </FilterField>
              <FilterField label="Section">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.section_id ?? undefined} loading={sections.isLoading}
                  options={(sections.data ?? []).map((c) => ({ value: c.id, label: c.name }))}
                  onChange={(v) => set("section_id", v ?? null)} />
              </FilterField>
              <FilterField label="Product Type">
                <Select allowClear showSearch optionFilterProp="label" placeholder="All" style={{ width: "100%" }}
                  value={draft.product_type_id ?? undefined} loading={productTypes.isLoading}
                  options={(productTypes.data ?? []).map((t) => ({ value: t.id, label: t.label }))}
                  onChange={(v) => set("product_type_id", v ?? null)} />
              </FilterField>
              <FilterField label="Status">
                <Select style={{ width: "100%" }} value={draft.status} options={STATUS_OPTS} onChange={(v) => set("status", v)} />
              </FilterField>
            </FilterGrid>
          ),
        }}
        leftToolbar={
          <Space wrap>
            <span style={{ color: "#64748b" }}>Sorting:</span>
            <Select
              size="small" style={{ width: 150 }}
              value={query.sortBy}
              options={SORT_OPTS}
              onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortBy: v }))}
            />
            <Segmented
              size="small"
              value={query.sortDir === "asc" ? "Asc" : "Desc"}
              options={["Desc", "Asc"]}
              onChange={(v) => setQuery((q) => ({ ...q, page: 1, sortDir: v === "Asc" ? "asc" : "desc" }))}
            />
            <span style={{ color: "#64748b", marginLeft: 8 }}>Summary</span>
            <Switch size="small" checked={summaryOn} onChange={setSummaryOn} />
          </Space>
        }
        rowSelection={canTagPrint ? {
          selectedRowKeys: selectedIds,
          preserveSelectedRowKeys: true,
          onChange: (keys) => setSelectedIds(keys.map(Number)),
          getCheckboxProps: (r: Product) => ({ disabled: r.status !== "in_stock", name: r.tag_number ?? undefined }),
        } : undefined}
        rightToolbar={
          <Space>
            {canTagPrint && selectedIds.length > 0 && (
              <Button icon={<PrinterOutlined />} onClick={() => openTagPrintPreview(selectedIds, "/products/products/inventory")}>
                Print Tags ({selectedIds.length})
              </Button>
            )}
            {canTagPrint && selectedIds.length > 0 && <Button type="link" onClick={() => setSelectedIds([])}>Clear selection</Button>}
            {can("inventory:create") && (
              <GoldButton icon={<PlusOutlined />} onClick={() => navigate("/products/products/inventory/add")}>
                Add Product
              </GoldButton>
            )}
          </Space>
        }
      />

      {summaryOn && s && (
        <SummaryStrip
          title="Summary — all matching records"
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
