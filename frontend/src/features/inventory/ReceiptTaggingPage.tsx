import { useEffect, useMemo, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import {
  App, Button, Card, Col, Empty, Input, InputNumber, Modal, Row,
  Select, Space, Table, Tag, Typography,
} from "antd";
import {
  DeleteOutlined, EyeOutlined, PlusOutlined, SaveOutlined, SearchOutlined, TagsOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { BRAND } from "@/theme";
import { useLookup, LOOKUP } from "@/features/lookups/api";
import { usePurities, useSections } from "@/features/products/api";
import {
  useReceiptStatus, useTagItems, type ReceiptLine, type ReceiptStatus,
} from "./api";

const wt = (v: string | number) => Number(v).toFixed(3);
const num = (v: unknown) => Number(v ?? 0) || 0;
const money = (v: string | number) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/* Blue = Total purchased · Green = Tagged / entered · Red = Pending */
const C = { total: "#1e5aa8", tagged: BRAND.primary, pending: "#b4433b" };

/* -------- Total | Tagged | Pending summary -------- */
function StatusSummary({ s }: { s: ReceiptStatus }) {
  const cell = (v: ReactNode, color: string) => (
    <span style={{ color, fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{v}</span>
  );
  return (
    <Card size="small" style={{ background: BRAND.surface }}>
      <div style={{ display: "grid", gridTemplateColumns: "auto repeat(3,1fr)", gap: "4px 22px", maxWidth: 480 }}>
        <div />
        <div style={{ textAlign: "right", fontWeight: 600, color: C.total }}>Total</div>
        <div style={{ textAlign: "right", fontWeight: 600, color: C.tagged }}>Tagged</div>
        <div style={{ textAlign: "right", fontWeight: 600, color: C.pending }}>Pending</div>
        <div style={{ color: "#5B6B63" }}>G.Wt</div>
        <div style={{ textAlign: "right" }}>{cell(wt(s.total_g_wt), C.total)}</div>
        <div style={{ textAlign: "right" }}>{cell(wt(s.tagged_g_wt), C.tagged)}</div>
        <div style={{ textAlign: "right" }}>{cell(wt(s.pending_g_wt), C.pending)}</div>
        <div style={{ color: "#5B6B63" }}>Pcs</div>
        <div style={{ textAlign: "right" }}>{cell(s.total_qty, C.total)}</div>
        <div style={{ textAlign: "right" }}>{cell(s.tagged_qty, C.tagged)}</div>
        <div style={{ textAlign: "right" }}>{cell(s.pending_qty, C.pending)}</div>
      </div>
    </Card>
  );
}

/* -------- read-only field (purchase-derived, not manually entered) -------- */
function ReadOnlyField({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <label style={{ fontSize: 12, color: "#475569" }}>{label}</label>
      <div
        style={{
          height: 32, lineHeight: "30px", padding: "0 11px", borderRadius: 6,
          border: "1px solid #E7EBE8", background: "#F4F6F4", color: "#243330",
          fontWeight: 600, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis",
        }}
      >
        {value}
      </div>
    </div>
  );
}

/* -------- Item entry modal for one Category/Subcategory line -------- */
/** Weight Details are captured per individual piece. */
interface ItemRow {
  key: string;
  gross_wt: number;
  mc: number;
  mcType: string;
  wastage: number;
  wstType: string;
  piece_rate: number;
  hmCharge: number;
  hmTaxPct: number;
}

function TagModal({ line, status, onClose }: { line: ReceiptLine | null; status: ReceiptStatus; onClose: () => void }) {
  const { message } = App.useApp();
  const tag = useTagItems();
  const { data: purities } = usePurities();
  const { data: sections } = useSections();
  const { data: inwardTypes } = useLookup(LOOKUP.inwardType);

  const pending = line?.pending_qty ?? 0;
  const [rows, setRows] = useState<ItemRow[]>([]);
  // Product Details (batch — the classification applied to every tagged piece)
  const [inwardTypeId, setInwardTypeId] = useState<number | null>(null);

  // Purchase-derived (read-only): purity + section come straight from the purchase line.
  const purityRow = useMemo(
    () => (purities ?? []).find(
      (p) => Number(p.value) === Number(line?.purity) && p.product_type?.id === status.product_type_id,
    ),
    [purities, line, status.product_type_id],
  );
  const purityId = purityRow?.id ?? null;
  const sectionId = line?.section_id ?? line?.section?.id ?? null;
  const sectionName =
    line?.section?.name ?? (sections ?? []).find((x) => x.id === sectionId)?.name ?? "—";
  const purityLabel = purityRow?.label ?? (line ? `${Number(line.purity)}` : "—");

  // A fresh piece row seeded with the purchase line's rates — only where the line's
  // unit means the same thing for one piece. A "flat" MC / wastage on the purchase is
  // a total for the whole lot, so it is not copied (the user enters the piece's value).
  const newRow = (l: ReceiptLine | null): ItemRow => {
    const wstPerPiece = l?.wst_type === "%" || l?.wst_type === "/gm" || l?.wst_type === "/pcs";
    return {
      key: Math.random().toString(36).slice(2),
      gross_wt: 0,
      mc: l?.mc_units === "gm" ? num(l?.mc_value) : 0,
      mcType: "/gm",
      wastage: wstPerPiece ? num(l?.wastage) : 0,
      wstType: wstPerPiece ? l!.wst_type : "%",
      piece_rate: (l?.piece_rate_units ?? "flat") === "flat" ? num(l?.piece_rate) : 0,
      hmCharge: 0,
      hmTaxPct: 0,
    };
  };

  useEffect(() => {
    if (!line) return;
    setRows(Array.from({ length: Math.min(3, Math.max(pending, 1)) }, () => newRow(line)));
    setInwardTypeId(null);
  }, [line, pending]);

  function setCell(key: string, patch: Partial<ItemRow>) {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }
  const addRow = () => setRows((rs) => (rs.length < pending ? [...rs, newRow(line)] : rs));
  const removeRow = (key: string) => setRows((rs) => (rs.length > 1 ? rs.filter((r) => r.key !== key) : rs));

  // per-piece derived helpers (Net MC, Net Wst) — mirror the backend
  const netMc = (r: ItemRow) => (r.mcType === "/pcs" ? r.mc : r.mc * num(r.gross_wt));
  const netWst = (r: ItemRow) => {
    const g = num(r.gross_wt);
    return r.wstType === "%" ? (g * r.wastage) / 100 : r.wstType === "/gm" ? g * r.wastage : r.wastage;
  };
  const enteredG = useMemo(() => rows.reduce((s, r) => s + num(r.gross_wt), 0), [rows]);

  async function save() {
    if (!line) return;
    if (rows.length > pending) { message.error(`Only ${pending} piece(s) pending.`); return; }
    if (rows.some((r) => num(r.gross_wt) <= 0)) { message.error("Each piece needs a Gross Weight > 0."); return; }
    try {
      const res = await tag.mutateAsync({
        receipt_no: status.receipt_no, purchase_item_id: line.purchase_item_id,
        product_type_id: status.product_type_id, category_id: line.category_id,
        subcategory_id: line.subcategory_id, purity_id: purityId, section_id: sectionId,
        inward_type_id: inwardTypeId,
        items: rows.map((r) => ({
          gross_wt: String(r.gross_wt),
          mc: String(r.mc), mc_type: r.mcType,
          wastage: String(r.wastage), wastage_type: r.wstType,
          piece_rate: String(r.piece_rate),
          hm_charge: String(r.hmCharge), hm_tax_pct: String(r.hmTaxPct),
        })),
      });
      message.success(`Tagged ${res.created.length} item(s). Tags: ${res.created.map((c) => c.tag_number).join(", ")}`);
      (res.warnings ?? []).forEach((w) => message.warning(w));
      onClose();
    } catch (e) { message.error(errorMessage(e)); }
  }

  const nInput = (r: ItemRow, key: keyof ItemRow, width = 78, step = 1) => (
    <InputNumber min={0} step={step} style={{ width }} value={r[key] as number} onChange={(v) => setCell(r.key, { [key]: num(v) } as Partial<ItemRow>)} />
  );

  // Section 2 — Weight Details, one row per physical piece.
  const cols = [
    { title: "#", width: 40, render: (_v: unknown, _r: ItemRow, i: number) => i + 1 },
    { title: "G.Wt *", width: 96, render: (_v: unknown, r: ItemRow) => nInput(r, "gross_wt", 88, 0.001) },
    { title: "MC", width: 84, render: (_v: unknown, r: ItemRow) => nInput(r, "mc", 76) },
    { title: "MC Type", width: 88, render: (_v: unknown, r: ItemRow) => <Select style={{ width: 80 }} value={r.mcType} onChange={(v) => setCell(r.key, { mcType: v })} options={["/gm", "/pcs"].map((x) => ({ value: x, label: x }))} /> },
    { title: "Net MC", width: 84, align: "right" as const, render: (_v: unknown, r: ItemRow) => money(netMc(r)) },
    { title: "Wst", width: 76, render: (_v: unknown, r: ItemRow) => nInput(r, "wastage", 68) },
    { title: "Wst Type", width: 84, render: (_v: unknown, r: ItemRow) => <Select style={{ width: 76 }} value={r.wstType} onChange={(v) => setCell(r.key, { wstType: v })} options={["%", "/gm", "/pcs"].map((x) => ({ value: x, label: x }))} /> },
    { title: "Net Wst", width: 80, align: "right" as const, render: (_v: unknown, r: ItemRow) => wt(netWst(r)) },
    { title: "Piece Rate", width: 96, render: (_v: unknown, r: ItemRow) => nInput(r, "piece_rate", 88) },
    { title: "H/M Charge", width: 100, render: (_v: unknown, r: ItemRow) => nInput(r, "hmCharge", 88) },
    { title: "H/M Tax (%)", width: 100, render: (_v: unknown, r: ItemRow) => <InputNumber min={0} max={100} disabled={num(r.hmCharge) <= 0} style={{ width: 88 }} value={r.hmTaxPct} onChange={(v) => setCell(r.key, { hmTaxPct: num(v) })} /> },
    { title: "", width: 44, fixed: "right" as const, render: (_v: unknown, r: ItemRow) => <Button size="small" danger icon={<DeleteOutlined />} onClick={() => removeRow(r.key)} /> },
  ];

  const title = line ? `${line.subcategory?.name || line.category?.name || "Item"} — tag pending pieces` : "";

  return (
    <Modal open={Boolean(line)} onCancel={onClose} width={1040} title={title} okText="Save"
      footer={[
        <Button key="cancel" onClick={onClose}>Cancel</Button>,
        <Button key="save" type="primary" icon={<SaveOutlined />} loading={tag.isPending} onClick={save}>Save & Tag</Button>,
      ]}>
      {line && (
        <>
          <Space size="large" wrap style={{ marginBottom: 12 }}>
            <span>Purchased: <b style={{ color: C.total }}>{line.total_qty}</b></span>
            <span>Tagged: <b style={{ color: C.tagged }}>{line.tagged_qty}</b></span>
            <span>Pending: <b style={{ color: C.pending }}>{line.pending_qty}</b></span>
            <span style={{ color: "#94a3b8" }}>|</span>
            <span>Entering: <b>{rows.length}</b></span>
            <span>Entered G.Wt: <b>{wt(enteredG)}</b> / Pending {wt(line.pending_g_wt)}</span>
          </Space>

          {/* Section 1 — Product Details (from the purchase) */}
          <Card size="small" title="Product Details" style={{ marginBottom: 12, borderLeft: `3px solid ${BRAND.primary}` }}>
            <Row gutter={[12, 10]}>
              <Col xs={12} md={4}><ReadOnlyField label="Product Type" value={status.product_type?.label ?? "—"} /></Col>
              <Col xs={12} md={5}><ReadOnlyField label="Category" value={line.category?.name ?? "—"} /></Col>
              <Col xs={12} md={5}><ReadOnlyField label="Subcategory" value={line.subcategory?.name ?? "—"} /></Col>
              <Col xs={12} md={4}><ReadOnlyField label="Purity" value={<Tag color="green" style={{ margin: 0 }}>{purityLabel}</Tag>} /></Col>
              <Col xs={12} md={3}><ReadOnlyField label="Section" value={sectionName} /></Col>
              <Col xs={12} md={3}>
                <label style={{ fontSize: 12, color: "#475569" }}>Inward Type</label>
                <Select showSearch optionFilterProp="label" allowClear placeholder="Inward" style={{ width: "100%" }} value={inwardTypeId ?? undefined} onChange={(v) => setInwardTypeId(v ?? null)} options={(inwardTypes ?? []).map((x) => ({ value: x.id, label: x.label }))} />
              </Col>
            </Row>
          </Card>

          {/* Section 2 — Weight Details, per individual piece */}
          <Card
            size="small"
            title={<span>Weight Details <Typography.Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>— per individual piece ({line.category?.name}{line.subcategory ? ` / ${line.subcategory.name}` : ""})</Typography.Text></span>}
            style={{ borderLeft: `3px solid ${BRAND.gold}` }}
          >
            <Table<ItemRow> rowKey="key" dataSource={rows} columns={cols} size="small" pagination={false} scroll={{ x: "max-content" }} />
            <Button style={{ marginTop: 10 }} icon={<PlusOutlined />} disabled={rows.length >= pending} onClick={addRow}>
              Add Piece ({rows.length}/{pending})
            </Button>
          </Card>
        </>
      )}
    </Modal>
  );
}

/* -------- Add Product (receipt-based tagging) page -------- */
export function ReceiptTaggingPage() {
  const navigate = useNavigate();
  const [receiptNo, setReceiptNo] = useState<string | null>(null);
  const { data: status, isLoading, isError, error } = useReceiptStatus(receiptNo);
  const [activeLine, setActiveLine] = useState<ReceiptLine | null>(null);

  const catCol = {
    title: "Category / Subcategory", width: 220, fixed: "left" as const,
    render: (_v: unknown, r: ReceiptLine) => (
      <div><div style={{ fontWeight: 600 }}>{r.category?.name ?? "—"}</div>{r.subcategory && <div style={{ fontSize: 12, color: "#94a3b8" }}>{r.subcategory.name}</div>}</div>
    ),
  };
  const grpTitle = (t: string, color: string) => <span style={{ color, fontWeight: 700 }}>{t}</span>;

  const columns = [
    catCol,
    {
      title: grpTitle("Total Purchased", C.total),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: C.total }}>{r.total_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.total }}>{wt(r.total_g_wt)}</span> },
        { title: "Wst", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => wt(r.wst) },
        { title: "MC", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => money(r.mc) },
        { title: "Stone Cost", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => money(r.stone_cost) },
      ],
    },
    {
      title: grpTitle("Tagged", C.tagged),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: C.tagged }}>{r.tagged_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.tagged }}>{wt(r.tagged_g_wt)}</span> },
      ],
    },
    {
      title: grpTitle("Pending", C.pending),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: r.pending_qty > 0 ? C.pending : "#94a3b8" }}>{r.pending_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.pending }}>{wt(r.pending_g_wt)}</span> },
      ],
    },
    {
      title: "Action", fixed: "right" as const, width: 110,
      render: (_v: unknown, r: ReceiptLine) => (
        <Button size="small" type="primary" ghost icon={<TagsOutlined />} disabled={r.pending_qty <= 0} onClick={() => setActiveLine(r)}>Tag</Button>
      ),
    },
  ];

  return (
    <div>
      <Space style={{ marginBottom: 12, justifyContent: "space-between", width: "100%" }}>
        <div>
          <Typography.Text type="secondary">Products / Products / Add</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>Add Product — Tag from Receipt</Typography.Title>
        </div>
        <Button icon={<EyeOutlined />} onClick={() => navigate("/products/products/inventory")}>View Inventory</Button>
      </Space>

      <Card size="small" style={{ marginBottom: 14 }}>
        <Row gutter={[16, 12]} align="middle">
          <Col xs={24} md={10}>
            <label style={{ fontSize: 12, color: "#475569" }}>Receipt Number *</label>
            <Input.Search allowClear enterButton={<><SearchOutlined /> Load</>} placeholder="Enter / search Purchase Receipt No (e.g. M2526RMO0001)"
              defaultValue={receiptNo ?? ""} onSearch={(v) => setReceiptNo(v.trim() || null)} />
          </Col>
          {status && (
            <Col xs={24} md={14}>
              <Space size="large" wrap>
                <span>Dealer: <b>{status.dealer?.name ?? "—"}</b></span>
                <span>Type: <b>{status.product_type?.label ?? "—"}</b></span>
                <span>Date: <b>{status.transaction_date ? dayjs(status.transaction_date).format("DD-MM-YYYY") : "—"}</b></span>
              </Space>
            </Col>
          )}
        </Row>
      </Card>

      {isError && (
        <Card size="small"><Empty description={errorMessage(error, "No purchase found for that Receipt No")} /></Card>
      )}

      {status && (
        <>
          <div style={{ marginBottom: 14 }}><StatusSummary s={status} /></div>
          <Card size="small" title="Receipt Details — click a Category/Subcategory row (or Tag) to enter individual pieces">
            <Table<ReceiptLine>
              rowKey="purchase_item_id"
              loading={isLoading}
              dataSource={status.lines}
              columns={columns}
              size="small"
              pagination={false}
              scroll={{ x: "max-content" }}
              onRow={(r) => ({ onClick: () => r.pending_qty > 0 && setActiveLine(r), style: { cursor: r.pending_qty > 0 ? "pointer" : "default" } })}
            />
          </Card>
        </>
      )}

      {!status && !isError && !isLoading && (
        <Card size="small"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Enter a Receipt Number to load the purchase and start tagging." /></Card>
      )}

      {status && <TagModal line={activeLine} status={status} onClose={() => setActiveLine(null)} />}
    </div>
  );
}
