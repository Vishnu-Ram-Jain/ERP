import { useState } from "react";
import { App, Button, Card, DatePicker, Form, Input, InputNumber, Modal, Radio, Select, Space, Statistic, Typography } from "antd";
import { ServerPagedTable, type SortState, sortParams } from "@/components/SortableTable";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtDate } from "@/features/sales/SalesListPage";
import { type Movement, useMetalEntry, useMetalSummary, useMovements } from "./api";
import { SOURCE_LABEL, signedGrams } from "./oldSilverRules";

/** Shop Metal Stock (ERP-DEV-087): one pure-silver balance (100 % equivalent) and its append-only
 * movements: opening, audited adjustments, processed melting, metal paid to / received from dealers. */
export function ShopMetalStockPage() {
  const { can } = useAuth();
  const canAdjust = can("shop_metal:adjust");
  const { data: s } = useMetalSummary();
  const [source, setSource] = useState<string>("");
  const [range, setRange] = useState<{ date_from?: string; date_to?: string }>({});
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(50);
  const [sort, setSort] = useState<SortState | null>(null);
  const { data, isFetching } = useMovements({ ...range, source_type: source, ...sortParams(sort) }, page, pageSize);
  const [entry, setEntry] = useState<"opening" | "adjustments" | null>(null);

  return (
    <Card title="Shop Metal Stock">
      <Space size="large" align="start" style={{ marginBottom: 16 }} wrap>
        <Statistic title="Balance (pure, 100 %)" value={s?.balance ?? "—"} suffix="g" />
        <Typography.Text type="secondary" style={{ maxWidth: 520, display: "block" }}>
          Tracking since {s ? fmtDate(s.activated_at) : "—"}. Dealer Transactions saved before then never move metal.
          The balance can never go below zero.
        </Typography.Text>
        {canAdjust && (
          <Space>
            {s && !s.opening_set && <Button type="primary" onClick={() => setEntry("opening")}>Set opening stock</Button>}
            <Button onClick={() => setEntry("adjustments")}>Add / reduce</Button>
          </Space>
        )}
      </Space>
      <Space wrap style={{ marginBottom: 12 }}>
        <Select style={{ width: 200 }} value={source} onChange={(v) => { setSource(v); setPage(1); }}
          options={[{ value: "", label: "All movements" }, ...Object.entries(SOURCE_LABEL).map(([value, label]) => ({ value, label }))]} />
        <DatePicker.RangePicker format="DD-MM-YYYY" onChange={(r) => {
          setRange({ date_from: r?.[0]?.format("YYYY-MM-DD"), date_to: r?.[1]?.format("YYYY-MM-DD") }); setPage(1);
        }} />
      </Space>
      <ServerPagedTable<Movement>
        rowKey="id" size="small" loading={isFetching} dataSource={data?.items ?? []}
        sort={sort} onSortChange={(s) => { setSort(s); setPage(1); }} page={page} pageSize={pageSize} total={data?.total ?? 0}
        onPageChange={(p, sz) => { setPage(p); setPageSize(sz); }}
        columns={[
          { title: "Date", key: "movement_date", render: (_, m) => fmtDate(m.movement_date) },
          { title: "Source", key: "source", render: (_, m) => `${SOURCE_LABEL[m.source_type] ?? m.source_type}${m.reverses_id ? " (reversal)" : ""}` },
          { title: "Reference", dataIndex: "reference" },
          { title: "Gross Wt", key: "gross_wt", align: "right", render: (_, m) => (m.gross_wt ? `${m.gross_wt} g` : "—") },
          { title: "Purity %", key: "purity_pct", align: "right", render: (_, m) => m.purity_pct ?? "—" },
          { title: "Pure (g)", key: "pure_wt", align: "right", render: (_, m) => <b style={{ color: Number(m.pure_wt) < 0 ? "#cf1322" : "#389e0d" }}>{signedGrams(m.pure_wt)}</b> },
          { title: "Balance (g)", align: "right", dataIndex: "balance_after" },
          { title: "Reason", dataIndex: "reason" },
          { title: "By", dataIndex: "created_by_name" },
        ]}
      />
      {entry && <EntryModal kind={entry} onClose={() => setEntry(null)} />}
    </Card>
  );
}

interface EntryForm { direction: "add" | "reduce"; by: "pure" | "gross"; pure_wt?: number; gross_wt?: number; purity_pct?: number; reason: string }

function EntryModal({ kind, onClose }: { kind: "opening" | "adjustments"; onClose: () => void }) {
  const { message } = App.useApp();
  const save = useMetalEntry();
  const [form] = Form.useForm<EntryForm>();
  const by = Form.useWatch("by", form) ?? "pure";

  async function submit() {
    const v = await form.validateFields();
    try {
      await save.mutateAsync({ kind, body: {
        reason: v.reason,
        ...(kind === "adjustments" ? { direction: v.direction } : {}),
        ...(v.by === "pure" ? { pure_wt: String(v.pure_wt) } : { gross_wt: String(v.gross_wt), purity_pct: String(v.purity_pct) }),
      } });
      message.success(kind === "opening" ? "Opening stock set." : "Adjustment recorded.");
      onClose();
    } catch (e) {
      message.error(errorMessage(e, "Could not save."));
    }
  }

  return (
    <Modal open title={kind === "opening" ? "Opening Shop Metal Stock" : "Adjust Shop Metal Stock"} onCancel={onClose}
      onOk={submit} okButtonProps={{ loading: save.isPending }}>
      <Form form={form} layout="vertical" initialValues={{ direction: "add", by: "pure" }}>
        {kind === "adjustments" && (
          <Form.Item name="direction" label="Adjustment">
            <Radio.Group options={[{ value: "add", label: "Add" }, { value: "reduce", label: "Reduce" }]} />
          </Form.Item>
        )}
        <Form.Item name="by" label="Enter">
          <Radio.Group options={[{ value: "pure", label: "Pure weight" }, { value: "gross", label: "Gross weight and purity" }]} />
        </Form.Item>
        {by === "pure" ? (
          <Form.Item name="pure_wt" label="Pure weight (g)" rules={[{ required: true, message: "Enter the pure weight." }]}>
            <InputNumber min={0.001} step={0.001} precision={3} style={{ width: 200 }} />
          </Form.Item>
        ) : (
          <Space>
            <Form.Item name="gross_wt" label="Gross weight (g)" rules={[{ required: true, message: "Enter the gross weight." }]}>
              <InputNumber min={0.001} step={0.001} precision={3} />
            </Form.Item>
            <Form.Item name="purity_pct" label="Purity %" rules={[{ required: true, message: "Enter the purity." }]}>
              <InputNumber min={0.001} max={100} step={0.1} precision={3} />
            </Form.Item>
          </Space>
        )}
        <Form.Item name="reason" label="Reason" rules={[{ required: true, min: 5, message: "Enter the reason (at least 5 characters)." }]}>
          <Input.TextArea rows={2} maxLength={255} />
        </Form.Item>
      </Form>
    </Modal>
  );
}
