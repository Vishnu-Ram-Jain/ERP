import type { ReactNode } from "react";
import { Card, Descriptions, Empty, Table, Tag, Typography } from "antd";
import dayjs from "dayjs";
import { BRAND } from "@/theme";
import { escapeHtml } from "@/core/html";
import type { Product } from "./api";
import { purchaseRateDisplay, purchaseRateText } from "./assetDisplay";
import { saleMcText } from "./tagRows";

const wt = (v?: string) => Number(v ?? 0).toFixed(3);
const money = (v?: string) => Number(v ?? 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const d = (v?: string | null) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const dtm = (v?: string | null) => (v ? dayjs(v).format("DD-MM-YYYY HH:mm") : "—");
const txt = (v?: string | null) => (v && String(v).trim() ? v : "—");
const uploadsUrl = (p?: string) => (p ? (p.startsWith("http") ? p : `/${p.replace(/^\/+/, "")}`) : "");

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Card size="small" title={title} style={{ marginBottom: 14, borderLeft: `3px solid ${BRAND.primary}` }}>
      {children}
    </Card>
  );
}

const item = (label: string, value: ReactNode) => ({ key: label, label, children: value });

const STATUS_LABELS: Record<string, string> = {
  in_stock: "In Stock",
  reversed: "Reversed (purchase cancelled)",
  voided: "VOIDED",
};
const statusLabel = (s?: string) => (s ? STATUS_LABELS[s] ?? s : "—");

/** Transaction Type label of an asset (inherited from its purchase line). */
export const txnLabel = (t?: string | null) => (t === "piece" ? "Piece" : t === "gm" ? "gm" : "—");
// A Piece asset has no weight or purity: show "—", never a gram figure of 0.
const pieceWt = (p: Product, v?: string) => (p.transaction_type === "piece" ? "—" : wt(v));

