import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, App, Button, Card, Descriptions, Input, Space, Table, Tag, Timeline, Tooltip, Typography } from "antd";
import { PrinterOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { BackButton } from "@/components/BackButton";
import { GoldButton } from "@/components/GoldButton";
import { PageLoading } from "@/components/PageLoading";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { useSaveTransfer, useTransfer, type Transfer, type TransferLine } from "./api";
import { ReceiveGoods } from "./ReceiveGoods";
import { SettleRepair } from "./SettleRepair";
import { useHere } from "@/components/BranchSelect";
import { TransferStatusTag } from "./TransferListPage";
import { actionsFor, CALL_BACK, EVENT, g3, KIND, steps, goodsText, TAKE_BACK } from "./transferRules";

type Reasoned = "cancel" | "call-back" | "difference" | "write-off" | "found";
const ASK: Record<Reasoned, { title: string; ok: string; text: string; danger?: boolean }> = {
  cancel: { title: "Cancel this transfer?", ok: "Cancel transfer", text: "Nothing was sent, so no stock changes.", danger: true },
  "call-back": { title: "Call the goods back?", ok: CALL_BACK, text: "The other branch can no longer receive them. They are in your stock again only after you have counted them here." },
  difference: { title: "Accept the scale difference?", ok: "Accept", text: "All pieces were counted and only the scales differ. The missing grams are closed without a loss." },
  "write-off": { title: "Write off as lost?", ok: "Write off", text: "The missing goods leave the stock. Their cost becomes a loss of the sending branch in Profit & Loss. If they are found later, this can be taken back.", danger: true },
  found: { title: "Found again?", ok: "Found", text: "The loss is taken back. The goods are on the way again until a branch has counted them." },
};

const LINE_STATUS: Record<string, { text: string; color: string }> = {
  draft: { text: "Not sent", color: "default" }, in_transit: { text: "On the way", color: "orange" }, completed: { text: "Done", color: "green" } };

const SHOW_ALL = 5;                                      // a step with more lines is shown as one sum
const amount = (pieces: number, weight: string) => [pieces ? `${pieces} pcs` : "", Number(weight) ? `${g3(weight)} g` : ""].filter(Boolean).join(", ");

const oneLine = () => ({ style: { whiteSpace: "nowrap" as const } });

/** One transfer: its goods, what happened to them, and what the person may do next. */
export function TransferViewPage() {
  const id = Number(useParams().id);
  const { data: t, error } = useTransfer(id);
  if (error) return <Alert type="error" showIcon message={errorMessage(error)} />;
  return t ? <TransferView t={t} /> : <PageLoading />;
}

function TransferView({ t }: { t: Transfer }) {
  const navigate = useNavigate();
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const here = useHere();
  const save = useSaveTransfer();
  const may = actionsFor(t, here, can);
  const [count, setCount] = useState<"receive" | "back">();
  const [repair, setRepair] = useState<{ line: TransferLine; more: boolean }>();
  const [picked, setPicked] = useState<number[]>([]);
  const chosen = t.lines.filter((x) => picked.includes(x.id));
  const showCost = t.lines.some((x) => x.cost_as_sent !== null);
  const settled = (x: TransferLine) => x.kind === "repair" && x.written_off_pcs > 0;
  const mayFind = can("stock_transfer:settle") && (t.from_branch_id === here || t.to_branch_id === here) && t.lines.some((x) => x.written_off_pcs || Number(x.written_off_wt));

  function ask(step: Reasoned, lineIds?: number[]) {
    const a = ASK[step];
    let reason = "";
    modal.confirm({
      title: a.title, okText: a.ok, okButtonProps: { danger: a.danger }, cancelText: "Not now", width: 480,
      content: <><p>{a.text}</p><Input.TextArea rows={2} maxLength={500} placeholder="Reason (required)" onChange={(e) => { reason = e.target.value; }} /></>,
      onOk: async () => {
        if (reason.trim().length < 5) {
          message.error("Enter a reason (min 5 characters).");
          throw new Error("reason required");
        }
        try {
          await save.mutateAsync({ what: "step", id: t.id, step, body: { version: t.version, reason: reason.trim(), ...(lineIds ? { line_ids: lineIds } : {}) } });
          setPicked([]);
          message.success("Saved");
        } catch (e) { modal.error({ title: "Not saved", content: errorMessage(e) }); }
      },
    });
  }
  function send() {
    modal.confirm({
      title: `Send to ${t.to_branch}?`, okText: "Send", content: `${goodsText(t.pieces, t.gross_wt)}. They cannot be sold here any more, and the challan cannot be changed.`,
      onOk: async () => {
        try {
          message.success(`${(await save.mutateAsync({ what: "step", id: t.id, step: "dispatch", body: { version: t.version } })).transfer_no} sent`);
        } catch (e) { modal.error({ title: "Not sent", content: errorMessage(e) }); }
      },
    });
  }

  const missing = chosen.filter((x) => x.status === "in_transit" && x.kind !== "repair");
  const lost = chosen.filter((x) => x.written_off_pcs || Number(x.written_off_wt));
  return (
    <Space direction="vertical" size={16} style={{ width: "100%" }}>
      <Space wrap style={{ width: "100%", justifyContent: "space-between" }}>
        <Space align="center" wrap><BackButton fallback="/stock-transfers" />
          <Typography.Title level={4} style={{ margin: 0 }}>{t.transfer_no ?? (t.status === "requested" || t.to_branch_id === here ? "Request for goods" : "Draft transfer")}</Typography.Title>
          <TransferStatusTag t={t} /></Space>
        <Space wrap>
          {t.transfer_no && <Button icon={<PrinterOutlined />} onClick={() => window.open(`/stock-transfers/${t.id}/print`, "_blank", "noopener")}>Print challan</Button>}
          {may.edit && <Button onClick={() => navigate(`/stock-transfers/${t.id}/edit`)}>{t.status === "requested" ? "Prepare the goods" : "Edit"}</Button>}
          {may.cancel && <Button danger onClick={() => ask("cancel")}>Cancel</Button>}
          {may.call_back && <Button onClick={() => ask("call-back")}>{CALL_BACK}</Button>}
          {may.take_back && <Button type={t.status === "coming_back" ? "primary" : "default"} onClick={() => setCount("back")}>{TAKE_BACK}</Button>}
          {may.receive && <GoldButton onClick={() => setCount("receive")}>Receive</GoldButton>}
          {may.send && <GoldButton onClick={send}>Send</GoldButton>}
        </Space>
      </Space>
      {t.request_note && <Alert type="info" showIcon message={`${t.to_branch} asked for`} description={<span style={{ whiteSpace: "pre-line" }}>{t.request_note}</span>} />}
      {t.status === "cancelled" && <Alert type="error" showIcon message={`Cancelled: ${t.cancel_reason}`} />}
      <Card size="small">
        <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 4 }} items={[
          { key: "f", label: "From", children: t.from_branch }, { key: "t", label: "To", children: t.to_branch },
          { key: "d", label: "Sent on", children: fmtDate(t.transfer_date) },
          { key: "p", label: "Goods", children: amount(t.pieces, t.gross_wt) || "—" },
          ...(t.left_pcs || Number(t.left_wt) ? [{ key: "l", label: "Still on the way", children: amount(t.left_pcs, t.left_wt) }] : []),
          ...(t.carried_by ? [{ key: "c", label: "Carried by", children: t.carried_by }] : []),
          ...(t.vehicle_no ? [{ key: "v", label: "Vehicle", children: t.vehicle_no }] : []),
          ...(t.remark ? [{ key: "r", label: "Remark", children: t.remark }] : []),
        ]} />
      </Card>
      {t.lines.length > 0 && <Card size="small" title="Goods">
        {(may.settle || mayFind) && <Space wrap style={{ marginBottom: 12 }}>
          <Tooltip title="Only when every piece was counted and the scales differ within the limit."><Button size="small"
            disabled={!missing.length || missing.some((x) => !x.can_accept_difference)} onClick={() => ask("difference", missing.map((x) => x.id))}>Accept scale difference</Button></Tooltip>
          <Button size="small" danger disabled={!missing.length} onClick={() => ask("write-off", missing.map((x) => x.id))}>Write off as lost</Button>
          <Button size="small" disabled={!lost.length || lost.length !== chosen.length} onClick={() => ask("found", lost.map((x) => x.id))}>Found again</Button>
        </Space>}
        <Table<TransferLine> size="small" rowKey="id" dataSource={t.lines} pagination={t.lines.length > 100 ? { pageSize: 100 } : false} scroll={{ x: 1000 }}
          rowSelection={may.settle || mayFind ? { selectedRowKeys: picked, onChange: (k) => setPicked(k as number[]),
            getCheckboxProps: (x) => ({ disabled: x.status !== "in_transit" && !x.written_off_pcs && !Number(x.written_off_wt) }) } : undefined}
          columns={[
            { title: "S.No", width: 60, render: (_, __, i) => i + 1 },
            { title: "Goods", width: 150, render: (_, x) => (x.kind === "piece" ? x.tag_number : <Tag>{KIND[x.kind]}</Tag>) },
            { title: "Item", render: (_, x) => <>{x.item_name}<div style={{ color: "#64748b", fontSize: 12 }}>{[x.purchase_ref, x.dealer_name].filter(Boolean).join(" · ")}</div></> },
            { title: "Sent", align: "right", onCell: oneLine, render: (_, x) => amount(x.kind === "metal" ? 0 : x.sent_pcs, x.kind === "metal" ? x.pure_wt : x.gross_wt) },
            { title: "Received", align: "right", onCell: oneLine, render: (_, x) => amount(x.received_pcs, x.received_wt) || "—" },
            { title: "Still on the way", align: "right", onCell: oneLine, render: (_, x) => (x.status === "in_transit" ? amount(x.left_pcs, x.left_wt) : "—") },
            { title: "Status", render: (_, x) => <Space size={4} wrap>
              <Tag color={LINE_STATUS[x.status]?.color}>{LINE_STATUS[x.status]?.text ?? x.status}</Tag>
              {(x.written_off_pcs > 0 || Number(x.written_off_wt) > 0) && <Tag color="red">{x.kind === "repair" ? "Lost, settled" : "Lost"}</Tag>}
              {Number(x.returned_wt) > 0 || x.returned_pcs > 0 ? <Tag>Taken back</Tag> : null}</Space> },
            { title: "Challan value", align: "right", onCell: oneLine, render: (_, x) => (Number(x.challan_value) ? fmtMoney(x.challan_value) : "—") },
            ...(showCost ? [{ title: <>Purchase cost<br />(not printed)</>, width: 130, align: "right" as const, render: (_: unknown, x: TransferLine) => (x.cost_as_sent === null ? "—" : fmtMoney(x.cost_as_sent)) }] : []),
            ...(can("stock_transfer:settle") ? [{ title: "", render: (_: unknown, x: TransferLine) => (x.kind === "repair" && ((may.settle && x.status === "in_transit") || settled(x))
              ? <Button size="small" onClick={() => setRepair({ line: x, more: settled(x) })}>{settled(x) ? "One more payment" : "Lost: settle"}</Button> : null) }] : []),
          ]} />
      </Card>}
      <Card size="small" title="What happened">
        <Timeline style={{ marginTop: 8 }} items={steps(t.events).map((s) => ({
          color: s.first.kind === "written_off" ? "red" : s.rows.every((e) => e.reversed) ? "gray" : "green",
          children: <span>
            <b>{EVENT[s.first.kind] ?? s.first.kind}</b>
            {s.rows.length > SHOW_ALL ? `: ${s.rows.length} lines, ${amount(s.pieces, s.weight)}` : s.rows.filter((e) => e.line_no !== null).map((e) => (
              <div key={e.id} style={{ textDecoration: e.reversed ? "line-through" : undefined }}>
                {e.item} ({amount(e.pieces, e.weight)}){e.measured_wt !== null && `, the scale showed ${g3(e.measured_wt)} g`}{e.cost_value !== null && `, cost ${fmtMoney(e.cost_value)}`}
              </div>))}
            {s.first.reason && <div>{s.first.reason}</div>}
            {s.first.expense_id && <div><Link to="/expenses">Saved as an expense</Link></div>}
            <div style={{ color: "#64748b", fontSize: 12 }}>{dayjs(s.first.created_at).format("DD-MM-YYYY HH:mm")} · {s.first.by} · {s.first.branch}</div>
          </span>,
        }))} />
      </Card>
      {count && <ReceiveGoods t={t} back={count === "back"} onClose={() => setCount(undefined)} />}
      {repair && <SettleRepair t={t} line={repair.line} more={repair.more} onClose={() => setRepair(undefined)} />}
    </Space>
  );
}
