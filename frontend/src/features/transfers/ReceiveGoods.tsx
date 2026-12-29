import { useMemo, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Input, InputNumber, Modal, Table, type InputRef } from "antd";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useSaveTransfer, type Transfer, type TransferLine } from "./api";
import { arrival, arrivedBody, g3, isWeighed, KIND, scanned, type Counted } from "./transferRules";

/** Counts the goods that arrived: pieces are scanned, the rest is counted and weighed. ``back``: they came back to the sender. */
export function ReceiveGoods({ t, back, onClose }: { t: Transfer; back: boolean; onClose: () => void }) {
  const { message, modal } = App.useApp();
  const save = useSaveTransfer();
  const key = useRef(newIdempotencyKey());
  const scan = useRef<InputRef>(null);
  const [tag, setTag] = useState("");
  const [last, setLast] = useState<{ ok: boolean; text: string }>();
  const [counted, setCounted] = useState<Record<number, Counted>>({});
  const lines = useMemo(() => t.lines.filter((x) => x.left_pcs || Number(x.left_wt)), [t]);
  const set = (x: TransferLine, c: Partial<Counted>) =>
    setCounted((now) => ({ ...now, [x.id]: { ...(now[x.id] ?? { seen: false, pieces: null, weight: "" }), ...c } }));
  const seen = lines.filter((x) => counted[x.id]?.seen);
  const stops = seen.filter((x) => arrival(x, counted[x.id]).stop);
  const pieces = lines.filter((x) => x.kind === "piece");

  function addTag() {
    if (!tag.trim()) return;
    const hit = scanned(t.lines, counted, tag);
    if ("id" in hit) {
      set(t.lines.find((x) => x.id === hit.id)!, { seen: true });
      setLast({ ok: true, text: `${tag.trim()} is here` });
    } else setLast({ ok: false, text: hit.error });
    setTag("");
    scan.current?.focus();
  }

  async function run() {
    try {
      const out = await save.mutateAsync({ what: "step", id: t.id, step: back ? "return" : "receive", key: key.current,
        body: { version: t.version, lines: arrivedBody(lines, counted) } });
      message.success(out.status === "completed" ? "Everything is received" : "Saved. The rest stays on the way.");
      onClose();
    } catch (e) {
      key.current = newIdempotencyKey();
      modal.error({ title: "Not saved", content: errorMessage(e) });
    }
  }
  function confirm() {
    const missing = lines.length - seen.length;
    const notes = seen.map((x) => [x, arrival(x, counted[x.id]).note] as const).filter(([, note]) => note);
    if (!missing && !notes.length) return void run();
    modal.confirm({
      title: "Save what was counted?", okText: "Save", width: 520, onOk: run,
      content: <>{missing > 0 && <p>{missing === 1 ? "1 line is not counted and stays" : `${missing} lines are not counted and stay`} on the way.</p>}
        {notes.map(([x, note]) => <p key={x.id}><b>{x.item_name}</b>: {note}</p>)}</>,
    });
  }

  return (
    <Modal open width={860} title={`${back ? "Take back" : "Receive"} ${t.transfer_no}`} okText={`Save ${seen.length} of ${lines.length}`}
      okButtonProps={{ disabled: !seen.length || stops.length > 0 }} confirmLoading={save.isPending} onOk={confirm} onCancel={onClose} maskClosable={false}
      afterOpenChange={(open) => open && scan.current?.focus()}>
      {pieces.length > 0 && <>
        <Input.Search ref={scan} placeholder="Scan the tag of each piece" value={tag} onChange={(e) => setTag(e.target.value)} onSearch={addTag} enterButton="Add"
          style={{ maxWidth: 360, marginBottom: 8 }} />
        <span style={{ marginLeft: 12 }}>{pieces.filter((x) => counted[x.id]?.seen).length} of {pieces.length} pieces scanned</span>
        {last && <Alert type={last.ok ? "success" : "error"} showIcon message={last.text} style={{ marginBottom: 8 }} />}
      </>}
      <Table<TransferLine> size="small" rowKey="id" dataSource={lines} pagination={lines.length > 100 ? { pageSize: 100 } : false} scroll={{ x: 760, y: 420 }}
        columns={[
          { title: "Here", width: 60, render: (_, x) => <Checkbox aria-label={`${x.item_name} is here`} checked={Boolean(counted[x.id]?.seen)}
            onChange={(e) => set(x, { seen: e.target.checked, ...(e.target.checked && x.kind === "untagged" && counted[x.id]?.pieces == null ? { pieces: x.left_pcs } : {}) })} /> },
          { title: "Item", render: (_, x) => {
            const a = arrival(x, counted[x.id]);
            return <>{x.kind === "piece" ? <b>{x.tag_number} </b> : `${KIND[x.kind]}: `}{x.item_name} <span style={{ color: "#64748b" }}>{x.purchase_ref}</span>
              {a.stop && <div style={{ color: "#dc2626", fontSize: 12 }}>{a.stop}</div>}{a.note && <div style={{ color: "#b45309", fontSize: 12 }}>{a.note}</div>}</>;
          } },
          { title: "Pieces", width: 150, align: "right", render: (_, x) => (x.kind === "untagged" && x.left_pcs > 0
            ? <InputNumber aria-label="Pieces counted" min={1} precision={0} value={counted[x.id]?.pieces} onChange={(v) => set(x, { seen: true, pieces: v })} addonAfter={`/ ${x.left_pcs}`} style={{ width: 130 }} />
            : x.left_pcs || "—") },
          { title: "Scale shows (g)", width: 190, align: "right", render: (_, x) => (isWeighed(x)
            ? <InputNumber<string> stringMode aria-label="Scale shows" min="0" precision={3} value={counted[x.id]?.weight} onChange={(v) => set(x, { seen: true, weight: v ?? "" })} addonAfter={`/ ${g3(x.left_wt)}`} style={{ width: 175 }} />
            : Number(x.gross_wt) ? g3(x.gross_wt) : "—") },
        ]} />
      {lines.length > pieces.length && pieces.length === 0 && !seen.length && <div style={{ color: "#64748b", marginTop: 8 }}>Weigh and count each line. What is not here stays on the way.</div>}
      {pieces.length > 0 && pieces.length > pieces.filter((x) => counted[x.id]?.seen).length && (
        <Button type="link" style={{ paddingLeft: 0 }} onClick={() => modal.confirm({ title: "Is every piece really here?", content: "Use this only when the scanner does not work and every tag was read by eye.",
          okText: "Yes, all are here", onOk: () => pieces.forEach((x) => set(x, { seen: true })) })}>The scanner does not work</Button>)}
    </Modal>
  );
}
