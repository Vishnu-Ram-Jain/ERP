import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Col, Dropdown, Empty, Input, InputNumber, Modal, Row,
  Select, Space, Table, Tag, Tooltip, Typography,
} from "antd";
import {
  ArrowLeftOutlined, DeleteOutlined, DownOutlined, EyeOutlined, PlusOutlined, PrinterOutlined, RedoOutlined, SearchOutlined, TagsOutlined,
} from "@ant-design/icons";
import { useAskToPrint } from "@/features/tagPrint/askToPrint";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { BRAND } from "@/theme";
import { useLookup, LOOKUP } from "@/features/lookups/api";
import { usePurities, useSections, useSubcategoryOptions } from "@/features/products/api";
import {
  fetchTagRequestStatus, newIdempotencyKey, suggestTaggablePurchases, useReceiptStatus, useTagItems,
  type ReceiptLine, type ReceiptStatus, type TagResult,
} from "./api";
import {
  acknowledgeConflict, acknowledgeIncompatible, listPending, resolveByStatus, runTagOperation, usableStorage,
  type IncompatibleAck, type PendingTagOperation, type TagPayload,
} from "./tagOperations";
import { PendingTagAlerts, PieceClassSelect, describeOp, num, tagModalFooter, wt } from "./tagModalParts";
import { checkTagQuantity } from "./tagQuantity";
import { checkMultiTag, classProblem, saleMcProblem, trayProblem, type PieceClass } from "./tagRows";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { fetchOrderTagStatus, sendOrderTag, suggestOrders, useInvalidateOrders, useOrderByNumber } from "@/features/orders/api";
import { isOldSilverReceiptNo, isOrderNo, itemText, looksLikeOrderNo } from "@/features/orders/orderRules";
import { OrderTagging } from "@/features/orders/OrderTagging";
import { findOldSilverReceipt } from "@/features/oldSilver/api";
import { checkTagWeight } from "./tagWeight";
import { SALE_RATE_HELP, allocatePurchaseValue, purchaseValueText } from "./purchaseValue";
import { SALE_MC_TYPES, SALE_WASTAGE_TYPES, defaultSaleWastage, purchaseCharges } from "./pieceCharges";
import { failedDialogMessage, showFailed } from "@/components/failedDialogState";

/** Unresolved tagging operations live in sessionStorage: they survive a page reload
 *  in this tab (so a request with an unknown outcome can be retried with its original
 *  key); they are not shared with other tabs and end when the tab is closed. If it is
 *  unavailable, tagging is refused (no weaker in-memory fallback). */
const OPS_STORE = usableStorage(() => window.sessionStorage);
const UNIDENTIFIED_TEXT =
  "Tagging is blocked in this browser tab: it holds saved tagging data that cannot be attributed to a purchase "
  + "line, so it cannot be checked or retried safely. Ask an administrator to confirm the purchase counts, then "
  + "continue in a new browser tab (this one keeps the data unchanged).";
const STORAGE_UNAVAILABLE =
  "Tagging is disabled in this browser window: it cannot save the tagging in progress, so a "
  + "dropped connection could not be recovered safely. Allow site data for this app (or leave "
  + "private browsing) and reload the page.";

const money = (v: string | number) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** Suggestions of the source field: orders for the start of an Order ID, else purchases with pieces to tag. */
const suggestSources = (q: string, signal: AbortSignal) => (looksLikeOrderNo(q) ? suggestOrders(q, signal) : suggestTaggablePurchases(q, signal));

/* Blue = Total purchased · Green = Tagged / entered · Red = Pending */
const C = { total: "#1e5aa8", tagged: BRAND.primary, pending: "#b4433b", returned: "#b45309" };

