import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Alert, App, Button, Card, Checkbox, Col, Descriptions, Drawer, Empty, Input, InputNumber, Result, Row, Segmented, Select, Space,
  Steps, Table, Tag, Tooltip, Typography,
} from "antd";
import {
  ArrowLeftOutlined, CheckCircleFilled, CloseCircleFilled, DeleteOutlined, PrinterOutlined, ScanOutlined, UnorderedListOutlined,
} from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { formatMg, formatPaise, mg } from "@/features/dealerTransactions/settlementRules";
import { newIdempotencyKey } from "@/features/inventory/api";
import {
  fetchLot, fetchPiece, previewReturns, useAmendReturn, useCreateReturns, useReturn,
  type Batch, type DealerBlockIn, type ItemIn, type Lot, type LotLine, type Piece, type ReturnBlock, type ReturnDetail,
} from "./api";
import { isSettled, openPrint } from "./PurchaseReturnListPage";
import {
  BASIS_LABELS, METHOD_LABELS, blockFigures, untaggedProblem, type Basis, type ItemFigures, type Method,
} from "./returnRules";

const money = (v: string | number) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wt = (v: string | number) => Number(v).toFixed(3);
const d = (v: string | null | undefined) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const L = ({ children }: { children: React.ReactNode }) => <div style={{ fontSize: 12, color: "#64748b", margin: "6px 0 4px" }}>{children}</div>;

/** One item on the screen: a tagged piece, or untagged goods of a purchase line. */
interface Entry {
  key: string;
  kind: "tagged" | "untagged";
  dealerId: number;
  dealerName: string;
  shortCode: string;
  receiptNo: string;
  lineNo: number;
  label: string;             // Tag Number, or "Line n (untagged)"
  category: string;
  productId?: number;
  lineId: number;
  qty: number;
  gross: string;             // untagged: entered grams ("" on a piece line)
  figures: ItemFigures;      // untagged: estimated in proportion (the review step shows the server's figures)
  estimated: boolean;
  line?: LotLine;            // untagged: the line, for its limits
}
interface BlockState { method: Method; basis: Basis | null; amount: string; amountReason: string; remark: string }
interface Scan { tag: string; ok: boolean; message: string }

const NEW_BLOCK: BlockState = { method: "pure", basis: null, amount: "", amountReason: "", remark: "" };

function pieceEntry(p: Piece): Entry {
  return {
    key: `t${p.product_id}`, kind: "tagged", dealerId: p.dealer_id ?? 0, dealerName: p.dealer_name, shortCode: p.short_code,
    receiptNo: p.receipt_no, lineNo: p.line_no, label: p.tag_number, category: [p.category, p.subcategory].filter(Boolean).join(" / "),
    productId: p.product_id, lineId: p.purchase_item_id, qty: 1, gross: p.gross_wt, estimated: false,
    figures: { weighted: p.weighted, gross_wt: p.gross_wt, pure_wt: p.pure_wt, mc_amount: p.mc_amount, purchase_value: p.purchase_value },
  };
}

/** Untagged goods: weights, MC and value in proportion to the line (an estimate; the server decides). */
function untaggedFigures(line: LotLine, qty: number, gross: string): ItemFigures {
  if (!line.weighted) {
    const pv = line.pcs ? (Number(line.sub_total) * qty) / line.pcs : 0;
    return { weighted: false, gross_wt: "0", pure_wt: "0", mc_amount: "0", purchase_value: pv.toFixed(2) };
  }
  const g = Number(gross || 0);
  const lg = Number(line.gross_wt) || 1;
  return {
    weighted: true, gross_wt: g.toFixed(3), pure_wt: ((Number(line.pure_wt) * g) / lg).toFixed(3),
    mc_amount: ((Number(line.mc_amount) * g) / lg).toFixed(2), purchase_value: ((Number(line.sub_total) * g) / lg).toFixed(2),
  };
}

function lineEntry(lot: Lot, line: LotLine, qty: number, gross: string): Entry {
  return {
    key: `u${line.purchase_item_id}`, kind: "untagged", dealerId: lot.dealer_id ?? 0, dealerName: lot.dealer_name,
    shortCode: lot.short_code, receiptNo: lot.receipt_no, lineNo: line.line_no, label: `Line ${line.line_no} (untagged)`,
    category: [line.category, line.subcategory].filter(Boolean).join(" / "), lineId: line.purchase_item_id, qty,
    gross: line.weighted ? gross : "", estimated: true, line, figures: untaggedFigures(line, qty, gross),
  };
}

function itemIn(e: Entry): ItemIn {
  if (e.kind === "tagged") return { product_id: e.productId! };
  return e.line?.weighted || mg(e.gross) ? { purchase_item_id: e.lineId, qty: e.qty, gross_wt: e.gross } : { purchase_item_id: e.lineId, qty: e.qty };
}