/** Read-only asset / tag details. Never editable. */
export function AssetDetails({ p }: { p: Product }) {
  const byPiece = p.transaction_type === "piece";
  const desc = (items: { key: string; label: string; children: ReactNode }[]) => (
    <div style={{ overflowX: "auto" }}>
      <Descriptions
        bordered
        size="small"
        column={{ xs: 1, sm: 2, md: 2, lg: 3, xl: 3 }}
        items={items}
        labelStyle={{ width: 128, color: "#5B6B63", whiteSpace: "nowrap" }}
        contentStyle={{ whiteSpace: "nowrap", minWidth: 120 }}
      />
    </div>
  );

  return (
    <div>
      {/* Header banner */}
      <div style={{ background: BRAND.sidebarBg, color: "#fff", borderRadius: 10, padding: "14px 18px", marginBottom: 14, display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <div style={{ fontSize: 18, fontWeight: 700, letterSpacing: 0.3 }}>
            {txt(p.name)} <span style={{ color: BRAND.gold }}>· {p.tag_number}</span>
          </div>
          <div style={{ opacity: 0.85, fontSize: 13 }}>
            Inward {d(p.inward_date)}{p.added_by_name ? ` · by ${p.added_by_name}` : ""}
          </div>
        </div>
        <div>
          <Tag color={p.status === "in_stock" ? "green" : "red"} style={{ marginRight: 0 }}>
            {statusLabel(p.status)}
          </Tag>
        </div>
      </div>

      {p.status === "voided" && (
        <Card size="small" title="Void Information" style={{ marginBottom: 14, borderLeft: "3px solid #cf1322" }}>
          <Typography.Paragraph type="danger" style={{ marginBottom: 10 }}>
            This tag was voided. It is not stock and its Tag Number is never reused.
          </Typography.Paragraph>
          {desc([
            item("Status", <Tag color="red">VOIDED</Tag>),
            item("Voided By", txt(p.voided_by_name)),
            item("Voided On", dtm(p.voided_at)),
            item("Reason", <span style={{ whiteSpace: "normal" }}>{txt(p.void_reason)}</span>),
          ])}
        </Card>
      )}

      <Group title="Identification">
        {desc([
          item("Tag Number", <b>{p.tag_number}</b>),
          item("Purchase ID", txt(p.receipt_number)),
          item("Inventory ID", p.id),
          item("Inward Date", d(p.inward_date)),
          item("Created By", txt(p.added_by_name)),
          item("Updated", `${dtm(p.updated_at)}${p.updated_by_name ? ` · ${p.updated_by_name}` : ""}`),
        ])}
      </Group>

      <Group title="Purchase Information">
        {desc([
          item("Dealer", txt(p.dealer?.name)),
          item("Purchase / Order No", txt(p.purchase_order_number)),
          item("Purchase Date", d(p.purchase_date)),
          item("Purchase Line", p.purchase_line_no ? `Line ${p.purchase_line_no}` : "—"),
          item("Product Type", txt(p.product_type?.label)),
          item("Category", txt(p.category?.name)),
          item("Subcategory", txt(p.subcategory?.name)),
        ])}
      </Group>

      <Group title="Location">
        {desc([
          item("Floor", txt(p.floor?.label)),
          item("Section", txt(p.section?.label)),
          item("Order Type", txt(p.order_type?.label)),
        ])}
      </Group>

      <Group title="Product / Quality">
        {desc([
          item("Transaction Type", byPiece ? <Tag color="blue">Piece</Tag> : txnLabel(p.transaction_type)),
          item("Purity", p.purity ? <Tag color="green">{p.purity.label}</Tag> : byPiece ? "Not applicable (priced per piece)" : "—"),
          item("HUID", txt(p.huid)),
          item("RFID Tag", txt(p.rfid_tag_number)),
          item("Inward Type", txt(p.inward_type?.label)),
          item("Weight Range", txt(p.weight_range?.label)),
          item("Product Label", txt(p.product_label?.name)),
        ])}
      </Group>

      <Group title="Weight & Pricing">
        {desc([
          item("Pieces", p.pcs),
          item("Gross Wt", pieceWt(p, p.gross_wt)),
          item("Less Wt", pieceWt(p, p.less_wt)),
          item("Net Wt", <b>{pieceWt(p, p.net_wt)}</b>),
          item("Pure Wt", <b>{pieceWt(p, p.pure_wt)}</b>),
          item("Available Wt", pieceWt(p, p.avail_wt)),
          item("Piece Rate", money(p.pcs_rate)),
          // A Piece asset's purchase cost IS its Piece Rate (shared rule, see assetDisplay);
          // gm and legacy / Non-Tag assets keep showing their purchase rate.
          // INV-015: same text as the Inventory List; the note says where the rate comes from.
          item("Purchase Rate", (() => {
            const unit = purchaseRateDisplay(p).unit;
            const note = unit === "piece" ? "purchase Piece Rate"
              : unit === "g_pure" ? "purchase Rate/Grm, per gram of pure weight" : null;
            return <span>{purchaseRateText(p, money)}{note && <Typography.Text type="secondary"> ({note})</Typography.Text>}</span>;
          })()),
          item("Wastage", `${Number(p.wastage)} ${p.wastage_type}`),
          item("Purchase MC", `${money(p.mc)} ${p.mc_type}`),
          item("Net MC", money(p.net_mc)),
          item("Sale MC", saleMcText(p.sale_mc, p.mc_type)),
          item("H/M Charge", money(p.hm_charge)),
          item("H/M Tax %", `${Number(p.hm_tax_pct ?? 0)} %`),
          item("H/M With Tax", money(p.hm_with_tax)),
          item("Total Amount", <b style={{ color: "#A9822F" }}>₹{money(p.total_amount)}</b>),
        ])}
      </Group>

      <Group title="Stone & Additional Charges">
        {desc([
          item("Is Stone Product", p.is_stone_product ? "Yes" : "No"),
          item("Stone Pcs", p.stone_pcs ?? 0),
          item("Stone Wt", wt(p.stone_wt)),
          item("Stone Cost", money(p.stone_cost)),
        ])}
        {p.additional_charges?.length > 0 && (
          <Table
            style={{ marginTop: 10 }}
            rowKey={(_r, i) => String(i)}
            size="small"
            pagination={false}
            dataSource={p.additional_charges}
            columns={[
              { title: "Charge Type", dataIndex: "charge_type" },
              { title: "Units", dataIndex: "units" },
              { title: "Pieces", dataIndex: "pieces", align: "right" },
              { title: "Value", dataIndex: "value", align: "right", render: (v) => money(String(v)) },
            ]}
          />
        )}
      </Group>

      <Group title="Specifications">
        {p.specifications?.length > 0 ? (
          <Table
            rowKey={(_r, i) => String(i)}
            size="small"
            pagination={false}
            dataSource={p.specifications}
            columns={[
              { title: "Specification", dataIndex: "name" },
              { title: "Value", dataIndex: "value" },
            ]}
          />
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No specifications" />
        )}
      </Group>

      <Group title="Media">
        <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "flex-start" }}>
          <div>
            <Typography.Text type="secondary">Portrait Image</Typography.Text><br />
            {p.portrait_image_path ? <img src={uploadsUrl(p.portrait_image_path)} alt="portrait" style={{ maxWidth: 180, borderRadius: 8, marginTop: 6 }} /> : <div style={{ color: "#94a3b8" }}>—</div>}
          </div>
          <div>
            <Typography.Text type="secondary">Landscape Image</Typography.Text><br />
            {p.landscape_image_path ? <img src={uploadsUrl(p.landscape_image_path)} alt="landscape" style={{ maxWidth: 240, borderRadius: 8, marginTop: 6 }} /> : <div style={{ color: "#94a3b8" }}>—</div>}
          </div>
          <div>
            <Typography.Text type="secondary">Product Video</Typography.Text><br />
            <div style={{ marginTop: 6 }}>{txt(p.product_video)}</div>
          </div>
        </div>
      </Group>
    </div>
  );
}

