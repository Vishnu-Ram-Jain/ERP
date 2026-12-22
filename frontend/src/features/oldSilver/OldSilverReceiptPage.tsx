import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { Alert, App, Button, Card, Descriptions, Form, Input, InputNumber, Modal, Select, Space, Tag, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { DeleteOutlined, PlusOutlined, StopOutlined, TagsOutlined } from "@ant-design/icons";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { newIdempotencyKey } from "@/features/inventory/api";
import { useAskToPrint } from "@/features/tagPrint/askToPrint";
import { useCategoryOptions, useSections, useSubcategoryOptions } from "@/features/products/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import { type BatchLine, type TagPieceIn, useBatch, useCloseLine, useTagLine } from "./api";
import { BATCH_STATUS_LABEL, tagWeightError } from "./oldSilverRules";
import { CancelModal, g } from "./OldSilverProcessPage";

/** One Old Silver Receipt (ERP-DEV-087): its exchange items are retagged as inventory pieces.
 * A piece's Purchase Value is its exact share of the item's exchange value (by weight); a line
 * closed with weight left untagged shares the whole value among its pieces. */
export function OldSilverReceiptPage() {
  const id = Number(useParams().id);
  const navigate = useNavigate();
  const { can } = useAuth();
  const canProcess = can("old_silver:process");
  const { data: b, isLoading } = useBatch(id);
  const [tagging, setTagging] = useState<BatchLine | null>(null);
  const [closing, setClosing] = useState<BatchLine | null>(null);
  const [cancelling, setCancelling] = useState(false);
  if (isLoading || !b) return <Card loading />;
  const open = b.status === "open" || b.status === "completed";
  const costVisible = b.value !== null;

  return (
    <Card
      title={<Space>Old Silver Receipt {b.batch_no}<Tag>{BATCH_STATUS_LABEL[b.status] ?? b.status}</Tag></Space>}
      extra={
        <Space>
          <Button onClick={() => navigate("/sales/old-silver-process?tab=receipt")}>Back</Button>
          {canProcess && b.status !== "cancelled" && (
            <Button danger disabled={!b.can_cancel} title={b.cancel_blocker} onClick={() => setCancelling(true)}>Cancel Receipt</Button>
          )}
        </Space>
      }
    >
      <Descriptions size="small" column={4} style={{ marginBottom: 16 }}>
        <Descriptions.Item label="Date">{fmtDate(b.batch_date)}</Descriptions.Item>
        <Descriptions.Item label="Items">{b.item_count}</Descriptions.Item>
        <Descriptions.Item label="Gross Wt">{g(b.gross_wt)}</Descriptions.Item>
        {costVisible && <Descriptions.Item label="Exchange Value">{fmtMoney(b.value)}</Descriptions.Item>}
        {b.status === "cancelled" && <Descriptions.Item label="Cancelled" span={4}>{b.cancel_reason}</Descriptions.Item>}
      </Descriptions>
      {b.status !== "cancelled" && !b.can_cancel && b.cancel_blocker && (
        <Alert style={{ marginBottom: 12 }} type="info" showIcon
          message="Pieces are tagged: this receipt can no longer be cancelled. These pieces have no dealer and can never be returned to one." />
      )}
      <Table<BatchLine>
        rowKey="id"
        size="small"
        pagination={false}
        dataSource={b.lines}
        expandable={{
          rowExpandable: (r) => r.pieces.length > 0,
          expandedRowRender: (r) => (
            <Table size="small" pagination={false} rowKey="id" dataSource={r.pieces} columns={[
              { title: "Tag Number", render: (_, p) => <Link to={`/products/products/inventory/${p.id}/view`}>{p.tag_number}</Link> },
              { title: "Gross Wt", align: "right", render: (_, p) => g(p.gross_wt) },
              { title: "Pure Wt", align: "right", render: (_, p) => g(p.pure_wt) },
              ...(costVisible ? [{ title: "Purchase Value", align: "right" as const, render: (_: unknown, p: BatchLine["pieces"][number]) => fmtMoney(p.purchase_value) }] : []),
              { title: "Status", dataIndex: "status" },
            ]} />
          ),
        }}
        columns={[
          { title: "#", dataIndex: "line_no", width: 50 },
          { title: "Bill", render: (_, r) => <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> },
          { title: "Category", render: (_, r) => [r.category_name, r.subcategory_name].filter(Boolean).join(" / ") || "—" },
          { title: "Gross Wt", align: "right", render: (_, r) => g(r.gross_wt) },
          { title: "Purity %", align: "right", dataIndex: "purity_pct" },
          ...(costVisible ? [{ title: "Value", align: "right" as const, render: (_: unknown, r: BatchLine) => fmtMoney(r.value) }] : []),
          { title: "Tagged", align: "right", render: (_, r) => `${r.tagged_count} pc · ${g(r.tagged_wt)}` },
          { title: "Pending", align: "right", render: (_, r) => g(r.pending_wt) },
          { title: "Status", render: (_, r) => (r.closed ? <Tag>Closed</Tag> : r.done ? <Tag color="green">Done</Tag> : <Tag color="blue">Pending</Tag>) },
          {
            title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center", fixed: "left",
            render: (_, r) => (canProcess && open && r.is_active && !r.closed ? (
              <RowActions items={[
                ...(Number(r.pending_wt) > 0 ? [{ key: "tag", icon: <TagsOutlined />, label: "Tag pieces", onClick: () => setTagging(r) }] : []),
                ...(r.tagged_count > 0 && Number(r.pending_wt) > 0
                  ? [{ key: "close", icon: <StopOutlined />, label: "Close line", onClick: () => setClosing(r) }] : []),
              ]} />
            ) : null),
          },
        ]}
      />
      {tagging && <TagModal batchId={b.id} line={tagging} onClose={() => setTagging(null)} />}
      {closing && <CloseModal batchId={b.id} line={closing} onClose={() => setClosing(null)} />}
      {cancelling && <CancelModal batch={b} onClose={() => setCancelling(false)} />}
    </Card>
  );
}

interface Row { gross_wt: string; sale_mc: string; sale_price: string }

function TagModal({ batchId, line, onClose }: { batchId: number; line: BatchLine; onClose: () => void }) {
  const { message } = App.useApp();
  const askToPrint = useAskToPrint();
  const tag = useTagLine();
  const { data: cats } = useCategoryOptions();
  const { data: subs } = useSubcategoryOptions();
  const { data: sections } = useSections();
  const [cat, setCat] = useState<number | null>(line.category_id);
  const [sub, setSub] = useState<number | null>(line.subcategory_id);
  const [section, setSection] = useState<number | null>(null);
  const [rows, setRows] = useState<Row[]>([{ gross_wt: line.pending_wt, sale_mc: "", sale_price: "" }]);
  const key = useRef(newIdempotencyKey());
  const weightError = tagWeightError(line.pending_wt, rows.map((r) => r.gross_wt));
  const mcError = rows.some((r) => !(Number(r.sale_mc) > 0) && !(Number(r.sale_price) > 0))
    ? "Each piece needs a Sale MC greater than 0 (it may be 0 only when a Sale Value is set)." : null;
  const missing = !cat ? "Choose the Category." : !sub ? "Choose the Subcategory." : !section ? "Choose the Section." : null;
  const error = missing ?? weightError ?? mcError;
  const setRow = (i: number, patch: Partial<Row>) => setRows((rs) => rs.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  async function save() {
    const items: TagPieceIn[] = rows.map((r) => ({
      gross_wt: r.gross_wt, sale_mc: r.sale_mc || "0", sale_mc_type: "/gm",
      ...(r.sale_price ? { sale_price: r.sale_price } : {}),
      category_id: cat, subcategory_id: sub, section_id: section,
    }));
    try {
      const { created } = await tag.mutateAsync({ batchId, lineId: line.id, items, key: key.current });
      message.success(`${items.length} piece(s) tagged.`);
      onClose();
      askToPrint(created, `/sales/old-silver-process/receipts/${batchId}`);
    } catch (e) {
      message.error(errorMessage(e, "Could not tag the pieces."));
    }
  }

  return (
    <Modal open width={760} title={`Tag pieces: line ${line.line_no} (${line.bill_no})`} onCancel={onClose} onOk={save}
      okText="Tag" okButtonProps={{ disabled: !!error, loading: tag.isPending }}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <div>Purity <b>{line.purity_pct} %</b> (from the exchange item) · Left to tag <b>{g(line.pending_wt)}</b></div>
        <Space wrap>
          <Select style={{ width: 200 }} placeholder="Category" value={cat ?? undefined} showSearch optionFilterProp="label"
            options={(cats ?? []).map((c) => ({ value: c.id, label: c.name }))} onChange={(v) => { setCat(v); setSub(null); }} />
          <Select style={{ width: 200 }} placeholder="Subcategory" value={sub ?? undefined} showSearch optionFilterProp="label"
            options={(subs ?? []).filter((s) => !s.category || s.category.id === cat).map((s) => ({ value: s.id, label: s.name }))}
            onChange={setSub} />
          <Select style={{ width: 200 }} placeholder="Section" value={section ?? undefined} showSearch optionFilterProp="label"
            options={(sections ?? []).filter((s) => s.is_active).map((s) => ({ value: s.id, label: s.name }))} onChange={setSection} />
        </Space>
        <Table<Row & { i: number }>
          size="small" pagination={false} rowKey="i" dataSource={rows.map((r, i) => ({ ...r, i }))}
          columns={[
            { title: "Piece", render: (_, r) => r.i + 1, width: 60 },
            { title: "Gross Wt (g)", render: (_, r) => <InputNumber min={0} step={0.001} precision={3} value={r.gross_wt === "" ? null : Number(r.gross_wt)} onChange={(v) => setRow(r.i, { gross_wt: v == null ? "" : String(v) })} /> },
            { title: "Sale MC (/gm)", render: (_, r) => <InputNumber min={0} step={1} precision={2} value={r.sale_mc === "" ? null : Number(r.sale_mc)} onChange={(v) => setRow(r.i, { sale_mc: v == null ? "" : String(v) })} /> },
            { title: "Sale Value (0 = priced at sale)", render: (_, r) => <InputNumber min={0} step={1} precision={2} value={r.sale_price === "" ? null : Number(r.sale_price)} onChange={(v) => setRow(r.i, { sale_price: v == null ? "" : String(v) })} /> },
            { title: "", width: 50, render: (_, r) => rows.length > 1 && <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => setRows((rs) => rs.filter((_x, j) => j !== r.i))} /> },
          ]}
        />
        <Button icon={<PlusOutlined />} onClick={() => setRows((rs) => [...rs, { gross_wt: "", sale_mc: rs[rs.length - 1]?.sale_mc ?? "", sale_price: "" }])}>Add piece</Button>
        {error && <Alert type="warning" showIcon message={error} />}
        <Typography.Text type="secondary">Each piece's Purchase Value is its share of the item's exchange value by weight.</Typography.Text>
      </Space>
    </Modal>
  );
}

function CloseModal({ batchId, line, onClose }: { batchId: number; line: BatchLine; onClose: () => void }) {
  const { message } = App.useApp();
  const close = useCloseLine();
  const [form] = Form.useForm<{ reason: string }>();

  async function save() {
    const { reason } = await form.validateFields();
    try {
      await close.mutateAsync({ batchId, lineId: line.id, reason });
      message.success(`Line ${line.line_no} closed.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not close the line."));
    }
  }

  return (
    <Modal open title={`Close line ${line.line_no}`} onCancel={onClose} onOk={save} okText="Close line"
      okButtonProps={{ loading: close.isPending }}>
      <Typography.Paragraph>
        {g(line.pending_wt)} of this item will not be tagged (e.g. polishing loss). Its whole exchange value is then shared
        by the {line.tagged_count} piece(s) tagged.
      </Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "Enter the reason (at least 5 characters)." }]}>
          <Input.TextArea rows={2} maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