/** /purchase-returns/add and /purchase-returns/:id/edit. */
export function PurchaseReturnFormPage() {
  const { id } = useParams();
  const returnId = id ? Number(id) : undefined;
  const { data: ret, isLoading } = useReturn(returnId);
  if (returnId && isLoading) return <Card loading />;
  if (returnId && !ret) return <Empty description="Purchase Return not found" />;
  if (ret && (ret.status !== "active")) return <Alert type="warning" showIcon message={`Purchase Return ${ret.return_no} is cancelled and cannot be edited.`} />;
  if (ret && isSettled(ret)) return <RemarkOnlyEdit ret={ret} />;
  return <ReturnForm key={ret ? `${ret.id}-${ret.version}` : "new"} ret={ret} />;
}

function ReturnForm({ ret }: { ret?: ReturnDetail }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { message } = App.useApp();
  const isEdit = Boolean(ret);
  const [step, setStep] = useState(0);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [blocks, setBlocks] = useState<Record<number, BlockState>>(() => (ret ? {
    [ret.dealer_id]: {
      method: ret.method, basis: ret.metal_basis, amount: ret.settle_amount !== ret.default_amount ? ret.settle_amount : "",
      amountReason: ret.amount_reason, remark: ret.remark,
    },
  } : {}));
  const [scans, setScans] = useState<Scan[]>([]);
  const [tag, setTag] = useState("");
  const [scanning, setScanning] = useState(false);
  const [receipt, setReceipt] = useState("");
  const [lot, setLot] = useState<Lot | null>(null);
  const [lotLoading, setLotLoading] = useState(false);
  const [preview, setPreview] = useState<ReturnBlock[] | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [reason, setReason] = useState("");
  const [done, setDone] = useState<Batch | null>(null);
  const keyRef = useRef(newIdempotencyKey());
  const create = useCreateReturns();
  const amend = useAmendReturn(ret?.id ?? 0);
  const [loadingEdit, setLoadingEdit] = useState(isEdit);

  // Edit: the current items; untagged ones with their line's limits (this return's own goods count as available).
  useEffect(() => {
    if (!ret) return;
    let live = true;
    (async () => {
      const receipts = [...new Set(ret.items.filter((i) => i.kind === "untagged").map((i) => String(i.snapshot.receipt_no)))];
      const lots = await Promise.all(receipts.map((r) => fetchLot(r, ret.id).catch(() => null)));
      const lines = new Map<number, [Lot, LotLine]>();
      lots.forEach((l) => l?.lines.forEach((ln) => lines.set(ln.purchase_item_id, [l, ln])));
      const out: Entry[] = ret.items.map((it) => {
        const s = it.snapshot;
        if (it.kind === "untagged" && lines.has(it.purchase_item_id)) {
          const [l, ln] = lines.get(it.purchase_item_id)!;
          return { ...lineEntry(l, ln, it.qty, it.weighted ? it.gross_wt : ""), estimated: false,
            figures: { weighted: it.weighted, gross_wt: it.gross_wt, pure_wt: it.pure_wt, mc_amount: it.mc_amount, purchase_value: it.purchase_value } };
        }
        return {
          key: it.kind === "tagged" ? `t${it.product_id}` : `u${it.purchase_item_id}`, kind: it.kind, dealerId: ret.dealer_id,
          dealerName: ret.dealer_name, shortCode: ret.short_code, receiptNo: String(s.receipt_no ?? ""), lineNo: Number(s.line_no ?? 0),
          label: it.kind === "tagged" ? String(s.tag_number ?? "") : `Line ${s.line_no} (untagged)`,
          category: [s.category, s.subcategory].filter(Boolean).join(" / "), productId: it.product_id ?? undefined,
          lineId: it.purchase_item_id, qty: it.qty, gross: it.weighted ? it.gross_wt : "", estimated: false,
          figures: { weighted: it.weighted, gross_wt: it.gross_wt, pure_wt: it.pure_wt, mc_amount: it.mc_amount, purchase_value: it.purchase_value },
        };
      });
      if (live) { setEntries(out); setLoadingEdit(false); }
    })();
    return () => { live = false; };
  }, [ret]);

  const dealers = useMemo(() => {
    const out = new Map<number, { id: number; name: string; code: string; items: Entry[] }>();
    for (const e of entries) {
      if (!out.has(e.dealerId)) out.set(e.dealerId, { id: e.dealerId, name: e.dealerName, code: e.shortCode, items: [] });
      out.get(e.dealerId)!.items.push(e);
    }
    return [...out.values()];
  }, [entries]);
  const blockOf = (dealerId: number) => blocks[dealerId] ?? NEW_BLOCK;
  const setBlock = (dealerId: number, patch: Partial<BlockState>) =>
    setBlocks((b) => ({ ...b, [dealerId]: { ...(b[dealerId] ?? NEW_BLOCK), ...patch } }));
  const figures = (dealerId: number, items: Entry[]) => {
    const b = blockOf(dealerId);
    return blockFigures(items.map((e) => e.figures), b.method, b.basis, b.amount, b.amountReason);
  };
  const entryProblem = (e: Entry) => (e.kind === "untagged" && e.line ? untaggedProblem(e.line, e.qty, e.gross) : null);
  const problems = dealers.flatMap((g) => {
    const f = figures(g.id, g.items);
    return [f.problem, f.amountProblem, ...g.items.map(entryProblem)].filter(Boolean).map((p) => `${g.name}: ${p}`);
  });

  function addEntry(e: Entry): string | null {
    if (!e.dealerId) return "it has no dealer";
    if (ret && e.dealerId !== ret.dealer_id) return `it was bought from ${e.dealerName}; this return is to ${ret.dealer_name}`;
    if (entries.some((x) => x.key === e.key)) return "it is already on this return";
    setEntries((xs) => [...xs, e]);
    return null;
  }

  async function scan() {
    const t = tag.trim();
    if (!t) return;
    setScanning(true);
    try {
      const p = await fetchPiece(t);
      const refused = addEntry(pieceEntry(p));
      setScans((s) => [{ tag: p.tag_number, ok: !refused, message: refused ? `Not added: ${refused}.` : `${p.dealer_name} · ${p.receipt_no} · ${wt(p.gross_wt)} g` }, ...s]);
    } catch (e) {
      setScans((s) => [{ tag: t, ok: false, message: errorMessage(e) }, ...s]);
    } finally {
      setScanning(false);
      setTag("");
    }
  }

  async function openLot() {
    if (!receipt.trim()) return;
    setLotLoading(true);
    try { setLot(await fetchLot(receipt.trim(), ret?.id)); } catch (e) { message.error(errorMessage(e)); } finally { setLotLoading(false); }
  }

  function payload(): DealerBlockIn[] {
    return dealers.map((g) => {
      const b = blockOf(g.id);
      const metalOnly = b.method === "gross" || b.method === "pure";
      return {
        dealer_id: g.id, method: b.method, metal_basis: b.method === "metal_value" ? b.basis : null,
        settle_amount: metalOnly || !b.amount.trim() ? null : b.amount.trim(),
        amount_reason: metalOnly ? "" : b.amountReason.trim(), remark: b.remark.trim(), items: g.items.map(itemIn),
      };
    });
  }

  async function next() {
    if (!entries.length) { message.error("Scan a tag or add goods from a Purchase ID first."); return; }
    if (problems.length) { message.error(problems[0]); return; }
    setPreviewing(true);
    try {
      setPreview(await previewReturns(payload(), ret?.id));
      setStep(1);
    } catch (e) { message.error(errorMessage(e)); } finally { setPreviewing(false); }
  }

  async function submit() {
    if (reason.trim().length < 5) { message.error(isEdit ? "Enter the reason for the change (min 5 characters)." : "Enter the reason for the return (min 5 characters)."); return; }
    try {
      if (ret) {
        const [b] = payload();
        await amend.mutateAsync({
          version: ret.version, reason: reason.trim(), method: b.method, metal_basis: b.metal_basis,
          settle_amount: b.settle_amount, amount_reason: b.amount_reason, remark: b.remark, items: b.items,
        });
        message.success(`Purchase Return ${ret.return_no} saved (version ${ret.version + 1})`);
        navigate(`/purchase-returns/${ret.id}`);
        return;
      }
      const out = await create.mutateAsync({ payload: { reason: reason.trim(), dealers: payload() }, key: keyRef.current });
      message.success(out.replayed ? "Already saved: showing the saved returns." : `${out.returns.length} return note(s) saved`);
      setDone(out);
      setStep(2);
    } catch (e) { message.error(errorMessage(e)); }
  }

  function reset() {
    setEntries([]); setBlocks({}); setScans([]); setPreview(null); setReason(""); setStep(0); setDone(null);
    keyRef.current = newIdempotencyKey();
  }

  if (!can(isEdit ? "purchase_return:update" : "purchase_return:create")) {
    return <Alert type="warning" showIcon message="You do not have permission to do this." />;
  }
  if (loadingEdit) return <Card loading />;

  return (
    <div>
      <div style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "end" }}>
        <div>
          <Typography.Text type="secondary">Dealer / Purchase Return</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>{ret ? `Edit Purchase Return ${ret.return_no}` : "Add Purchase Return"}</Typography.Title>
        </div>
        <Button icon={<UnorderedListOutlined />} onClick={() => navigate("/purchase-returns")}>Back to list</Button>
      </div>
      <Steps size="small" current={step} style={{ marginBottom: 16 }} items={[{ title: "Items and settlement" }, { title: "Review" }, { title: "Done" }]} />

      {step === 0 && <>
        <Row gutter={12}>
          <Col xs={24} lg={12}>
            <Card size="small" title={<Space><ScanOutlined />Product Return</Space>} style={{ marginBottom: 12 }}>
              <Space.Compact style={{ width: "100%" }}>
                <Input autoFocus placeholder="Scan or type a Tag Number, then Enter" value={tag} onChange={(e) => setTag(e.target.value)} onPressEnter={scan} />
                <Button type="primary" loading={scanning} onClick={scan}>Add</Button>
              </Space.Compact>
              {scans.length > 0 && (
                <div style={{ maxHeight: 180, overflowY: "auto", marginTop: 8 }}>
                  {scans.map((s, i) => (
                    <div key={i} style={{ display: "flex", gap: 8, padding: "2px 0", fontSize: 13 }}>
                      {s.ok ? <CheckCircleFilled style={{ color: "#16a34a" }} /> : <CloseCircleFilled style={{ color: "#dc2626" }} />}
                      <b>{s.tag}</b><span style={{ color: s.ok ? "#475569" : "#dc2626" }}>{s.message}</span>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </Col>
          <Col xs={24} lg={12}>
            <Card size="small" title="Purchase ID Return" style={{ marginBottom: 12 }}>
              <Space.Compact style={{ width: "100%" }}>
                <Input placeholder="Purchase ID (current or earlier number)" value={receipt} onChange={(e) => setReceipt(e.target.value)} onPressEnter={openLot} />
                <Button type="primary" loading={lotLoading} onClick={openLot}>Open</Button>
              </Space.Compact>
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
                Return the Entire Purchase or a Partial Purchase Return: tagged pieces in stock and / or untagged goods (pieces
                and weight not yet tagged). Untagged goods are recorded against the purchase line and can never be tagged afterwards.
              </Typography.Paragraph>
            </Card>
          </Col>
        </Row>

        {dealers.length === 0 && <Card><Empty description="No items yet: scan a tag or open a Purchase ID." /></Card>}
        {dealers.map((g) => {
          const b = blockOf(g.id);
          const f = figures(g.id, g.items);
          const metalOnly = b.method === "gross" || b.method === "pure";
          return (
            <Card key={g.id} size="small" style={{ marginBottom: 12 }}
              title={<Space><span>{g.name}</span><Tag>{g.code}</Tag><Typography.Text type="secondary">{g.items.length} item(s)</Typography.Text></Space>}>
              <Table<Entry> size="small" rowKey="key" pagination={false} dataSource={g.items} scroll={{ x: true }}
                columns={[
                  { title: "", width: 30, render: (_v, e) => (entryProblem(e) ? <Tooltip title={entryProblem(e)}><CloseCircleFilled style={{ color: "#dc2626" }} /></Tooltip> : <CheckCircleFilled style={{ color: "#16a34a" }} />) },
                  { title: "Tag / Purchase ID", render: (_v, e) => <div><b>{e.label}</b><div style={{ color: "#94a3b8", fontSize: 12 }}>{e.receiptNo} · line {e.lineNo}</div></div> },
                  { title: "Category", dataIndex: "category" },
                  {
                    title: "Pcs", width: 90, render: (_v, e) => (e.kind === "untagged"
                      ? <InputNumber size="small" min={1} precision={0} value={e.qty} onChange={(v) => updateUntagged(e, Number(v ?? 0), e.gross)} />
                      : 1),
                  },
                  {
                    title: "Gross (g)", width: 120, align: "right", render: (_v, e) => (e.kind === "untagged" && e.line?.weighted
                      ? <Input size="small" value={e.gross} onChange={(ev) => updateUntagged(e, e.qty, ev.target.value)} status={entryProblem(e) ? "error" : undefined} />
                      : e.figures.weighted ? wt(e.figures.gross_wt) : "—"),
                  },
                  { title: "Pure (g)", align: "right", render: (_v, e) => (e.figures.weighted ? `${e.estimated ? "≈ " : ""}${wt(e.figures.pure_wt)}` : "—") },
                  { title: "MC", align: "right", render: (_v, e) => (e.figures.weighted ? `${e.estimated ? "≈ " : ""}${money(e.figures.mc_amount)}` : "—") },
                  { title: "Purchase Value", align: "right", render: (_v, e) => (e.figures.purchase_value == null ? <Tag color="warning">Not known</Tag> : `${e.estimated ? "≈ " : ""}${money(e.figures.purchase_value)}`) },
                  { title: "Metal", align: "right", render: (_v, e) => { const i = g.items.indexOf(e); return f.metals[i] ? `${formatMg(f.metals[i])} g` : "—"; } },
                  { title: "Amount", align: "right", render: (_v, e) => { const i = g.items.indexOf(e); return f.shares[i] ? `₹${money(formatPaise(f.shares[i]))}` : "—"; } },
                  { title: "", width: 40, render: (_v, e) => <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => setEntries((xs) => xs.filter((x) => x.key !== e.key))} /> },
                ]} />
              <Row gutter={12} style={{ marginTop: 8 }}>
                <Col xs={24} md={6}>
                  <L>Settlement method</L>
                  <Select style={{ width: "100%" }} value={b.method} onChange={(v) => setBlock(g.id, { method: v, basis: v === "metal_value" ? b.basis ?? "pure" : null })}
                    options={Object.entries(METHOD_LABELS).map(([value, label]) => ({ value, label }))} />
                </Col>
                {b.method === "metal_value" && (
                  <Col xs={24} md={5}>
                    <L>Metal basis</L>
                    <Select style={{ width: "100%" }} value={b.basis ?? undefined} placeholder="Choose" onChange={(v) => setBlock(g.id, { basis: v })}
                      options={Object.entries(BASIS_LABELS).map(([value, label]) => ({ value, label }))} />
                  </Col>
                )}
                {!metalOnly && (
                  <Col xs={24} md={5}>
                    <L>Agreed amount (default ₹{money(formatPaise(f.defaultAmount))})</L>
                    <Input prefix="₹" placeholder={formatPaise(f.defaultAmount)} value={b.amount} onChange={(e) => setBlock(g.id, { amount: e.target.value })} />
                  </Col>
                )}
                {!metalOnly && f.needsReason && (
                  <Col xs={24} md={8}>
                    <L>Reason the amount differs (required)</L>
                    <Input value={b.amountReason} maxLength={255} onChange={(e) => setBlock(g.id, { amountReason: e.target.value })} />
                  </Col>
                )}
                <Col xs={24} md={metalOnly ? 18 : 24}>
                  <L>Remark (printed on the note)</L>
                  <Input value={b.remark} maxLength={500} onChange={(e) => setBlock(g.id, { remark: e.target.value })} />
                </Col>
              </Row>
              <Space wrap size={16} style={{ marginTop: 8 }}>
                <span>Metal debited: <b>{formatMg(f.metal)} g</b></span>
                <span>Amount debited: <b>₹{money(formatPaise(f.settleAmount))}</b></span>
                {entries.some((e) => e.dealerId === g.id && e.estimated) && <Typography.Text type="secondary">≈ untagged figures are estimates; Review shows the exact ones.</Typography.Text>}
              </Space>
              {(f.problem || f.amountProblem) && <Alert style={{ marginTop: 8 }} type="error" showIcon message={f.problem ?? f.amountProblem} />}
            </Card>
          );
        })}

        <Space>
          <Button type="primary" loading={previewing} disabled={!entries.length} onClick={next}>Next: Review</Button>
          {!isEdit && <Button onClick={reset}>Reset</Button>}
          {isEdit && <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(`/purchase-returns/${ret!.id}`)}>Cancel edit</Button>}
        </Space>
      </>}

      {step === 1 && preview && <>
        {preview.map((b) => <BlockReview key={b.dealer_id} b={b} />)}
        <Card size="small" style={{ marginBottom: 12 }}>
          <L>{isEdit ? "Reason for the change (required)" : "Reason for the return (required)"}</L>
          <Input.TextArea rows={2} maxLength={255} value={reason} onChange={(e) => setReason(e.target.value)} />
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "6px 0 0" }}>
            {isEdit
              ? `The current ledger entries are reversed and the new ones posted (version ${(ret?.version ?? 0) + 1}). Pieces removed go back into stock.`
              : `Return Date: today (${dayjs().format("DD-MM-YYYY")}). One return note is created per dealer, all together or none.`}
          </Typography.Paragraph>
        </Card>
        <Space>
          <Button onClick={() => setStep(0)} icon={<ArrowLeftOutlined />}>Back</Button>
          <Button type="primary" loading={create.isPending || amend.isPending} onClick={submit}>{isEdit ? "Save changes" : "Submit Return"}</Button>
        </Space>
      </>}

      {step === 2 && done && (
        <Result status="success" title={`${done.returns.length} Purchase Return note(s) saved`}
          subTitle={done.returns.map((r) => `${r.return_no} (${r.dealer_name})`).join(" · ")}
          extra={[
            ...done.returns.map((r) => <Button key={r.id} onClick={() => navigate(`/purchase-returns/${r.id}`)}>View {r.return_no}</Button>),
            <Button key="all" type="primary" icon={<PrinterOutlined />} onClick={() => openPrint(`/purchase-returns/batches/${done.batch_id}/print`)}>
              {done.returns.length > 1 ? "Print All" : "Print"}
            </Button>,
            <Button key="new" onClick={reset}>New Return</Button>,
            <Button key="list" onClick={() => navigate("/purchase-returns")}>Back to list</Button>,
          ]} />
      )}

      <LotDrawer lot={lot} entries={entries} onClose={() => setLot(null)}
        onAdd={(picked) => {
          const refused: string[] = [];
          setEntries((xs) => {
            let out = [...xs];
            for (const e of picked) {
              if (ret && e.dealerId !== ret.dealer_id) { refused.push(`${e.label}: bought from ${e.dealerName}`); continue; }
              out = out.filter((x) => x.key !== e.key);
              out.push(e);
            }
            return out;
          });
          if (refused.length) message.error(`Not added: ${refused.join("; ")}`);
          setLot(null);
        }} />
    </div>
  );

  function updateUntagged(e: Entry, qty: number, gross: string) {
    setEntries((xs) => xs.map((x) => (x.key === e.key && x.line
      ? { ...x, qty, gross, estimated: true, figures: untaggedFigures(x.line, qty, gross) } : x)));
  }
}

