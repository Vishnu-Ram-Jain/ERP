import { useMemo, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Alert, App, Button, Card, DatePicker, Form, Input, InputNumber, Modal, Segmented, Space, Tabs, Tag, Typography } from "antd";
import { ServerPagedTable, type SortState, Table, sortParams } from "@/components/SortableTable";
import { ACTION_COLUMN_WIDTH, ActionHeader, RowActions } from "@/components/RowActions";
import { CheckCircleOutlined, CloseCircleOutlined, EyeOutlined } from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { newIdempotencyKey } from "@/features/inventory/api";
import { fmtDate, fmtMoney } from "@/features/sales/SalesListPage";
import {
  type Batch, type ExchangeItem, type ItemFilters,
  useBatches, useCancelBatch, useCreateBatch, useExchangeItems, useProcessMelting,
} from "./api";
import { BATCH_STATUS_LABEL, PROCESS_STATUS_LABEL, type ProcessStatus, meltingCalc } from "./oldSilverRules";

const STATUS_COLOR: Record<ProcessStatus, string> = { awaiting: "orange", pending: "blue", processed: "green" };
const BATCH_COLOR: Record<string, string> = { pending: "blue", open: "blue", processed: "green", completed: "green", cancelled: "default" };

export const g = (v: string | null | undefined) => (v == null || v === "" ? "—" : `${Number(v).toFixed(3)} g`);

/** Sales -> Old Silver Process (ERP-DEV-087): exchange old silver is melted (its recovered pure
 * metal enters the Shop Metal Stock) or retagged for sale through an Old Silver Receipt. */
export function OldSilverProcessPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "items";
  return (
    <Card>
      <Typography.Title level={4} style={{ marginTop: 0 }}>Old Silver Process</Typography.Title>
      <Tabs
        activeKey={tab}
        onChange={(k) => setParams({ tab: k }, { replace: true })}
        items={[
          { key: "items", label: "Exchange Items", children: <ItemsTab /> },
          { key: "melting", label: "Melting", children: <BatchesTab kind="melting" /> },
          { key: "receipt", label: "Old Silver Receipts", children: <BatchesTab kind="receipt" /> },
        ]}
      />
    </Card>
  );
}