/* -------- Export the asset as a printable PDF (via the browser print dialog) -------- */
const esc = escapeHtml;

export function printAsset(p: Product) {
  // Every value is user-entered data written into a same-origin window: escape it.
  const row = (k: string, v: string | number) =>
    `<tr><td class="k">${esc(k)}</td><td>${esc(v ?? "—")}</td></tr>`;
  const section = (title: string, rows: string) =>
    `<h3>${title}</h3><table>${rows}</table>`;
  const html = `<!doctype html><html><head><title>${esc(p.tag_number)}</title><style>
    body{font-family:Arial,Helvetica,sans-serif;color:#243330;margin:24px}
    h1{color:#0A3B2C;font-size:20px;margin:0 0 2px} .sub{color:#5B6B63;margin-bottom:16px}
    h3{color:#0E7A56;border-bottom:2px solid #C6A15B;padding-bottom:4px;margin:18px 0 8px;font-size:14px}
    table{border-collapse:collapse;width:100%;margin-bottom:6px}
    td{border:1px solid #E7EBE8;padding:5px 8px;font-size:12px} td.k{color:#5B6B63;width:180px;background:#FBFAF6}
  </style></head><body>
    <h1>${esc(p.name || "Item")} · ${esc(p.tag_number)}</h1>
    <div class="sub">Purchase ID ${esc(p.receipt_number || "—")} · Inward ${d(p.inward_date)}${p.added_by_name ? " · by " + esc(p.added_by_name) : ""}</div>
    ${section("Identification", row("Tag Number", p.tag_number) + row("Status", statusLabel(p.status)) + row("Purchase ID", p.receipt_number || "—") + row("Inventory ID", p.id) + row("Inward Date", d(p.inward_date)) + row("Created By", p.added_by_name || "—"))}
    ${p.status === "voided" ? section("Void Information", row("Voided By", p.voided_by_name || "—") + row("Voided On", dtm(p.voided_at)) + row("Reason", p.void_reason || "—")) : ""}
    ${section("Purchase Information", row("Dealer", p.dealer?.name || "—") + row("Purchase / Order No", p.purchase_order_number || "—") + row("Product Type", p.product_type?.label || "—") + row("Category", p.category?.name || "—") + row("Subcategory", p.subcategory?.name || "—"))}
    ${section("Location & Quality", row("Floor", p.floor?.label || "—") + row("Section", p.section?.label || "—") + row("Transaction Type", txnLabel(p.transaction_type)) + row("Purity", p.purity?.label || "—") + row("HUID", p.huid || "—") + row("RFID", p.rfid_tag_number || "—"))}
    ${section("Weight & Pricing", row("Pieces", p.pcs) + row("Gross Wt", pieceWt(p, p.gross_wt)) + row("Less Wt", pieceWt(p, p.less_wt)) + row("Net Wt", pieceWt(p, p.net_wt)) + row("Pure Wt", pieceWt(p, p.pure_wt)) + row("Piece Rate", money(p.pcs_rate)) + row("Purchase Rate", purchaseRateText(p, money)) + row("Wastage", Number(p.wastage) + " " + p.wastage_type) + row("Purchase MC", money(p.mc) + " " + p.mc_type) + row("Sale MC", saleMcText(p.sale_mc, p.mc_type)) + row("Total Amount", "₹" + money(p.total_amount)))}
  </body></html>`;
  const w = window.open("", "_blank");
  if (!w) return;
  w.document.write(html);
  w.document.close();
  w.focus();
  w.print();
}