/** The server's figures for one dealer (Review step). */
function BlockReview({ b }: { b: ReturnBlock }) {
  return (
    <Card size="small" style={{ marginBottom: 12 }} title={<Space>{b.dealer_name}<Tag>{b.short_code}</Tag><Tag color="blue">{b.method_label}</Tag></Space>}>
      <Table size="small" rowKey={(r) => `${r.kind}-${r.product_id ?? r.purchase_item_id}`} pagination={false} dataSource={b.items} scroll={{ x: true }}
        columns={[
          { title: "Tag / Purchase ID", render: (_v, r) => (r.kind === "tagged" ? String(r.snapshot.tag_number) : `Line ${r.snapshot.line_no} (untagged)`) },
          { title: "Purchase", render: (_v, r) => String(r.snapshot.receipt_no) },
          { title: "Pcs", align: "right", dataIndex: "qty" },
          { title: "Gross (g)", align: "right", render: (_v, r) => (r.weighted ? wt(r.gross_wt) : "—") },
          { title: "Pure (g)", align: "right", render: (_v, r) => (r.weighted ? wt(r.pure_wt) : "—") },
          { title: "MC", align: "right", render: (_v, r) => (r.weighted ? money(r.mc_amount) : "—") },
          { title: "Purchase Value", align: "right", render: (_v, r) => (r.purchase_value == null ? "Not known" : money(r.purchase_value)) },
          { title: "Metal", align: "right", render: (_v, r) => `${wt(r.debit_metal)} g` },
          { title: "Amount", align: "right", render: (_v, r) => `₹${money(r.settle_value)}` },
        ]} />
      <Descriptions size="small" column={{ xs: 1, md: 3 }} style={{ marginTop: 8 }}>
        <Descriptions.Item label="Metal debited">{wt(b.settle_metal)} g</Descriptions.Item>
        <Descriptions.Item label="Amount debited">₹{money(b.settle_amount)}{b.settle_amount !== b.default_amount ? ` (default ₹${money(b.default_amount)})` : ""}</Descriptions.Item>
        <Descriptions.Item label="Reduces its purchases">₹{money(b.applied_value)} · {wt(b.applied_metal)} g</Descriptions.Item>
        <Descriptions.Item label="Owed by the dealer on the note">₹{money(b.due_value)} · {wt(b.due_metal)} g</Descriptions.Item>
        <Descriptions.Item label="Balance before"><span style={{ color: balanceColor(b.balance_before_value) }}>{balanceText(b.balance_before_value, "value")}</span> · <span style={{ color: balanceColor(b.balance_before_metal) }}>{balanceText(b.balance_before_metal, "metal")}</span></Descriptions.Item>
        <Descriptions.Item label="Balance after"><b style={{ color: balanceColor(b.balance_after_value) }}>{balanceText(b.balance_after_value, "value")}</b> · <b style={{ color: balanceColor(b.balance_after_metal) }}>{balanceText(b.balance_after_metal, "metal")}</b></Descriptions.Item>
      </Descriptions>
      {b.applications.length > 0 && (
        <div style={{ fontSize: 12, color: "#475569" }}>
          {b.applications.map((a, i) => <div key={i}>{a.target === "purchase" ? `Purchase ${a.ref}` : "Owed by the dealer"}: ₹{money(a.value)} · {wt(a.metal)} g</div>)}
        </div>
      )}
      {b.warnings.map((w, i) => <Alert key={i} type="warning" showIcon style={{ marginTop: 6 }} message={w} />)}
    </Card>
  );
}