function ItemsTab() {
  const { can } = useAuth();
  const { message } = App.useApp();
  const navigate = useNavigate();
  const canProcess = can("old_silver:process");
  const [filters, setFilters] = useState<ItemFilters>({ status: "awaiting" });
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [selected, setSelected] = useState<number[]>([]);
  const [sort, setSort] = useState<SortState | null>(null);
  const { data, isFetching } = useExchangeItems({ ...filters, ...sortParams(sort) }, page, pageSize);
  const create = useCreateBatch();
  const keyRef = useRef<Record<string, string>>({});

  const set = (patch: ItemFilters) => { setFilters((f) => ({ ...f, ...patch })); setPage(1); setSelected([]); };

  async function submit(kind: "melting" | "receipts") {
    const sig = `${kind}:${[...selected].sort((a, b) => a - b).join(",")}`;
    keyRef.current[sig] ??= newIdempotencyKey();
    try {
      const b = await create.mutateAsync({ kind, itemIds: selected, key: keyRef.current[sig] });
      delete keyRef.current[sig];
      setSelected([]);
      message.success(`${b.batch_no} created with ${b.item_count} item(s).`);
      navigate(kind === "melting" ? "/sales/old-silver-process?tab=melting" : `/sales/old-silver-process/receipts/${b.id}`);
    } catch (e) {
      message.error(errorMessage(e, "Could not create the entry."));
    }
  }

  const totals = data?.totals;
  const columns: ColumnsType<ExchangeItem> = [
    { title: "Bill Date", key: "bill_date", render: (_, r) => fmtDate(r.bill_date) },
    { title: "Bill No", key: "bill_no", render: (_, r) => <Link to={`/sales/${r.sale_id}`}>{r.bill_no}</Link> },
    { title: "Customer", dataIndex: "party_name" },
    { title: "Category", key: "category", render: (_, r) => [r.category_name, r.subcategory_name].filter(Boolean).join(" / ") || "—" },
    { title: "Gross Wt", key: "gross_wt", align: "right", render: (_, r) => g(r.gross_wt) },
    { title: "Purity %", align: "right", dataIndex: "purity_pct" },
    { title: "Pure Wt", key: "pure_wt", align: "right", render: (_, r) => g(r.pure_wt) },
    ...(data?.items.some((x) => x.value !== null) ? [{ title: "Value", key: "value", align: "right" as const, render: (_: unknown, r: ExchangeItem) => fmtMoney(r.value) }] : []),
    { title: "Status", key: "status", render: (_, r) => <Tag color={STATUS_COLOR[r.process_status]}>{PROCESS_STATUS_LABEL[r.process_status]}</Tag> },
    { title: "Process", key: "process", render: (_, r) => (r.batch_no ? (r.batch_kind === "receipt"
      ? <Link to={`/sales/old-silver-process/receipts/${r.batch_id}`}>{r.batch_no}</Link>
      : <Link to="/sales/old-silver-process?tab=melting">{r.batch_no}</Link>) : "—") },
  ];

  return (
    <Space direction="vertical" style={{ width: "100%" }} size="middle">
      <Space wrap>
        <Segmented
          value={filters.status || "all"}
          onChange={(v) => set({ status: v === "all" ? "" : (v as ProcessStatus) })}
          options={[
            { value: "awaiting", label: `Awaiting Processing (${totals?.awaiting.count ?? 0})` },
            { value: "pending", label: `Processing Pending (${totals?.pending.count ?? 0})` },
            { value: "processed", label: `Processed (${totals?.processed.count ?? 0})` },
            { value: "all", label: "All" },
          ]}
        />
        <DatePicker.RangePicker
          format="DD-MM-YYYY"
          onChange={(r) => set({ date_from: r?.[0]?.format("YYYY-MM-DD") ?? "", date_to: r?.[1]?.format("YYYY-MM-DD") ?? "" })}
        />
        <Input.Search allowClear placeholder="Bill No, customer, category" onSearch={(v) => set({ search: v })} style={{ width: 260 }} />
      </Space>
      {canProcess && (
        <Space>
          <Button type="primary" disabled={!selected.length} loading={create.isPending} onClick={() => submit("melting")}>
            Melt selected ({selected.length})
          </Button>
          <Button disabled={!selected.length} loading={create.isPending} onClick={() => submit("receipts")}>
            Retag selected (Old Silver Receipt)
          </Button>
        </Space>
      )}
      <ServerPagedTable<ExchangeItem>
        rowKey="id"
        size="small"
        loading={isFetching}
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }}
        page={page} pageSize={pageSize} total={data?.total ?? 0} onPageChange={(p, s) => { setPage(p); setPageSize(s); }}
        columns={columns}
        dataSource={data?.items ?? []}
        rowSelection={canProcess ? {
          selectedRowKeys: selected,
          onChange: (keys) => setSelected(keys as number[]),
          getCheckboxProps: (r) => ({ disabled: r.process_status !== "awaiting" }),
        } : undefined}
        summary={() => (filters.status && totals ? (
          <Table.Summary.Row>
            <Table.Summary.Cell index={0} colSpan={canProcess ? 5 : 4}><b>Total ({totals[filters.status].count})</b></Table.Summary.Cell>
            <Table.Summary.Cell index={1} align="right"><b>{g(totals[filters.status].gross_wt)}</b></Table.Summary.Cell>
            <Table.Summary.Cell index={2} />
            <Table.Summary.Cell index={3} align="right"><b>{g(totals[filters.status].pure_wt)}</b></Table.Summary.Cell>
          </Table.Summary.Row>
        ) : null)}
      />
    </Space>
  );
}

function BatchesTab({ kind }: { kind: "melting" | "receipt" }) {
  const { can } = useAuth();
  const navigate = useNavigate();
  const canProcess = can("old_silver:process");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sort, setSort] = useState<SortState | null>(null);
  const { data, isFetching } = useBatches(kind, page, pageSize, "", sortParams(sort));
  const [processing, setProcessing] = useState<Batch | null>(null);
  const [cancelling, setCancelling] = useState<Batch | null>(null);

  const columns: ColumnsType<Batch> = useMemo(() => [
    { title: "Date", key: "batch_date", render: (_, r) => fmtDate(r.batch_date) },
    { title: kind === "melting" ? "Melting No" : "Receipt No", key: "batch_no", render: (_, r) => (kind === "receipt"
      ? <Link to={`/sales/old-silver-process/receipts/${r.id}`}>{r.batch_no}</Link> : r.batch_no) },
    { title: "Items", align: "right", dataIndex: "item_count" },
    { title: "Gross Wt", key: "gross_wt", align: "right", render: (_, r) => g(r.gross_wt) },
    { title: "Pure Wt (bills)", key: "pure_wt", align: "right", render: (_, r) => g(r.pure_wt) },
    ...(kind === "melting" ? [
      { title: "Recovered Pure", key: "recovered_pure_wt", align: "right" as const, render: (_: unknown, r: Batch) => <b>{g(r.recovered_pure_wt)}</b> },
      { title: "Melting %", key: "melting_pct", align: "right" as const, render: (_: unknown, r: Batch) => r.melting_pct ?? "—" },
      { title: "Loss", key: "loss_wt", align: "right" as const, render: (_: unknown, r: Batch) => g(r.loss_wt) },
    ] : [
      { title: "Tagged pieces", align: "right" as const, dataIndex: "tagged_count" },
    ]),
    { title: "Status", key: "status", render: (_, r) => <Tag color={BATCH_COLOR[r.status]}>{BATCH_STATUS_LABEL[r.status] ?? r.status}</Tag> },
    {
      title: <ActionHeader />, key: "action", width: ACTION_COLUMN_WIDTH, align: "center", fixed: "left",
      render: (_, r) => (
        <RowActions items={[
          ...(kind === "receipt" ? [{ key: "open", icon: <EyeOutlined />, label: "Open", onClick: () => navigate(`/sales/old-silver-process/receipts/${r.id}`) }] : []),
          ...(canProcess && kind === "melting" && r.status === "pending"
            ? [{ key: "process", icon: <CheckCircleOutlined />, label: "Process", onClick: () => setProcessing(r) }] : []),
          ...(canProcess && r.status !== "cancelled" ? [{ type: "divider" as const }, {
            key: "cancel", icon: <CloseCircleOutlined />, danger: true, disabled: !r.can_cancel,
            label: r.can_cancel ? "Cancel" : <span title={r.cancel_blocker}>Cancel ({r.cancel_blocker})</span>,
            onClick: () => setCancelling(r) }] : []),
        ]} />
      ),
    },
  ], [kind, canProcess, navigate]);

  return (
    <>
      <ServerPagedTable<Batch>
        rowKey="id"
        size="small"
        loading={isFetching}
        columns={columns}
        dataSource={data?.items ?? []}
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }}
        page={page} pageSize={pageSize} total={data?.total ?? 0} onPageChange={(p, s) => { setPage(p); setPageSize(s); }}
      />
      {processing && <ProcessModal batch={processing} onClose={() => setProcessing(null)} />}
      {cancelling && <CancelModal batch={cancelling} onClose={() => setCancelling(null)} />}
    </>
  );
}