/* -------- Total | Tagged | Pending summary -------- */
function StatusSummary({ s }: { s: ReceiptStatus }) {
  const cell = (v: ReactNode, color: string) => (
    <span style={{ color, fontWeight: 700, fontVariantNumeric: "tabular-nums" }}>{v}</span>
  );
  // Purchase Return: untagged goods sent back to the dealer are neither tagged nor pending.
  const returned = (s.returned_qty ?? 0) > 0;
  // Goods sent to another branch are counted and tagged there.
  const elsewhere = s.lines.reduce((n, x) => n + (x.elsewhere_qty ?? 0), 0);
  const head = (label: string, color: string) => <div style={{ textAlign: "right", fontWeight: 600, color }}>{label}</div>;
  return (
    <Card size="small" style={{ background: BRAND.surface }}>
      <div style={{ display: "grid", gridTemplateColumns: `auto repeat(${returned ? 4 : 3},1fr)`, gap: "4px 22px", maxWidth: returned ? 600 : 480 }}>
        <div />
        {head("Total", C.total)}
        {head("Tagged", C.tagged)}
        {returned && head("Returned", C.returned)}
        {head("Pending", C.pending)}
        <div style={{ color: "#5B6B63" }}>G.Wt</div>
        <div style={{ textAlign: "right" }}>{cell(wt(s.total_g_wt), C.total)}</div>
        <div style={{ textAlign: "right" }}>{cell(wt(s.tagged_g_wt), C.tagged)}</div>
        {returned && <div style={{ textAlign: "right" }}>{cell(wt(s.returned_g_wt ?? "0"), C.returned)}</div>}
        <div style={{ textAlign: "right" }}>{cell(wt(s.pending_g_wt), C.pending)}</div>
        <div style={{ color: "#5B6B63" }}>Pcs</div>
        <div style={{ textAlign: "right" }}>{cell(s.total_qty, C.total)}</div>
        <div style={{ textAlign: "right" }}>{cell(s.tagged_qty, C.tagged)}</div>
        {returned && <div style={{ textAlign: "right" }}>{cell(s.returned_qty, C.returned)}</div>}
        <div style={{ textAlign: "right" }}>{cell(s.pending_qty, C.pending)}</div>
      </div>
      {elsewhere > 0 && <div style={{ color: "#5B6B63", marginTop: 6 }}>{elsewhere} pcs of this purchase are not in this branch and not counted here.</div>}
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
/** Tag: one row per piece. Multi-tag: one row of details for N pieces of the same weight. */
type TagMode = "tag" | "multi";

/** Category / Subcategory / Section of a piece default to the purchase line's (Phase 3, item 10). */
const lineClass = (l: ReceiptLine | null): PieceClass => ({
  category_id: l?.category_id ?? null,
  subcategory_id: l?.subcategory_id ?? null,
  section_id: l?.section_id ?? l?.section?.id ?? null,
});

interface ItemRow extends PieceClass {
  key: string;
  gross_wt: number;
  // Purchase MC and wastage are not entered: they come from the purchase line
  // (owner 2026-12-12, pieceCharges.ts). The sale charges below are the piece's own.
  /** Sale MC (> 0), in its own Sale MC Type. */
  saleMc: number;
  saleMcType: string;
  saleWst: number;
  saleWstType: string;
  /** Sale Rate (Sales Stage 2): 0 = priced at sale; > 0 = the piece's full sale value. */
  saleRate: number;
  /** Tray Number (owner 2026-12-22): optional, letters and digits; never printed on the tag. */
  tray_no: string;
}

function TagModal({ line, mode, status, pendingOp, running, onRun, onAcknowledge, onCheckStatus, incompatibleAck, onAcknowledgeIncompatible, onClose }: {
  line: ReceiptLine | null;
  mode: TagMode;
  status: ReceiptStatus;
  /** An earlier operation on this line whose outcome is not confirmed yet. */
  pendingOp: PendingTagOperation | null;
  running: boolean;
  /** Runs (or retries) a tagging operation; resolves true when it is settled successfully. */
  onRun: (payload: TagPayload) => Promise<boolean>;
  /** Re-reads the receipt, then clears a conflict the server confirmed was never committed. */
  onAcknowledge: (op: PendingTagOperation) => Promise<void>;
  /** Asks the server whether the caller's own request under the operation's key was committed. */
  onCheckStatus: (op: PendingTagOperation) => Promise<void>;
  /** Set after a status check found nothing recorded for this incompatible entry. */
  incompatibleAck: IncompatibleAck | null;
  onAcknowledgeIncompatible: (ack: IncompatibleAck) => Promise<void>;
  onClose: () => void;
}) {
  const { message } = App.useApp();
  // Purchase Value is internal cost: previewed only for users with sale:view_cost.
  const canViewCost = useAuth().can("sale:view_cost");
  const { data: purities } = usePurities();
  const { data: sections } = useSections();
  const { data: inwardTypes } = useLookup(LOOKUP.inwardType);
  const { data: subcategoryData } = useSubcategoryOptions();
  const subs = subcategoryData ?? [];

  const pending = line?.pending_qty ?? 0;
  const lineId = line?.purchase_item_id ?? null;
  // The purchase line's own Transaction Type decides the flow; it is never re-chosen here.
  const byPiece = line?.transaction_type === "piece";
  // Piece lines: how many pending pieces to tag now (one asset + Tag Number each).
  // The employee's entry, kept exactly as typed (null = empty / not a number); never clamped.
  const [qty, setQty] = useState<number | null>(0);
  // Piece lines: the Sale Piece Price of the pieces tagged now (required, > 0).
  const [salePiecePrice, setSalePiecePrice] = useState<number | null>(null);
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
  const sectionId = line?.section_id ?? line?.section?.id ?? null;
  const sectionName =
    line?.section?.name ?? (sections ?? []).find((x) => x.id === sectionId)?.name ?? "—";
  const purityLabel = purityRow?.label ?? (line ? `${Number(line.purity)}` : "—");

  // A fresh piece row. Its purchase charges follow from the line and the weight entered.
  // ERP-DEV-066: Silver Articles start with the automatic Sale Wastage (editable).
  const newRow = (l: ReceiptLine | null): ItemRow => {
    const sw = l ? defaultSaleWastage(status.product_type?.label, l.purity, l) : { wastage: 0, type: "%" };
    return {
    key: Math.random().toString(36).slice(2),
    gross_wt: 0,
    saleMc: 0,
    saleMcType: "/gm",
    saleWst: sw.wastage,
    saleWstType: sw.type,
    saleRate: 0,
    tray_no: "",
    ...lineClass(l),
    };
  };
  // Piece line: one classification for the pieces tagged now. Multi-tag: the common row.
  const [pieceClass, setPieceClass] = useState<PieceClass>(() => lineClass(line));
  const [pieceTray, setPieceTray] = useState("");
  const [multiRow, setMultiRow] = useState<ItemRow>(() => newRow(line));
  const [multiCount, setMultiCount] = useState<number | null>(null);
  const [multiWeight, setMultiWeight] = useState<number | null>(null);

  // Fresh entry when the dialog opens for a line. Later refreshes of the receipt (e.g.
  // after a failed request) update the counts shown but keep what the user entered.
  useEffect(() => {
    if (!line) return;
    setRows(Array.from({ length: Math.min(3, Math.max(pending, 1)) }, () => newRow(line)));
    setQty(pending);
    setSalePiecePrice(null);
    setInwardTypeId(null);
    setPieceClass(lineClass(line));
    setMultiRow(newRow(line));
    setMultiCount(pending);
    setMultiWeight(null);
  }, [lineId, pendingOp?.key, mode]);

  function setCell(key: string, patch: Partial<ItemRow>) {
    setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  }
  const addRow = () => setRows((rs) => (rs.length < pending ? [...rs, newRow(line)] : rs));
  const removeRow = (key: string) => setRows((rs) => (rs.length > 1 ? rs.filter((r) => r.key !== key) : rs));

  // The purchase charges of a piece of this weight (mirror of inventory/charges.py).
  const pc = (gross: unknown) => (line ? purchaseCharges(line, gross) : null);
  const enteredG = useMemo(() => rows.reduce((s, r) => s + num(r.gross_wt), 0), [rows]);
  const overweight = !byPiece && !!line && !checkTagWeight(rows.map((r) => r.gross_wt), line.pending_g_wt).ok;
  const qtyCheck = checkTagQuantity(qty, pending);
  const multiCheck = checkMultiTag(multiCount, multiWeight, pending, line?.pending_g_wt);
  // Purchase Value preview (backend authoritative): the line's Sub Total shared by weight
  // (by count on a Piece line), continuing after the pieces already tagged.
  const rowValues = useMemo(
    () => allocatePurchaseValue(line?.sub_total, line?.total_g_wt, rows.map((r) => num(r.gross_wt)), line?.tagged_g_wt),
    [line, rows],
  );
  const sumValues = (vs: (string | null)[]) =>
    vs.length && vs.every((v) => v !== null)
      ? `₹${money(vs.reduce((s, v) => s + Math.round(Number(v) * 100), 0) / 100)}` : "Not Available";
  const multiValues = multiCheck.ok
    ? allocatePurchaseValue(line?.sub_total, line?.total_g_wt, multiCheck.weights.map(() => num(multiWeight)), line?.tagged_g_wt)
    : [];
  const pieceValues = qtyCheck.ok
    ? allocatePurchaseValue(line?.sub_total, line?.total_qty, Array.from({ length: qtyCheck.quantity }, () => 1), line?.tagged_qty)
    : [];

  async function save() {
    if (!line) return;
    // An unconfirmed earlier operation must be resolved first, by retrying it unchanged.
    if (pendingOp?.conflict || pendingOp?.incompatible) return; // never re-sent
    if (pendingOp) { if (await onRun(pendingOp.payload)) onClose(); return; }
    if (byPiece) {
      // Checked before anything is stored or sent: an invalid quantity creates no
      // tagging operation and no request.
      const check = checkTagQuantity(qty, pending);
      if (!check.ok) { message.error(check.message); return; }
      const problem = classProblem(pieceClass, subs) ?? trayProblem(pieceTray);
      if (problem) { message.error(problem); return; }
      if (!(num(salePiecePrice) > 0)) { message.error("Enter the Sale Piece Price (greater than 0)."); return; }
      if (await onRun({
        receipt_no: status.receipt_no, purchase_item_id: line.purchase_item_id,
        inward_type_id: inwardTypeId, quantity: check.quantity, ...pieceClass,
        sale_price: String(salePiecePrice), tray_no: pieceTray.trim(),
      })) onClose();
      return;
    }
    // Multi-tag (Phase 3, item 11): one row of details for N pieces of the same weight,
    // sent as ONE request (one item per piece) under one Idempotency-Key, so either every
    // piece is tagged or none is.
    const pieces: ItemRow[] = [];
    if (mode === "multi") {
      if (!multiCheck.ok) { message.error(multiCheck.message, 8); return; }
      const problem = saleMcProblem(multiRow.saleMc, multiRow.saleRate) ?? classProblem(multiRow, subs) ?? trayProblem(multiRow.tray_no);
      if (problem) { message.error(problem); return; }
      multiCheck.weights.forEach(() => pieces.push({ ...multiRow, gross_wt: multiWeight as number }));
    } else {
      if (rows.length > pending) { message.error(`Only ${pending} piece(s) pending.`); return; }
      if (rows.some((r) => num(r.gross_wt) <= 0)) { message.error("Each piece needs a Gross Weight > 0."); return; }
      const where = (i: number) => (rows.length > 1 ? `Piece ${i + 1}: ` : "");
      const problem = rows
        .map((r, i) => saleMcProblem(r.saleMc, r.saleRate, where(i)) ?? classProblem(r, subs, where(i)) ?? trayProblem(r.tray_no, where(i)))
        .find((x) => x !== null);
      if (problem) { message.error(problem); return; }
      pieces.push(...rows);
    }
    // GM-012: never more gross weight than the line has left (zero tolerance). Checked
    // before anything is stored or sent; the server enforces the same rule regardless.
    const weight = checkTagWeight(pieces.map((r) => r.gross_wt), line.pending_g_wt);
    if (!weight.ok) { if (!showFailed(weight.message)) message.error(weight.message, 8); return; }
    const done = await onRun({
      receipt_no: status.receipt_no, purchase_item_id: line.purchase_item_id,
      inward_type_id: inwardTypeId,
      items: pieces.map((r) => ({
        gross_wt: String(r.gross_wt),
        sale_mc: String(r.saleMc), sale_mc_type: r.saleMcType,
        sale_wastage: String(r.saleWst), sale_wastage_type: r.saleWstType,
        sale_price: String(r.saleRate),
        category_id: r.category_id, subcategory_id: r.subcategory_id, section_id: r.section_id,
        tray_no: r.tray_no.trim(),
      })),
    });
    if (done) onClose();
  }

  // Category / Subcategory / Section pickers of one piece (or of the Multi-tag row).
  const classPicker = (cls: PieceClass, onChange: (c: PieceClass) => void, part: keyof PieceClass, width: number | string = 140) =>
    <PieceClassSelect cls={cls} onChange={onChange} part={part} width={width} />;
  const lbl = (t: string) => <label style={{ fontSize: 12, color: "#475569", display: "block" }}>{t}</label>;
  // A read-only purchase figure (grey: taken from the purchase, not typed).
  const ro = (v: ReactNode) => <span style={{ color: "#64748b" }}>{v}</span>;
  const multiPc = pc(multiWeight ?? 0);
  const mInput = (key: keyof ItemRow, step = 1, disabled = false) => (
    <InputNumber min={0} step={step} disabled={disabled} style={{ width: "100%" }} value={multiRow[key] as number}
      onChange={(v) => setMultiRow((m) => ({ ...m, [key]: num(v) }))} />
  );

  const nInput = (r: ItemRow, key: keyof ItemRow, width = 78, step = 1) => (
    <InputNumber min={0} step={step} style={{ width }} value={r[key] as number} onChange={(v) => setCell(r.key, { [key]: num(v) } as Partial<ItemRow>)} />
  );

  // Section 2 — Weight Details, one row per physical piece. Category / Subcategory /
  // Section come first, right after the row number (ERP-DEV-032).
  const cols = [
    { title: "#", width: 40, render: (_v: unknown, _r: ItemRow, i: number) => i + 1 },
    { title: "Category *", width: 150, render: (_v: unknown, r: ItemRow) => classPicker(r, (c) => setCell(r.key, c), "category_id") },
    { title: "Subcategory *", width: 150, render: (_v: unknown, r: ItemRow) => classPicker(r, (c) => setCell(r.key, c), "subcategory_id") },
    { title: "Section *", width: 140, render: (_v: unknown, r: ItemRow) => classPicker(r, (c) => setCell(r.key, c), "section_id", 130) },
    { title: <Tooltip title="Optional: letters and digits with single hyphens, e.g. 007, T01 or RING-01. Not printed on the tag.">Tray No</Tooltip>, width: 96, render: (_v: unknown, r: ItemRow) => (
      <Input style={{ width: 88 }} maxLength={30} value={r.tray_no} status={trayProblem(r.tray_no) ? "error" : undefined} aria-label="Tray Number"
        onChange={(e) => setCell(r.key, { tray_no: e.target.value })} />) },
    { title: "G.Wt *", width: 96, render: (_v: unknown, r: ItemRow) => nInput(r, "gross_wt", 88, 0.001) },
    // Purchase: taken from the purchase line, calculated from the weight; never typed.
    { title: <Tooltip title="From the purchase line, calculated from the weight. Not editable.">Purchase</Tooltip>, children: [
      { title: "P.MC", width: 80, align: "right" as const, render: (_v: unknown, r: ItemRow) => ro(money(pc(r.gross_wt)?.mc ?? 0)) },
      { title: "P.MC Type", width: 78, render: (_v: unknown, r: ItemRow) => ro(pc(r.gross_wt)?.mcType ?? "—") },
      { title: "Total P.MC", width: 90, align: "right" as const, render: (_v: unknown, r: ItemRow) => ro(money(pc(r.gross_wt)?.netMc ?? 0)) },
      { title: "P.Wst", width: 72, align: "right" as const, render: (_v: unknown, r: ItemRow) => ro(String(pc(r.gross_wt)?.wastage ?? 0)) },
      { title: "P.Wst Type", width: 80, render: (_v: unknown, r: ItemRow) => ro(pc(r.gross_wt)?.wastageType ?? "—") },
      { title: "P.Wst (g)", width: 80, align: "right" as const, render: (_v: unknown, r: ItemRow) => ro(wt(pc(r.gross_wt)?.wastageGrams ?? 0)) },
      ...(canViewCost ? [{ title: <Tooltip title="This piece's share of the purchase line's value (cost).">Purchase Value</Tooltip>, width: 110, align: "right" as const,
        render: (_v: unknown, _r: ItemRow, i: number) => ro(rowValues[i] === null ? purchaseValueText(null) : money(rowValues[i]!)) }] : []),
    ] },
    // Sale: entered per piece; they price the piece at sale when its Sale Rate is 0.
    { title: "Sale", children: [
      { title: "Sale MC *", width: 92, render: (_v: unknown, r: ItemRow) => nInput(r, "saleMc", 84) },
      { title: "Sale MC Type", width: 92, render: (_v: unknown, r: ItemRow) => <Select style={{ width: 84 }} value={r.saleMcType} onChange={(v) => setCell(r.key, { saleMcType: v })} options={SALE_MC_TYPES.map((x) => ({ value: x, label: x }))} /> },
      { title: "Sale Wst", width: 80, render: (_v: unknown, r: ItemRow) => nInput(r, "saleWst", 72, 0.001) },
      { title: "Sale Wst Type", width: 92, render: (_v: unknown, r: ItemRow) => <Select style={{ width: 84 }} value={r.saleWstType} onChange={(v) => setCell(r.key, { saleWstType: v })} options={SALE_WASTAGE_TYPES.map((x) => ({ value: x, label: x }))} /> },
      { title: <Tooltip title={SALE_RATE_HELP}>Sale Value</Tooltip>, width: 96, render: (_v: unknown, r: ItemRow) => nInput(r, "saleRate", 88) },
    ] },
    { title: "", width: 44, fixed: "right" as const, render: (_v: unknown, r: ItemRow) => <Button size="small" danger icon={<DeleteOutlined />} onClick={() => removeRow(r.key)} /> },
  ];

  const title = line
    ? `${line.subcategory?.name || line.category?.name || "Item"} — ${mode === "multi" ? "Multi-tag" : "tag"} pending pieces`
    : "";

  return (
    <Modal open={Boolean(line)} onCancel={onClose} width={mode === "multi" || byPiece ? 1040 : 1280} title={title} okText="Save"
      footer={tagModalFooter({ pendingOp, running, onAcknowledge, onCheckStatus, incompatibleAck, onAcknowledgeIncompatible, onClose }, save)}>
      {line && <PendingTagAlerts pendingOp={pendingOp} incompatibleAck={incompatibleAck} />}
      {line && !pendingOp && (
        <>
          <Space size="large" wrap style={{ marginBottom: 12 }}>
            <span>Purchased: <b style={{ color: C.total }}>{line.total_qty}</b></span>
            <span>Tagged: <b style={{ color: C.tagged }}>{line.tagged_qty}</b></span>
            <span>Pending: <b style={{ color: C.pending }}>{line.pending_qty}</b></span>
            <span style={{ color: "#94a3b8" }}>|</span>
            {byPiece ? (
              <span>Tagging now: <b>{qtyCheck.ok ? qtyCheck.quantity : "—"}</b> piece(s)</span>
            ) : mode === "multi" ? (
              <span style={multiCheck.ok || multiWeight === null ? undefined : { color: "#D32F2F" }}>
                Multi-tag: <b>{multiCheck.ok ? multiCheck.count : "—"}</b> piece(s),{" "}
                <b>{multiCheck.ok ? wt(multiCheck.count * num(multiWeight)) : "—"}</b> g / Pending {wt(line.pending_g_wt)}
              </span>
            ) : (
              <>
                <span>Entering: <b>{rows.length}</b></span>
                <span style={overweight ? { color: "#D32F2F" } : undefined}>
                  Entered G.Wt: <b>{wt(enteredG)}</b> / Pending {wt(line.pending_g_wt)}
                  {overweight && " — more than is left to tag"}
                </span>
              </>
            )}
          </Space>

          {/* Section 1 — Product Details (from the purchase) */}
          <Card size="small" title="Product Details" style={{ marginBottom: 12, borderLeft: `3px solid ${BRAND.primary}` }}>
            <Row gutter={[12, 10]}>
              <Col xs={12} md={4}><ReadOnlyField label="Product Type" value={status.product_type?.label ?? "—"} /></Col>
              <Col xs={12} md={5}><ReadOnlyField label="Purchase Category" value={line.category?.name ?? "—"} /></Col>
              <Col xs={12} md={5}><ReadOnlyField label="Purchase Subcategory" value={line.subcategory?.name ?? "—"} /></Col>
              <Col xs={12} md={4}><ReadOnlyField label="Transaction Type" value={byPiece ? <Tag color="blue" style={{ margin: 0 }}>Piece</Tag> : line.transaction_type === "gm" ? "gm" : "Legacy"} /></Col>
              <Col xs={12} md={4}><ReadOnlyField label="Purity" value={byPiece ? "Not applicable" : <Tag color="green" style={{ margin: 0 }}>{purityLabel}</Tag>} /></Col>
              <Col xs={12} md={3}><ReadOnlyField label="Purchase Section" value={sectionName} /></Col>
              {!byPiece && <Col xs={12} md={4}><ReadOnlyField label="Purchase Rate/g (pure)" value={`₹${money(line.rate_per_gram ?? 0)}`} /></Col>}
              <Col xs={12} md={3}>
                <label style={{ fontSize: 12, color: "#475569" }}>Inward Type</label>
                <Select showSearch optionFilterProp="label" allowClear placeholder="Inward" style={{ width: "100%" }} value={inwardTypeId ?? undefined} onChange={(v) => setInwardTypeId(v ?? null)} options={(inwardTypes ?? []).map((x) => ({ value: x.id, label: x.label }))} />
              </Col>
            </Row>
          </Card>

          {/* Section 2 (Piece line) — quantity only: one asset per physical piece */}
          {byPiece && (
            <Card size="small" title="Piece Details" style={{ borderLeft: `3px solid ${BRAND.gold}` }}>
              <Row gutter={[16, 12]} align="bottom">
                <Col xs={12} md={5}>
                  <label style={{ fontSize: 12, color: "#475569" }}>{mode === "multi" ? "Number of Pieces *" : "Pieces to tag *"}</label>
                  <InputNumber style={{ width: "100%" }} value={qty} status={qtyCheck.ok ? undefined : "error"}
                    onChange={(v) => setQty(typeof v === "number" && Number.isFinite(v) ? v : null)} />
                  {!qtyCheck.ok && <div role="alert" style={{ color: "#dc2626", fontSize: 12, marginTop: 4 }}>{qtyCheck.message}</div>}
                </Col>
                <Col xs={12} md={5}><ReadOnlyField label="Purchase Piece Price" value={`₹${money(line.piece_rate)}`} /></Col>
                <Col xs={12} md={5}>
                  <label style={{ fontSize: 12, color: "#475569" }}>Sale Piece Price *</label>
                  <InputNumber min={0} step={1} prefix="₹" style={{ width: "100%" }} value={salePiecePrice}
                    status={salePiecePrice !== null && !(salePiecePrice > 0) ? "error" : undefined}
                    onChange={(v) => setSalePiecePrice(typeof v === "number" && Number.isFinite(v) ? v : null)} />
                </Col>
                {canViewCost && <Col xs={12} md={4}><ReadOnlyField label="Purchase Value" value={qtyCheck.ok ? sumValues(pieceValues) : "—"} /></Col>}
                <Col xs={12} md={5}><ReadOnlyField label="Purchase line value (unchanged)" value={`₹${money(line.sub_total ?? 0)}`} /></Col>
              </Row>
              <Row gutter={[16, 12]} style={{ marginTop: 12 }}>
                <Col xs={24} md={8}>{lbl("Category *")}{classPicker(pieceClass, setPieceClass, "category_id", "100%")}</Col>
                <Col xs={24} md={8}>{lbl("Subcategory *")}{classPicker(pieceClass, setPieceClass, "subcategory_id", "100%")}</Col>
                <Col xs={24} md={8}>{lbl("Section *")}{classPicker(pieceClass, setPieceClass, "section_id", "100%")}</Col>
                <Col xs={12} md={6}>{lbl("Tray No (optional)")}<Input maxLength={30} value={pieceTray} placeholder="e.g. T01" aria-label="Tray Number"
                  status={trayProblem(pieceTray) ? "error" : undefined} onChange={(e) => setPieceTray(e.target.value)} /></Col>
              </Row>
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
                This line was bought per piece, so no weight or purity is needed. Each piece becomes its own
                inventory item with a unique Tag Number, the Purchase Piece Price and the Sale Piece Price entered here. Tagging does not change the purchase value.
              </Typography.Paragraph>
            </Card>
          )}

          {/* Section 2 — Weight Details, per individual piece */}
          {!byPiece && mode === "tag" && <Card
            size="small"
            title={<span>Weight Details <Typography.Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>— per individual piece ({line.category?.name}{line.subcategory ? ` / ${line.subcategory.name}` : ""})</Typography.Text></span>}
            style={{ borderLeft: `3px solid ${BRAND.gold}` }}
          >
            <Table<ItemRow> rowKey="key" dataSource={rows} columns={cols} size="small" pagination={false} scroll={{ x: "max-content" }} />
            <Button style={{ marginTop: 10 }} icon={<PlusOutlined />} disabled={rows.length >= pending} onClick={addRow}>
              Add Piece ({rows.length}/{pending})
            </Button>
          </Card>}

          {/* Section 2 (Multi-tag) — one row of details for N pieces of the same weight */}
          {!byPiece && mode === "multi" && (
            <Card size="small" title={<span>Multi-tag <Typography.Text type="secondary" style={{ fontWeight: 400, fontSize: 12 }}>— the same details for every piece</Typography.Text></span>}
              style={{ borderLeft: `3px solid ${BRAND.gold}` }}>
              <Row gutter={[12, 10]}>
                <Col xs={12} md={8}>{lbl("Category *")}{classPicker(multiRow, (c) => setMultiRow((m) => ({ ...m, ...c })), "category_id", "100%")}</Col>
                <Col xs={12} md={8}>{lbl("Subcategory *")}{classPicker(multiRow, (c) => setMultiRow((m) => ({ ...m, ...c })), "subcategory_id", "100%")}</Col>
                <Col xs={12} md={8}>{lbl("Section *")}{classPicker(multiRow, (c) => setMultiRow((m) => ({ ...m, ...c })), "section_id", "100%")}</Col>
                <Col xs={12} md={4}>{lbl("Number of Pieces *")}
                  <InputNumber style={{ width: "100%" }} value={multiCount}
                    onChange={(v) => setMultiCount(typeof v === "number" && Number.isFinite(v) ? v : null)} /></Col>
                <Col xs={12} md={4}>{lbl("Weight per Piece (g) *")}
                  <InputNumber min={0} step={0.001} style={{ width: "100%" }} value={multiWeight}
                    onChange={(v) => setMultiWeight(typeof v === "number" && Number.isFinite(v) ? v : null)} /></Col>
                <Col xs={12} md={4}>{lbl("Tray No (optional)")}<Input maxLength={30} value={multiRow.tray_no} placeholder="e.g. T01" aria-label="Tray Number"
                  status={trayProblem(multiRow.tray_no) ? "error" : undefined} onChange={(e) => setMultiRow((m) => ({ ...m, tray_no: e.target.value }))} /></Col>
              </Row>
              <Typography.Text strong style={{ display: "block", margin: "12px 0 6px", fontSize: 12, color: "#64748b" }}>
                Purchase (per piece, from the purchase line; not editable)</Typography.Text>
              <Row gutter={[12, 10]}>
                <Col xs={8} md={4}><ReadOnlyField label="P.MC" value={money(multiPc?.mc ?? 0)} /></Col>
                <Col xs={8} md={3}><ReadOnlyField label="P.MC Type" value={multiPc?.mcType ?? "—"} /></Col>
                <Col xs={8} md={4}><ReadOnlyField label="Total P.MC" value={money(multiPc?.netMc ?? 0)} /></Col>
                <Col xs={8} md={3}><ReadOnlyField label="P.Wst" value={String(multiPc?.wastage ?? 0)} /></Col>
                <Col xs={8} md={3}><ReadOnlyField label="P.Wst Type" value={multiPc?.wastageType ?? "—"} /></Col>
                <Col xs={8} md={3}><ReadOnlyField label="P.Wst (g)" value={wt(multiPc?.wastageGrams ?? 0)} /></Col>
                {canViewCost && <Col xs={12} md={4}><ReadOnlyField label="Purchase Value (all)" value={multiCheck.ok ? sumValues(multiValues) : "—"} /></Col>}
              </Row>
              <Typography.Text strong style={{ display: "block", margin: "12px 0 6px", fontSize: 12, color: "#64748b" }}>Sale</Typography.Text>
              <Row gutter={[12, 10]}>
                <Col xs={12} md={4}>{lbl("Sale MC *")}{mInput("saleMc")}</Col>
                <Col xs={12} md={4}>{lbl("Sale MC Type")}
                  <Select style={{ width: "100%" }} value={multiRow.saleMcType} onChange={(v) => setMultiRow((m) => ({ ...m, saleMcType: v }))}
                    options={SALE_MC_TYPES.map((x) => ({ value: x, label: x }))} /></Col>
                <Col xs={12} md={4}>{lbl("Sale Wst")}{mInput("saleWst", 0.001)}</Col>
                <Col xs={12} md={4}>{lbl("Sale Wst Type")}
                  <Select style={{ width: "100%" }} value={multiRow.saleWstType} onChange={(v) => setMultiRow((m) => ({ ...m, saleWstType: v }))}
                    options={SALE_WASTAGE_TYPES.map((x) => ({ value: x, label: x }))} /></Col>
                <Col xs={12} md={4}><Tooltip title={SALE_RATE_HELP}>{lbl("Sale Value")}</Tooltip>{mInput("saleRate")}</Col>
              </Row>
              {!multiCheck.ok && multiWeight !== null && (
                <div role="alert" style={{ color: "#dc2626", fontSize: 12, marginTop: 8 }}>{multiCheck.message}</div>
              )}
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
                Each piece becomes its own inventory item with its own Tag Number. All pieces are saved together, or none is.
              </Typography.Paragraph>
            </Card>
          )}
        </>
      )}
      {line && pendingOp && (
        <Space size="large" wrap>
          <span>Purchased: <b style={{ color: C.total }}>{line.total_qty}</b></span>
          <span>Tagged: <b style={{ color: C.tagged }}>{line.tagged_qty}</b></span>
          <span>Pending: <b style={{ color: C.pending }}>{line.pending_qty}</b></span>
          <span style={{ color: "#94a3b8" }}>|</span>
          <span>{pendingOp.incompatible ? "Unreadable request" : pendingOp.conflict ? (pendingOp.conflict.source === "status_check" ? "Unsaved request" : "Rejected request") : "Unconfirmed request"}: <b>{describeOp(pendingOp)}</b></span>
        </Space>
      )}
    </Modal>
  );
}

/* -------- Add Product (receipt-based tagging) page -------- */
/** The one tagging screen. The source is a Purchase ID, an Order ID (?order= from the order: filled in and locked)
 *  or an Old Silver Receipt ID (opens that receipt's own retagging). */
export function ReceiptTaggingPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const lockedOrder = params.get("order");
  const { message } = App.useApp();
  const { user, can } = useAuth();
  // Tag printing (P5): the pieces tagged by the last confirmed tagging, offered for printing in
  // the shared Tag Print Preview (a new tab: this page and its loaded purchase stay as they are).
  const [lastTagged, setLastTagged] = useState<TagResult["created"] | null>(null);
  const askToPrint = useAskToPrint();
  /** New Tag Numbers exist now: ask at once whether to print them (the banner keeps the offer after "Not now"). */
  const offerPrint = (created: TagResult["created"]) => {
    setLastTagged(created);
    askToPrint(created, "/products/products/inventory/add");
  };
  const canTagPrint = can("tag_print:print", "tag_print:reprint");
  const tag = useTagItems();
  const [running, setRunning] = useState(false);
  const [searchText, setSearchText] = useState(lockedOrder ?? "");
  const [orderNo, setOrderNo] = useState<string | null>(lockedOrder);
  const orderQuery = useOrderByNumber(orderNo);
  const order = orderNo ? orderQuery.data ?? null : null;
  const refreshOrders = useInvalidateOrders();
  /** The order item now being filled from a recorded purchase, and that Purchase ID as typed. */
  const [purchaseFor, setPurchaseFor] = useState<number | null>(null);
  const [purchaseText, setPurchaseText] = useState("");
  const orderItem = order?.items.find((i) => i.id === purchaseFor) ?? null;
  const [receiptNo, setReceiptNo] = useState<string | null>(null);
  const { data: status, isLoading, isError, error, refetch } = useReceiptStatus(receiptNo);
  // The open line is looked up in the LATEST receipt data, so refreshed counts show at once.
  const [activeLineId, setActiveLineId] = useState<number | null>(null);
  const fullLine = status?.lines.find((l) => l.purchase_item_id === activeLineId) ?? null;
  // Tagging for an order item: never more pieces than the item still needs.
  const activeLine = fullLine && orderItem
    ? { ...fullLine, pending_qty: Math.min(fullLine.pending_qty, orderItem.qty - orderItem.reserved_qty) } : fullLine;
  const [openOrderItem, setOpenOrderItem] = useState<number | null>(null);
  const [activeMode, setActiveMode] = useState<TagMode>("tag");
  const setActiveLine = (l: ReceiptLine | null, mode: TagMode = "tag") => {
    setActiveMode(mode);
    setActiveLineId(l?.purchase_item_id ?? null);
  };

  // Unresolved operations of this user (from storage: they survive a page reload).
  const [pendingOps, setPendingOps] = useState<PendingTagOperation[]>([]);
  const reloadPending = useCallback(
    () => setPendingOps(user && OPS_STORE ? listPending(OPS_STORE, user.id) : []), [user]);
  useEffect(() => { reloadPending(); }, [reloadPending]);
  // An entry that cannot be attributed to a receipt line blocks all tagging in this tab.
  const unidentified = pendingOps.find((o) => o.incompatible?.reason === "unidentified") ?? null;
  // After a status check found nothing recorded for an incompatible entry (this page only).
  const [incompatibleAck, setIncompatibleAck] = useState<IncompatibleAck | null>(null);
  const pendingFor = (sourceNo: string | undefined, lineId: number | null) =>
    pendingOps.find((o) => o.receiptNo.toUpperCase() === sourceNo?.toUpperCase() && o.purchaseItemId === lineId) ?? null;
  const pendingForLine = (lineId: number | null) => pendingFor(status?.receipt_no, lineId);

  /** Load a source by its ID: an Order ID, an Old Silver Receipt ID or a Purchase ID. */
  const loadSource = (raw: string) => {
    const no = raw.trim();
    setSearchText(no);
    setPurchaseFor(null);
    setPurchaseText("");
    setActiveLineId(null);
    if (isOldSilverReceiptNo(no)) {
      findOldSilverReceipt(no)
        .then((id) => {
          if (id) navigate(`/sales/old-silver-process/receipts/${id}`);
          else message.error(`No Old Silver Receipt found for ${no}.`);
        })
        .catch((e) => message.error(errorMessage(e)));
      return;
    }
    const isOrder = isOrderNo(no);
    setOrderNo(isOrder ? no : null);
    setReceiptNo(isOrder ? null : no || null);
  };
  const loadPurchaseForOrder = (raw: string) => { setPurchaseText(raw); setActiveLineId(null); setReceiptNo(raw.trim() || null); };
  /** Read the source of an operation again: its order, or its purchase. */
  const refetchSource = async (sourceNo: string) => {
    if (orderNo && (isOrderNo(sourceNo) || purchaseFor)) {
      const o = await orderQuery.refetch();
      if (isOrderNo(sourceNo)) return o.isSuccess;
    }
    return (await refetch()).isSuccess;
  };

  /** After a confirmed-never-committed conflict: re-read the receipt from the server and,
   *  only if that succeeds, clear the rejected operation so a new one can start. */
  async function acknowledgeRejected(op: PendingTagOperation) {
    if (!user || !OPS_STORE) return;
    if (!(await refetchSource(op.receiptNo))) {
      message.error("The purchase could not be reloaded, so the counts cannot be confirmed yet. The rejected "
        + "request stays recorded; try again when the connection is back.", 8);
      return;
    }
    const ok = acknowledgeConflict(OPS_STORE, { userId: user.id, receiptNo: op.receiptNo, purchaseItemId: op.purchaseItemId }, op.key);
    reloadPending();
    if (ok) message.info("Counts confirmed from the server. Enter the new tagging — it gets a new request key.");
    else message.error("This request could not be cleared. It stays blocked.");
  }

  /** Read-only recovery: was the caller's own request under this key committed? */
  async function checkStatus(op: PendingTagOperation) {
    if (!OPS_STORE) return;
    const out = await resolveByStatus<TagResult>({
      store: OPS_STORE, op, fetchStatus: isOrderNo(op.receiptNo) ? fetchOrderTagStatus : fetchTagRequestStatus,
      refresh: () => refetchSource(op.receiptNo),
    });
    reloadPending();
    if (out.kind === "done") {
      afterTagging(out.result);
      message.success(`This tagging had been saved — nothing was tagged twice. Tags: ${out.result.created.map((c) => c.tag_number).join(", ")}`);
    } else if (out.kind === "not_recorded") {
      if (out.incompatibleAck) setIncompatibleAck(out.incompatibleAck);
      message.info(out.ackable || out.incompatibleAck
        ? "Nothing was saved under this request. Check the refreshed counts, then clear it to continue."
        : "Nothing was saved under this request, but that could not be recorded in this browser. The line stays blocked.", 8);
    } else {
      message.error("The status could not be checked (no connection, no permission to view inventory, or no "
        + "usable request key). The line stays blocked.", 8);
    }
  }

  async function acknowledgeUnreadable(ack: IncompatibleAck) {
    if (!(await refetchSource(orderNo && !purchaseFor ? orderNo : ""))) {
      message.error("The purchase could not be reloaded, so the counts cannot be confirmed yet. Try again.", 8);
      return;
    }
    const ok = OPS_STORE ? acknowledgeIncompatible(OPS_STORE, ack) : false;
    setIncompatibleAck(null);
    reloadPending();
    if (ok) message.info("Cleared. Enter the new tagging — it gets a new request key.");
    else message.error("The saved request changed or could not be cleared. It stays blocked; check its status again.");
  }

  /** After a confirmed tagging: offer the tags for printing; for an order, go back to it when it is complete. */
  function afterTagging(result: TagResult) {
    offerPrint(result.created);
    const o = result.order;
    if (!o) return;
    refreshOrders();
    if (o.order_status === "ready") {
      message.success(`Order ${o.order_no} is Ready to Deliver.`);
      navigate(`/products/orders/${o.order_id}`);
    } else if (o.reserved_qty >= o.qty) {
      setPurchaseFor(null);
      setReceiptNo(null);
    }
  }

  /** Run or retry one tagging operation; true when it is settled successfully. */
  async function runOperation(payload: TagPayload): Promise<boolean> {
    const sourceNo = String(payload.receipt_no ?? "");
    const forOrder = isOrderNo(sourceNo);
    if (!user || !sourceNo) return false;
    if (!OPS_STORE) { message.error(STORAGE_UNAVAILABLE, 8); return false; }
    if (unidentified) { message.error(UNIDENTIFIED_TEXT, 10); return false; }
    setRunning(true);
    const out = await runTagOperation<TagResult>({
      store: OPS_STORE,
      scope: { userId: user.id, receiptNo: sourceNo, purchaseItemId: Number(payload.purchase_item_id) },
      payload,
      newKey: newIdempotencyKey,
      send: (p, key) => (forOrder ? sendOrderTag(p, key) : tag.mutateAsync({ payload: p, key })),
      // Always re-read the source: a failed request may still have been committed.
      refresh: () => refetchSource(sourceNo),
    }).finally(() => setRunning(false));
    reloadPending();
    if (out.kind === "done") {
      afterTagging(out.result);
      const tags = out.result.created.map((c) => c.tag_number).join(", ");
      message.success(out.result.replayed || out.fromConflict
        ? `This tagging had already been saved — nothing was tagged twice. Tags: ${tags}`
        : `Tagged ${out.result.created.length} piece(s). Tags: ${tags}`);
      (out.result.warnings ?? []).forEach((w) => message.warning(w));
      return true;
    }
    if (out.kind === "blocked") {
      message.warning("An earlier tagging of this line is still unconfirmed. Retry it unchanged before starting a new one.");
      return false;
    }
    if (out.kind === "conflict") {
      if (out.safeToRestart) {
        message.warning("This request was rejected: its request key belongs to a different tagging. Nothing was "
          + "tagged by it. Check the refreshed counts, then acknowledge to start a new tagging.", 8);
      } else {
        message.error("The server could not establish what happened to this tagging, so this line stays "
          + "blocked in this tab. Retry later, or ask an administrator to check the purchase.", 10);
      }
      return false;
    }
    if (out.kind === "unpersisted") {
      message.error(STORAGE_UNAVAILABLE, 8);
      return false;
    }
    if (out.kind === "rejected") {
      // GM-012: an overweight refusal is acknowledged in the Failed dialog (the counts
      // were already refreshed by runTagOperation).
      const failed = failedDialogMessage(out.error);
      if (failed && showFailed(failed)) return false;
      const status403 = (out.error as { response?: { status?: number } } | null)?.response?.status === 403;
      message.error(status403
        ? "You do not have permission to tag inventory. Nothing was tagged. Ask an administrator for the 'Add inventory / products' permission."
        : errorMessage(out.error), status403 ? 8 : undefined);
      return false;
    }
    if (out.forbidden) {
      message.error("You do not currently have permission to tag. This earlier tagging stays unconfirmed — it may "
        + "already be saved. Retry it once your permission is restored, or use Check status.", 10);
      return false;
    }
    message.warning(out.refreshed
      ? "The server did not confirm this tagging; it may already be saved. The purchase counts were refreshed. Retry the same tagging to confirm it — nothing will be tagged twice."
      : "The result could not be confirmed and the purchase could not be refreshed. Retry the same tagging when the connection is back — nothing will be tagged twice.",
    8);
    return false;
  }

  /** Open the line (or order item) of an unconfirmed operation. */
  const openPending = (op: PendingTagOperation) => {
    if (lockedOrder && op.receiptNo.toUpperCase() !== lockedOrder.toUpperCase()) { message.info("Open the Tagging screen from the menu to resolve this one."); return; }
    loadSource(op.receiptNo);
    if (isOrderNo(op.receiptNo)) setOpenOrderItem(op.purchaseItemId);
    else setActiveLineId(op.purchaseItemId);
  };

  const catCol = {
    title: "Category / Subcategory", width: 220, fixed: "left" as const,
    render: (_v: unknown, r: ReceiptLine) => (
      <div><div style={{ fontWeight: 600 }}>{r.category?.name ?? "—"}</div>{r.subcategory && <div style={{ fontSize: 12, color: "#94a3b8" }}>{r.subcategory.name}</div>}</div>
    ),
  };
  const grpTitle = (t: string, color: string) => <span style={{ color, fontWeight: 700 }}>{t}</span>;
  // Piece lines carry no weight: show "—" rather than a gram figure of 0.
  const g = (r: ReceiptLine, v: string) => (r.transaction_type === "piece" ? "—" : wt(v));

  const columns = [
    catCol,
    {
      title: "Txn Type", width: 90,
      render: (_v: unknown, r: ReceiptLine) => r.transaction_type === "piece"
        ? <Tag color="blue" style={{ margin: 0 }}>Piece</Tag>
        : r.transaction_type === "gm" ? <Tag style={{ margin: 0 }}>gm</Tag> : <Tag style={{ margin: 0 }}>Legacy</Tag>,
    },
    {
      title: grpTitle("Total Purchased", C.total),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: C.total }}>{r.total_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.total }}>{g(r, r.total_g_wt)}</span> },
        { title: "Piece Rate", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => (r.transaction_type === "piece" ? money(r.piece_rate) : "—") },
        { title: "Line Value", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => money(r.sub_total ?? 0) },
        { title: "Wst", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => g(r, r.wst) },
        { title: "MC", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => money(r.mc) },
        { title: "Stone Cost", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => money(r.stone_cost) },
      ],
    },
    {
      title: grpTitle("Tagged", C.tagged),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: C.tagged }}>{r.tagged_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.tagged }}>{g(r, r.tagged_g_wt)}</span> },
      ],
    },
    {
      title: grpTitle("Pending", C.pending),
      children: [
        { title: "Qty", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <b style={{ color: r.pending_qty > 0 ? C.pending : "#94a3b8" }}>{r.pending_qty}</b> },
        { title: "G.Wt", align: "right" as const, render: (_v: unknown, r: ReceiptLine) => <span style={{ color: C.pending }}>{g(r, r.pending_g_wt)}</span> },
      ],
    },
    {
      title: "Action", fixed: "right" as const, width: 110,
      render: (_v: unknown, r: ReceiptLine) => pendingForLine(r.purchase_item_id)
        // An unconfirmed operation can always be resolved, even if nothing is pending now.
        ? <Button size="small" danger icon={<RedoOutlined />} onClick={() => setActiveLine(r)}>Resolve</Button>
        // Phase 3, item 11: Tag (one row per piece) or Multi-tag (N pieces of the same details).
        : <Dropdown trigger={["click"]} disabled={r.pending_qty <= 0 || !OPS_STORE || Boolean(unidentified)}
            menu={{
              items: [
                { key: "tag", label: "Tag" },
                { key: "multi", label: "Multi-tag" },
              ],
              onClick: ({ key, domEvent }) => { domEvent.stopPropagation(); setActiveLine(r, key as TagMode); },
            }}>
            <Button size="small" type="primary" ghost icon={<TagsOutlined />} disabled={r.pending_qty <= 0 || !OPS_STORE || Boolean(unidentified)}
              onClick={(e) => e.stopPropagation()}>Tag <DownOutlined /></Button>
          </Dropdown>,
    },
  ];

  return (
    <div>
      <Space wrap style={{ marginBottom: 12, justifyContent: "space-between", width: "100%" }}>
        <div>
          <Typography.Text type="secondary">Products / Products / Add</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{order ? `Tag Product — Order ${order.order_no}` : "Add Product — Tag from Purchase or Order"}</Typography.Title>
        </div>
        <Space>
          {order && <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/products/orders/${order.id}`)}>Back to Order</Button>}
          <Button icon={<EyeOutlined />} onClick={() => navigate("/products/products/inventory")}>View Inventory</Button>
        </Space>
      </Space>

      <Card size="small" style={{ marginBottom: 14 }}>
        <Row gutter={[16, 12]} align="middle">
          <Col xs={24} md={10}>
            <label style={{ fontSize: 12, color: "#475569" }}>Purchase / Receipt / Order ID *</label>
            {/* Phase 3, item 8: suggests posted purchases with pieces still to tag; picking one loads it. */}
            <Space.Compact style={{ width: "100%" }}>
              <TypeAheadInput value={searchText} onChange={setSearchText} onPick={loadSource} disabled={Boolean(lockedOrder)}
                placeholder="Purchase ID, Old Silver Receipt ID or Order ID (e.g. Y2627AMA0001, OS2627-0001, O2627-00001)"
                queryKey={["taggable-source"]} fetchSuggestions={suggestSources} />
              <Button type="primary" icon={<SearchOutlined />} disabled={Boolean(lockedOrder)} onClick={() => loadSource(searchText)}>Load</Button>
            </Space.Compact>
          </Col>
          {status && !order && (
            <Col xs={24} md={14}>
              <Space size="large" wrap>
                <span>Dealer: <b>{status.dealer?.name ?? "—"}</b></span>
                <span>Invoice No: <b>{status.invoice_no || "—"}</b></span>
                <span>Type: <b>{status.product_type?.label ?? "—"}</b></span>
                <span>Date: <b>{status.transaction_date ? dayjs(status.transaction_date).format("DD-MM-YYYY") : "—"}</b></span>
              </Space>
            </Col>
          )}
        </Row>
      </Card>

      {canTagPrint && lastTagged && lastTagged.length > 0 && (
        <Alert type="success" showIcon closable onClose={() => setLastTagged(null)} style={{ marginBottom: 14 }}
          message={`Tagged ${lastTagged.length} piece(s): ${lastTagged.map((c) => c.tag_number).join(", ")}`}
          action={<Button size="small" type="primary" icon={<PrinterOutlined />}
            onClick={() => askToPrint(lastTagged, "/products/products/inventory/add")}>Print Tags ({lastTagged.length})</Button>} />
      )}
      {!OPS_STORE && <Alert type="error" showIcon style={{ marginBottom: 14 }} message={STORAGE_UNAVAILABLE} />}
      {unidentified && <Alert type="error" showIcon style={{ marginBottom: 14 }} message={UNIDENTIFIED_TEXT} />}

      {pendingOps.length > 0 && (
        <Alert type="warning" showIcon style={{ marginBottom: 14 }}
          message="Unconfirmed tagging — retry before tagging more"
          description={
            <div>
              <div style={{ marginBottom: 6 }}>
                The result of {pendingOps.length === 1 ? "this request was" : "these requests were"} not confirmed
                (for example, the connection dropped). Retrying is safe: anything already saved is returned, never tagged twice.
              </div>
              {pendingOps.map((op) => (
                <div key={op.key} style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginTop: 4 }}>
                  <span>{op.receiptNo ? <>{isOrderNo(op.receiptNo) ? "Order ID" : "Purchase ID"} <b>{op.receiptNo}</b> · </> : null}{describeOp(op)}{op.createdAt ? ` · sent ${dayjs(op.createdAt).format("DD-MM-YYYY HH:mm")}` : ""}{op.conflict ? " · not saved — check and acknowledge" : op.incompatible ? " · cannot be read — check its status" : ""}</span>
                  {op.receiptNo && op.purchaseItemId >= 0 && (
                    <Button size="small" icon={<RedoOutlined />} onClick={() => openPending(op)}>Open</Button>
                  )}
                </div>
              ))}
            </div>
          } />
      )}

      {orderNo && orderQuery.isError && <Card size="small"><Empty description={errorMessage(orderQuery.error, "No order found for that Order ID")} /></Card>}
      {order && (
        <OrderTagging order={order} blocked={!OPS_STORE || Boolean(unidentified)} pendingFor={(itemId) => pendingFor(order.order_no, itemId)}
          openItemId={openOrderItem} onOpenItem={setOpenOrderItem} purchaseItemId={purchaseFor}
          onFromPurchase={(itemId) => { setPurchaseFor(itemId); setPurchaseText(""); setReceiptNo(null); }}
          onRun={runOperation} recovery={{ running, onAcknowledge: acknowledgeRejected, onCheckStatus: checkStatus, incompatibleAck,
            onAcknowledgeIncompatible: acknowledgeUnreadable }} />
      )}
      {order && orderItem && (
        <Card size="small" style={{ marginBottom: 14 }} title={`From a recorded purchase, for: ${itemText(orderItem)}`}
          extra={<Button size="small" onClick={() => { setPurchaseFor(null); setReceiptNo(null); }}>Close</Button>}>
          <Space.Compact style={{ width: "100%", maxWidth: 520 }}>
            <TypeAheadInput value={purchaseText} onChange={setPurchaseText} onPick={loadPurchaseForOrder} placeholder="Purchase ID"
              queryKey={["taggable-purchase"]} fetchSuggestions={suggestTaggablePurchases} />
            <Button type="primary" icon={<SearchOutlined />} onClick={() => loadPurchaseForOrder(purchaseText)}>Load</Button>
          </Space.Compact>
          <div style={{ fontSize: 12, color: "#64748b", marginTop: 6 }}>
            Up to {orderItem.qty - orderItem.reserved_qty} piece(s) are reserved for this order. They keep the Purchase ID, the dealer and the purchase
            cost; no second payment is recorded. Tag any extra pieces of the purchase normally.
          </div>
        </Card>
      )}

      {isError && (
        <Card size="small"><Empty description={errorMessage(error, "No purchase found for that Purchase ID")} /></Card>
      )}

      {status && (
        <>
          <div style={{ marginBottom: 14 }}><StatusSummary s={status} /></div>
          <Card size="small" title="Purchase Details — click a Category/Subcategory row (or Tag) to enter individual pieces">
            <Table<ReceiptLine>
              rowKey="purchase_item_id"
              loading={isLoading}
              dataSource={status.lines}
              columns={columns}
              size="small"
              pagination={false}
              scroll={{ x: "max-content" }}
              onRow={(r) => {
                const open = Boolean(OPS_STORE) && (Boolean(pendingForLine(r.purchase_item_id)) || (r.pending_qty > 0 && !unidentified));
                return { onClick: () => open && setActiveLine(r), style: { cursor: open ? "pointer" : "default" } };
              }}
            />
          </Card>
        </>
      )}

      {!status && !isError && !isLoading && !orderNo && (
        <Card size="small"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Enter a Purchase ID or an Order ID to start tagging." /></Card>
      )}

      {status && (
        <TagModal line={activeLine} mode={activeMode} status={status} pendingOp={pendingForLine(activeLineId)}
          running={running} onRun={(p) => runOperation(orderItem && !pendingForLine(activeLineId) ? { ...p, order_item_id: orderItem.id } : p)} onAcknowledge={acknowledgeRejected}
          onCheckStatus={checkStatus}
          incompatibleAck={incompatibleAck && pendingForLine(activeLineId)?.incompatible?.storageKey === incompatibleAck.storageKey ? incompatibleAck : null}
          onAcknowledgeIncompatible={acknowledgeUnreadable}
          onClose={() => setActiveLine(null)} />
      )}
    </div>
  );
}