/** A purchase's lines: pick pieces in stock and untagged goods. */
function LotDrawer({ lot, entries, onClose, onAdd }: {
  lot: Lot | null; entries: Entry[]; onClose: () => void; onAdd: (picked: Entry[]) => void;
}) {
  const [pieces, setPieces] = useState<Set<number>>(new Set());
  const [untagged, setUntagged] = useState<Record<number, { qty: number | null; gross: string }>>({});
  const [mode, setMode] = useState<"partial" | "entire">("partial");
  const entire = mode === "entire";
  useEffect(() => {
    if (!lot) return;
    setMode("partial");
    setPieces(new Set(entries.filter((e) => e.kind === "tagged" && e.productId).map((e) => e.productId!)
      .filter((id) => lot.lines.some((l) => l.pieces.some((p) => p.product_id === id)))));
    setUntagged(Object.fromEntries(entries.filter((e) => e.kind === "untagged" && lot.lines.some((l) => l.purchase_item_id === e.lineId))
      .map((e) => [e.lineId, { qty: e.qty, gross: e.gross }])));
  }, [lot, entries]);
  if (!lot) return null;
  const problemOf = (line: LotLine) => {
    const u = untagged[line.purchase_item_id];
    return u && u.qty ? untaggedProblem(line, u.qty, u.gross) : null;
  };
  const bad = lot.lines.some(problemOf);
  const nothing = lot.lines.every((l) => l.pieces.length === 0 && l.pending_qty === 0);

  /** Entire Purchase: every piece in stock and all untagged goods still returnable. */
  function chooseMode(m: "partial" | "entire") {
    setMode(m);
    if (m !== "entire") return;
    setPieces(new Set(lot!.lines.flatMap((l) => l.pieces.map((p) => p.product_id))));
    setUntagged(Object.fromEntries(lot!.lines.filter((l) => l.pending_qty > 0)
      .map((l) => [l.purchase_item_id, { qty: l.pending_qty, gross: l.weighted ? l.pending_g_wt : "" }])));
  }

  function add() {
    const picked: Entry[] = [];
    for (const line of lot!.lines) {
      for (const p of line.pieces) if (pieces.has(p.product_id)) picked.push(pieceEntry(p));
      const u = untagged[line.purchase_item_id];
      if (u && u.qty) picked.push(lineEntry(lot!, line, u.qty, u.gross));
    }
    onAdd(picked);
  }

  return (
    <Drawer open width={980} onClose={onClose} title={`Purchase ${lot.receipt_no} · ${lot.dealer_name} (${lot.short_code}) · ${d(lot.purchase_date)}`}
      extra={<Button type="primary" disabled={bad || nothing} onClick={add}>Add to return</Button>}>
      <Space style={{ marginBottom: 12 }} wrap>
        <Segmented value={mode} disabled={nothing} onChange={(v) => chooseMode(v as "partial" | "entire")}
          options={[{ value: "entire", label: "Entire Purchase" }, { value: "partial", label: "Partial Purchase Return" }]} />
        <Typography.Text type="secondary">
          {entire ? "Everything on this purchase that can still be returned is selected." : "Choose the pieces and untagged goods to return."}
        </Typography.Text>
      </Space>
      {lot.lines.map((line) => (
        <Card key={line.purchase_item_id} size="small" style={{ marginBottom: 12 }}
          title={<Space wrap><b>Line {line.line_no}</b><span>{[line.category, line.subcategory].filter(Boolean).join(" / ")}</span>
            <Tag>{line.weighted ? "gm" : "Piece"}</Tag>{line.purity && <Tag>{Number(line.purity)}%</Tag>}</Space>}>
          <Descriptions size="small" column={{ xs: 2, md: 4 }}>
            <Descriptions.Item label="Purchased">{line.pcs} pcs{line.weighted ? ` · ${wt(line.gross_wt)} g` : ""}</Descriptions.Item>
            <Descriptions.Item label="Tagged">{line.tagged_qty} pcs{line.weighted ? ` · ${wt(line.tagged_g_wt)} g` : ""}</Descriptions.Item>
            <Descriptions.Item label="Sold / returned tagged">{line.sold_qty} / {line.returned_tagged_qty}</Descriptions.Item>
            <Descriptions.Item label="Returned untagged">{line.returned_untagged_qty} pcs{line.weighted ? ` · ${wt(line.returned_untagged_g_wt)} g` : ""}</Descriptions.Item>
            <Descriptions.Item label="Untagged left">{line.pending_qty} pcs{line.weighted ? ` · ${wt(line.pending_g_wt)} g` : ""}</Descriptions.Item>
            <Descriptions.Item label="Sub Total">₹{money(line.sub_total)}</Descriptions.Item>
            <Descriptions.Item label="Cost: tagged / returned / unallocated">
              {line.tagged_value == null ? "—" : `₹${money(line.tagged_value)}`} / {line.untagged_returned_value == null ? "—" : `₹${money(line.untagged_returned_value)}`} / {line.unallocated_value == null ? "—" : `₹${money(line.unallocated_value)}`}
            </Descriptions.Item>
          </Descriptions>
          {line.pieces.length > 0 && (
            <Table<Piece> size="small" rowKey="product_id" pagination={false} dataSource={line.pieces}
              rowSelection={{
                getCheckboxProps: () => ({ disabled: entire }),
                selectedRowKeys: line.pieces.filter((p) => pieces.has(p.product_id)).map((p) => p.product_id),
                onChange: (keys) => setPieces((s) => {
                  const out = new Set([...s].filter((id) => !line.pieces.some((p) => p.product_id === id)));
                  keys.forEach((k) => out.add(Number(k)));
                  return out;
                }),
              }}
              columns={[
                { title: "Tag", dataIndex: "tag_number" },
                { title: "Gross (g)", align: "right", render: (_v, p) => (p.weighted ? wt(p.gross_wt) : "—") },
                { title: "Pure (g)", align: "right", render: (_v, p) => (p.weighted ? wt(p.pure_wt) : "—") },
                { title: "MC", align: "right", render: (_v, p) => money(p.mc_amount) },
                { title: "Purchase Value", align: "right", render: (_v, p) => (p.purchase_value == null ? "—" : money(p.purchase_value)) },
              ]} />
          )}
          {line.pending_qty > 0 && (
            <Space wrap style={{ marginTop: 8 }}>
              <Checkbox disabled={entire} checked={Boolean(untagged[line.purchase_item_id]?.qty)}
                onChange={(e) => setUntagged((u) => ({ ...u, [line.purchase_item_id]: e.target.checked
                  ? { qty: line.pending_qty, gross: line.weighted ? line.pending_g_wt : "" } : { qty: null, gross: "" } }))}>
                Return untagged goods
              </Checkbox>
              <InputNumber size="small" disabled={entire} min={1} max={line.pending_qty} precision={0} addonAfter="pcs" value={untagged[line.purchase_item_id]?.qty ?? null}
                onChange={(v) => setUntagged((u) => ({ ...u, [line.purchase_item_id]: { qty: v == null ? null : Number(v), gross: u[line.purchase_item_id]?.gross ?? "" } }))} />
              {line.weighted && (
                <Input size="small" disabled={entire} style={{ width: 140 }} addonAfter="g" value={untagged[line.purchase_item_id]?.gross ?? ""}
                  onChange={(e) => setUntagged((u) => ({ ...u, [line.purchase_item_id]: { qty: u[line.purchase_item_id]?.qty ?? null, gross: e.target.value } }))} />
              )}
              {problemOf(line) && <Typography.Text type="danger">{problemOf(line)}</Typography.Text>}
            </Space>
          )}
          {line.pieces.length === 0 && line.pending_qty === 0 && <Typography.Text type="secondary">Nothing on this line can be returned (sold, returned or not in stock).</Typography.Text>}
        </Card>
      ))}
    </Drawer>
  );
}