function ProcessModal({ batch, onClose }: { batch: Batch; onClose: () => void }) {
  const { message } = App.useApp();
  const process = useProcessMelting();
  const [by, setBy] = useState<"pure" | "pct">("pure");
  const [value, setValue] = useState<string>("");
  const calc = meltingCalc(batch.gross_wt, by === "pure" ? { pure: value } : { pct: value });

  async function save() {
    try {
      await process.mutateAsync({ id: batch.id, ...(by === "pure" ? { pure: calc.pure } : { pct: value }) });
      message.success(`${batch.batch_no} processed: ${calc.pure} g pure added to the Shop Metal Stock.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not process the melting."));
    }
  }

  return (
    <Modal open title={`Process Melting ${batch.batch_no}`} onCancel={onClose} onOk={save}
      okText="Confirm and add to stock" okButtonProps={{ disabled: !calc.ok, loading: process.isPending }}>
      <Space direction="vertical" style={{ width: "100%" }}>
        <div>Gross Wt (basis): <b>{g(batch.gross_wt)}</b> · {batch.item_count} item(s)</div>
        <Segmented value={by} onChange={(v) => { setBy(v as "pure" | "pct"); setValue(""); }}
          options={[{ value: "pure", label: "Recovered Pure Weight" }, { value: "pct", label: "Melting %" }]} />
        <InputNumber
          autoFocus style={{ width: 220 }} min={0} step={by === "pure" ? 0.001 : 0.1} precision={3}
          addonAfter={by === "pure" ? "g" : "%"} value={value === "" ? null : Number(value)}
          onChange={(v) => setValue(v == null ? "" : String(v))}
        />
        {calc.ok ? (
          <Alert type="info" showIcon message={<>Recovered pure <b>{calc.pure} g</b> · Melting {calc.pct} % · Loss {calc.loss} g</>} />
        ) : value !== "" && calc.error ? <Alert type="error" showIcon message={calc.error} /> : null}
        <Typography.Text type="secondary">The recovered pure weight is what enters the Shop Metal Stock (100 % pure).</Typography.Text>
      </Space>
    </Modal>
  );
}

export function CancelModal({ batch, onClose }: { batch: Batch; onClose: () => void }) {
  const { message } = App.useApp();
  const cancel = useCancelBatch();
  const [form] = Form.useForm<{ reason: string }>();
  const effect = batch.kind === "melting" && batch.status === "processed"
    ? `Its ${batch.recovered_pure_wt} g recovered pure will be taken back out of the Shop Metal Stock (refused if that metal was already used). `
    : "";

  async function save() {
    const { reason } = await form.validateFields();
    try {
      await cancel.mutateAsync({ id: batch.id, reason });
      message.success(`${batch.batch_no} cancelled; its items are Awaiting Processing again.`);
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not cancel."));
    }
  }

  return (
    <Modal open title={`Cancel ${batch.batch_no}`} onCancel={onClose} onOk={save} okText="Cancel entry"
      okButtonProps={{ danger: true, loading: cancel.isPending }}>
      <Typography.Paragraph>{effect}Its {batch.item_count} item(s) will be released for processing again. The entry is kept as history.</Typography.Paragraph>
      <Form form={form} layout="vertical">
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "Enter the reason (at least 5 characters)." }]}>
          <Input.TextArea rows={2} maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

