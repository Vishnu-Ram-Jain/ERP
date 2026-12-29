import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Alert, App, Button, Card, Col, Input, InputNumber, Modal, Row, Select, Space, Table, Tag, Typography, type InputRef } from "antd";
import { DeleteOutlined } from "@ant-design/icons";
import { BackButton } from "@/components/BackButton";
import { GoldButton } from "@/components/GoldButton";
import { PageLoading } from "@/components/PageLoading";
import { TypeAheadInput } from "@/components/TypeAheadInput";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { InfoTip } from "@/features/gst/points";
import { findGoods, findPurchases, useSaveTransfer, useTransfer, type Goods, type Transfer } from "./api";
import { useHere } from "@/components/BranchSelect";
import { useOtherBranches } from "./TransferListPage";
import { draftTotals, g3, KIND, lineBody, lineKey, lineOf, lineProblem, purchaseText, type DraftLine, type Kind, goodsText } from "./transferRules";

type Pick = Exclude<Kind, "piece">;
const ASK: Record<Pick, string> = { untagged: "Untagged goods", metal: "Pure silver", old_silver: "Old silver", repair: "Repair items" };

/** Goods of this branch to choose from: the untagged lines of one purchase, or all its silver, old silver or repair items. */
function PickGoods({ kind, have, onAdd, onClose }: { kind: Pick; have: string[]; onAdd: (x: Goods[]) => void; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<Goods[]>();
  const [picked, setPicked] = useState<string[]>([]);
  const [problem, setProblem] = useState("");
  const [busy, setBusy] = useState(false);
  async function look(text: string) {
    if (kind === "untagged" && !text.trim()) return;
    setBusy(true);
    setProblem("");
    try {
      const found = (await findGoods(kind, text.trim())).filter((x) => !have.includes(lineKey(x)));
      setRows(found);
      setPicked(found.length === 1 ? [lineKey(found[0])] : []);
    } catch (e) {
      setRows([]);
      setProblem(errorMessage(e));
    } finally { setBusy(false); }
  }
  useEffect(() => { if (kind !== "untagged") void look(""); }, [kind]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Modal open title={ASK[kind]} width={720} okText="Add" okButtonProps={{ disabled: !picked.length }} onCancel={onClose}
      onOk={() => { onAdd((rows ?? []).filter((x) => picked.includes(lineKey(x)))); onClose(); }}>
      {kind === "untagged" && <div style={{ marginBottom: 12 }}>
        <TypeAheadInput autoFocus min={0} placeholder="Purchase ID" value={q} onChange={setQ} onPick={look} queryKey={["transfer-purchases"]}
          fetchSuggestions={async (text, signal) => (await findPurchases(text, signal)).map((p) => ({ value: p.receipt_no, label: purchaseText(p) }))} /></div>}
      {problem && <Alert type="warning" showIcon message={problem} style={{ marginBottom: 12 }} />}
      <Table<Goods> size="small" rowKey={lineKey} loading={busy} dataSource={rows ?? []} pagination={false} scroll={{ x: true, y: 360 }}
        locale={{ emptyText: rows ? "Nothing more is here" : "Choose the Purchase ID" }}
        rowSelection={{ selectedRowKeys: picked, onChange: (k) => setPicked(k as string[]) }}
        columns={[
          { title: "Item", render: (_, x) => <>{x.item_name}{x.note && <div style={{ color: "#64748b", fontSize: 12 }}>{x.note}</div>}</> },
          { title: "From", dataIndex: "purchase_ref" },
          { title: "Pieces here", align: "right", render: (_, x) => (x.kind === "metal" ? "—" : x.pieces) },
          { title: "Weight here (g)", align: "right", render: (_, x) => (Number(x.weight) ? g3(x.weight) : "—") },
        ]} />
    </Modal>
  );
}

/** The saved lines of a draft with what is here now, as the server knows it. Goods that are gone meanwhile are named. */
async function readLines(t: Transfer): Promise<{ lines: DraftLine[]; gone: string[] }> {
  const lines: DraftLine[] = [], gone: string[] = [];
  const kinds = new Set(t.lines.map((x) => x.kind));
  const lists: Partial<Record<Kind, Goods[]>> = {};
  for (const k of ["metal", "old_silver", "repair"] as const) if (kinds.has(k)) lists[k] = await findGoods(k);
  const purchases = [...new Set(t.lines.filter((x) => x.kind === "untagged").map((x) => x.purchase_ref))];
  lists.untagged = (await Promise.all(purchases.map((p) => findGoods("untagged", p).catch(() => [])))).flat();
  for (const x of t.lines) {
    const weight = x.kind === "metal" ? x.pure_wt : x.gross_wt;
    // A piece was in stock when the draft was saved; sending checks it again.
    const now = x.kind === "piece" ? { ...x, pieces: 1, weight, by_weight: true, needs_value: false, note: "" } : lists[x.kind]?.find((g) => lineKey(g) === lineKey(x));
    if (!now) { gone.push(`${x.item_name} ${x.purchase_ref}`); continue; }
    const each = x.kind === "untagged" && x.sent_pcs ? Number(x.challan_value) / x.sent_pcs : Number(x.challan_value);
    lines.push({ ...lineOf(now), send_pieces: x.sent_pcs, send_weight: Number(weight) ? g3(weight) : "", value: now.needs_value ? each.toFixed(2) : "" });
  }
  return { lines, gone };
}

/** New transfer, or the draft (or answer to a request) ``/stock-transfers/:id/edit``. */
export function TransferFormPage() {
  const id = Number(useParams().id) || undefined;
  const { data: t, error } = useTransfer(id);
  const { data: start, error: unread } = useStart(t);
  if (error || unread) return <Alert type="error" showIcon message={errorMessage(error ?? unread)} />;
  if (id && !start) return <PageLoading />;
  return <TransferForm t={t} start={start} key={t?.version ?? 0} />;
}

function useStart(t: Transfer | undefined) {
  const [got, set] = useState<{ data?: Awaited<ReturnType<typeof readLines>>; error?: unknown }>({});
  useEffect(() => {
    let on = true;
    if (t) readLines(t).then((data) => on && set({ data }), (e) => on && set({ error: e }));
    return () => { on = false; };
  }, [t]);
  return { data: got.data, error: got.error };
}

function TransferForm({ t, start }: { t?: Transfer; start?: { lines: DraftLine[]; gone: string[] } }) {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const here = useHere();
  const others = useOtherBranches();
  const save = useSaveTransfer();
  const [to, setTo] = useState<number | undefined>(t?.to_branch_id);
  const [lines, setLines] = useState<DraftLine[]>(start?.lines ?? []);
  const [paper, setPaper] = useState({ carried_by: t?.carried_by ?? "", vehicle_no: t?.vehicle_no ?? "", remark: t?.remark ?? "" });
  const [tag, setTag] = useState("");
  const [pick, setPick] = useState<Pick>();
  const [tried, setTried] = useState(false);
  const scan = useRef<InputRef>(null);
  const key = useRef(newIdempotencyKey());
  const target = to ?? (others.length === 1 ? others[0].value : undefined);
  const problems = useMemo(() => new Map(lines.map((x) => [x.key, lineProblem(x)])), [lines]);
  const wrong = lines.filter((x) => problems.get(x.key)).length;
  const sums = draftTotals(lines);

  function add(found: Goods[]) {
    setLines((now) => [...now, ...found.map(lineOf).filter((x) => !now.some((y) => y.key === x.key))]);
  }
  const change = (k: string, values: Partial<DraftLine>) => setLines((now) => now.map((x) => (x.key === k ? { ...x, ...values } : x)));

  async function addTag() {
    const text = tag.trim();
    if (!text) return;
    setTag("");
    if (lines.some((x) => x.kind === "piece" && x.tag_number.toLowerCase() === text.toLowerCase())) return void message.info(`${text} is in the list already`);
    try {
      add(await findGoods("piece", text));
    } catch (e) { message.error(errorMessage(e)); }
    scan.current?.focus();
  }

  async function submit(send: boolean) {
    setTried(true);
    if (!target) return void message.error("Choose the branch the goods go to.");
    if (!lines.length) return void message.error("Add the goods first.");
    if (wrong) return void message.error("Correct the lines marked in red first.");
    const body = { to_branch_id: target, lines: lines.map(lineBody), ...paper };
    try {
      const saved = await save.mutateAsync(t ? { what: "change", id: t.id, body: { ...body, version: t.version } } : { what: "draft", body, key: key.current });
      key.current = newIdempotencyKey();
      if (send) {
        try {
          const sent = await save.mutateAsync({ what: "step", id: saved.id, step: "dispatch", body: { version: saved.version } });
          message.success(`${sent.transfer_no} sent`);
        } catch (e) { modal.error({ title: "Saved as a draft, but not sent", content: errorMessage(e) }); }
      } else message.success("Draft saved");
      navigate(`/stock-transfers/${saved.id}`, { replace: true });
    } catch (e) { modal.error({ title: "Not saved", content: errorMessage(e) }); }
  }

  function confirmSend() {
    if (wrong || !lines.length || !target) return void submit(true);
    modal.confirm({
      title: `Send to ${others.find((b) => b.value === target)?.label ?? t?.to_branch}?`, okText: "Send",
      content: `${goodsText(sums.pieces, sums.weight)}. They cannot be sold here any more, and the challan cannot be changed.`,
      onOk: () => submit(true),
    });
  }

  if (t && here !== undefined && t.from_branch_id !== here) {
    return <Alert type="warning" showIcon message={`Change to ${t.from_branch} at the top of the page to prepare this transfer.`} />;
  }
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space align="center"><BackButton fallback="/stock-transfers" />
        <Typography.Title level={4} style={{ margin: 0 }}>{t ? (t.status === "requested" ? "Answer a request" : "Edit draft") : "New Transfer"}</Typography.Title></Space>
      {t?.request_note && <Alert type="info" showIcon message={`${t.to_branch} asked for`} description={<span style={{ whiteSpace: "pre-line" }}>{t.request_note}</span>} />}
      {Boolean(start?.gone.length) && <Alert type="warning" showIcon message="No longer here, so taken off this draft" description={start!.gone.join(", ")} />}
      <Card size="small">
        <Row gutter={[12, 12]}>
          <Col xs={24} md={6}>
            <div>To branch</div>
            <Select style={{ width: "100%" }} aria-label="To branch" value={target} onChange={setTo} options={others} disabled={t?.status === "requested"} status={tried && !target ? "error" : undefined} />
          </Col>
          <Col xs={24} md={6}><div>Carried by</div><Input maxLength={120} value={paper.carried_by} onChange={(e) => setPaper({ ...paper, carried_by: e.target.value })} /></Col>
          <Col xs={24} md={4}><div>Vehicle number</div><Input maxLength={20} value={paper.vehicle_no} onChange={(e) => setPaper({ ...paper, vehicle_no: e.target.value })} /></Col>
          <Col xs={24} md={8}><div>Remark</div><Input maxLength={1000} value={paper.remark} onChange={(e) => setPaper({ ...paper, remark: e.target.value })} /></Col>
        </Row>
      </Card>
      <Card size="small" title="Goods">
        <Space wrap style={{ marginBottom: 12 }}>
          <Input.Search ref={scan} autoFocus placeholder="Scan or type a Tag Number" value={tag} onChange={(e) => setTag(e.target.value)} onSearch={addTag} enterButton="Add" style={{ width: 300 }} />
          {(Object.keys(ASK) as Pick[]).map((k) => <Button key={k} onClick={() => setPick(k)}>{ASK[k]}</Button>)}
        </Space>
        <Table<DraftLine> size="small" rowKey="key" dataSource={lines} pagination={lines.length > 100 ? { pageSize: 100 } : false} scroll={{ x: 900 }}
          locale={{ emptyText: "Scan the tags, or choose other goods above" }}
          columns={[
            { title: "S.No", width: 60, render: (_, __, i) => i + 1 },
            { title: "Goods", width: 160, render: (_, x) => (x.kind === "piece" ? x.tag_number : <Tag>{KIND[x.kind]}</Tag>) },
            { title: "Item", render: (_, x) => <>{x.item_name}<div style={{ color: "#64748b", fontSize: 12 }}>{[x.purchase_ref, x.note].filter(Boolean).join(" · ")}</div>
              {problems.get(x.key) && (tried || x.send_pieces !== null) && <div style={{ color: "#dc2626", fontSize: 12 }}>{problems.get(x.key)}</div>}</> },
            { title: "Pieces", width: 130, align: "right", render: (_, x) => (x.kind === "untagged"
              ? <InputNumber aria-label="Pieces" min={1} max={x.pieces} precision={0} value={x.send_pieces} onChange={(v) => change(x.key, { send_pieces: v })} addonAfter={`/ ${x.pieces}`} style={{ width: 120 }} />
              : x.kind === "metal" ? "—" : 1) },
            { title: "Weight (g)", width: 170, align: "right", render: (_, x) => ((x.kind === "untagged" && x.by_weight) || x.kind === "metal"
              ? <InputNumber<string> stringMode aria-label="Weight" min="0" max={x.weight} precision={3} value={x.send_weight} onChange={(v) => change(x.key, { send_weight: v ?? "" })} addonAfter={`/ ${g3(x.weight)}`} style={{ width: 165 }} />
              : Number(x.weight) ? g3(x.weight) : "—") },
            { title: <>Value ₹ <InfoTip text="Only for goods without a weight in the ERP: the value of one piece (or of the customer's item) printed on the challan. It is not a price and changes no account." /></>,
              width: 140, align: "right", render: (_, x) => (x.needs_value
                ? <InputNumber<string> stringMode aria-label="Value" min="0" precision={2} value={x.value} onChange={(v) => change(x.key, { value: v ?? "" })} style={{ width: 120 }} /> : "—") },
            { title: "", width: 50, render: (_, x) => <Button type="text" danger aria-label="Remove" icon={<DeleteOutlined />} onClick={() => setLines((now) => now.filter((y) => y.key !== x.key))} /> },
          ]} />
        <div style={{ marginTop: 12, fontWeight: 600 }}>{goodsText(sums.pieces, sums.weight)}</div>
      </Card>
      <Space wrap>
        <GoldButton loading={save.isPending} onClick={confirmSend}>Save and send</GoldButton>
        <Button loading={save.isPending} onClick={() => submit(false)}>Save as draft</Button>
      </Space>
      {pick && <PickGoods kind={pick} have={lines.map((x) => x.key)} onAdd={add} onClose={() => setPick(undefined)} />}
    </Space>
  );
}