/** A return settled by a Receive: only the remark (and the amount reason) may change. */
function RemarkOnlyEdit({ ret }: { ret: ReturnDetail }) {
  const navigate = useNavigate();
  const { message } = App.useApp();
  const amend = useAmendReturn(ret.id);
  const [remark, setRemark] = useState(ret.remark);
  const [reason, setReason] = useState("");
  async function save() {
    if (reason.trim().length < 5) { message.error("Enter the reason for the change (min 5 characters)."); return; }
    try {
      await amend.mutateAsync({
        version: ret.version, reason: reason.trim(), method: ret.method, metal_basis: ret.metal_basis,
        settle_amount: ret.settle_amount, amount_reason: ret.amount_reason, remark,
        items: ret.items.map((it) => (it.kind === "tagged" ? { product_id: it.product_id }
          : { purchase_item_id: it.purchase_item_id, qty: it.qty, ...(it.weighted ? { gross_wt: it.gross_wt } : {}) })),
      });
      message.success("Remark saved");
      navigate(`/purchase-returns/${ret.id}`);
    } catch (e) { message.error(errorMessage(e)); }
  }
  return (
    <Card title={`Edit remark — Purchase Return ${ret.return_no}`} style={{ maxWidth: 720 }}>
      <Alert type="info" showIcon style={{ marginBottom: 12 }}
        message={`Settled by Dealer Transaction ${ret.settled_by.join(", ")}: its items, method and amounts cannot change and it cannot be cancelled. Edit or cancel those settlements first.`} />
      <L>Remark</L><Input.TextArea rows={2} maxLength={500} value={remark} onChange={(e) => setRemark(e.target.value)} />
      <L>Reason for the change (required)</L><Input value={reason} maxLength={255} onChange={(e) => setReason(e.target.value)} />
      <Space style={{ marginTop: 12 }}>
        <Button type="primary" loading={amend.isPending} onClick={save}>Save remark</Button>
        <Button onClick={() => navigate(`/purchase-returns/${ret.id}`)}>Cancel</Button>
      </Space>
    </Card>
  );
}
