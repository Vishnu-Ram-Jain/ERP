import { useNavigate, useParams } from "react-router-dom";
import { BackButton } from "@/components/BackButton";
import { Alert, App, Button, Card, Descriptions, Empty, Space, Tag, Timeline, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { CloseCircleOutlined, EditOutlined, PrinterOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useAuth } from "@/core/auth";
import { balanceColor, balanceText } from "@/features/dealers/balance";
import { useCancelReturn, useReturn, type ReturnItem } from "./api";
import { DealerCreditNotes } from "./DealerCreditNotes";
import { confirmCancelReturn, isSettled, openPrint } from "./PurchaseReturnListPage";

const money = (v: string | number) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const wt = (v: string | number) => Number(v).toFixed(3);
const d = (v: string | null | undefined) => (v ? dayjs(v).format("DD-MM-YYYY") : "—");
const ACTION: Record<string, string> = {
  create: "Created", amend: "Edited", amend_text: "Remark edited", cancel: "Cancelled", dealer_settlement: "Dealer Transaction settlement",
};

/** /purchase-returns/:id */
export function PurchaseReturnViewPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const app = App.useApp();
  const { can } = useAuth();
  const { data: r, isLoading } = useReturn(Number(id));
  const cancel = useCancelReturn();
  if (isLoading) return <Card loading />;
  if (!r) return <Empty description="Purchase Return not found" />;
  const active = r.status === "active";
  const settled = isSettled(r);

  return (
    <div>
      <div style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "end", flexWrap: "wrap", gap: 8 }}>
        <div>
          <Typography.Text type="secondary">Dealer / Purchase Return</Typography.Text>
          <Typography.Title level={4} style={{ margin: "4px 0 0" }}>
            Purchase Return {r.return_no}{" "}
            {active ? (settled ? <Tag color="blue">Settled</Tag> : <Tag color="green">Active</Tag>) : <Tag color="red">Cancelled</Tag>}
            {r.version > 1 && <Tag>Version {r.version}</Tag>}
          </Typography.Title>
        </div>
        <Space wrap>
          <Button icon={<PrinterOutlined />} onClick={() => openPrint(`/purchase-returns/${r.id}/print`)}>Print</Button>
          {r.batch_return_ids.length > 1 && (
            <Button icon={<PrinterOutlined />} onClick={() => openPrint(`/purchase-returns/batches/${r.batch_id}/print`)}>
              Print All ({r.batch_return_ids.length})
            </Button>
          )}
          {active && can("purchase_return:update") && (
            <Button icon={<EditOutlined />} onClick={() => navigate(`/purchase-returns/${r.id}/edit`)}>{settled ? "Edit Remark" : "Edit"}</Button>
          )}
          {active && !settled && can("purchase_return:cancel") && (
            <Button danger icon={<CloseCircleOutlined />} onClick={() => confirmCancelReturn(app, cancel, r)}>Cancel Return</Button>
          )}
          <BackButton fallback="/purchase-returns" />
        </Space>
      </div>
      {!active && <Alert type="error" showIcon style={{ marginBottom: 12 }} message={`Cancelled ${d(r.cancelled_at)}: ${r.cancel_reason}`} />}
      {active && settled && (
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message={`Settled by Dealer Transaction ${r.settled_by.join(", ")} (₹${money(r.dealer_settled_value)} · ${wt(r.dealer_settled_metal)} g): only the remark can change; it cannot be cancelled.`} />
      )}

      <Card size="small" style={{ marginBottom: 12 }}>
        <Descriptions size="small" column={{ xs: 1, md: 3 }}>
          <Descriptions.Item label="Dealer">{r.dealer_name} ({r.short_code})</Descriptions.Item>
          <Descriptions.Item label="Contact">{r.contact_number || "—"}</Descriptions.Item>
          <Descriptions.Item label="Return Date">{d(r.return_date)}</Descriptions.Item>
          <Descriptions.Item label="Method"><Tag color="blue">{r.method_label}</Tag></Descriptions.Item>
          <Descriptions.Item label="Reason">{r.reason}</Descriptions.Item>
          <Descriptions.Item label="Entered by">{r.created_by_name || "—"}</Descriptions.Item>
          <Descriptions.Item label="Metal debited">{wt(r.settle_metal)} g</Descriptions.Item>
          <Descriptions.Item label="Amount debited">₹{money(r.settle_amount)}{r.settle_amount !== r.default_amount ? ` (default ₹${money(r.default_amount)})` : ""}</Descriptions.Item>
          {r.amount_reason && <Descriptions.Item label="Amount reason">{r.amount_reason}</Descriptions.Item>}
          <Descriptions.Item label="Reduced its purchases">₹{money(r.applied_value)} · {wt(r.applied_metal)} g</Descriptions.Item>
          <Descriptions.Item label="Owed by the dealer">₹{money(r.due_value)} · {wt(r.due_metal)} g{r.goods_due_value !== r.due_value && ` (₹${money(r.goods_due_value)} for the goods, the rest is GST of the credit note)`}</Descriptions.Item>
          <Descriptions.Item label="Settled by Receive">₹{money(r.dealer_settled_value)} · {wt(r.dealer_settled_metal)} g</Descriptions.Item>
          <Descriptions.Item label="Balance before"><span style={{ color: balanceColor(r.balance_before_value) }}>{balanceText(r.balance_before_value, "value")}</span> · <span style={{ color: balanceColor(r.balance_before_metal) }}>{balanceText(r.balance_before_metal, "metal")}</span></Descriptions.Item>
          <Descriptions.Item label="Balance after"><b style={{ color: balanceColor(r.balance_after_value) }}>{balanceText(r.balance_after_value, "value")}</b> · <b style={{ color: balanceColor(r.balance_after_metal) }}>{balanceText(r.balance_after_metal, "metal")}</b></Descriptions.Item>
          <Descriptions.Item label="Remark">{r.remark || "—"}</Descriptions.Item>
        </Descriptions>
      </Card>

      <Card size="small" title={`Items (${r.total_pcs} pcs · ${wt(r.gross_wt)} g gross · ${wt(r.pure_wt)} g pure)`} style={{ marginBottom: 12 }}>
        <Table<ReturnItem> size="small" rowKey={(it) => `${it.kind}-${it.product_id ?? it.purchase_item_id}`} pagination={false} dataSource={r.items} scroll={{ x: true }}
          columns={[
            { title: "S.No", dataIndex: "line_no", width: 60 },
            { title: "Tag / Purchase ID", render: (_v, it) => (it.kind === "tagged" ? <b>{String(it.snapshot.tag_number)}</b> : `Line ${it.snapshot.line_no} (untagged)`) },
            { title: "Purchase", render: (_v, it) => <div>{String(it.snapshot.receipt_no)}<div style={{ color: "#94a3b8", fontSize: 12 }}>{d(String(it.snapshot.purchase_date ?? ""))} · {String(it.snapshot.txn_adjust_type ?? "")}</div></div> },
            { title: "Category", render: (_v, it) => [it.snapshot.category, it.snapshot.subcategory].filter(Boolean).join(" / ") },
            { title: "Pcs", align: "right", dataIndex: "qty" },
            { title: "Gross (g)", align: "right", render: (_v, it) => (it.weighted ? wt(it.gross_wt) : "—") },
            { title: "Purity", align: "right", render: (_v, it) => (it.snapshot.purity ? Number(it.snapshot.purity) : "—") },
            { title: "Pure (g)", align: "right", render: (_v, it) => (it.weighted ? wt(it.pure_wt) : "—") },
            { title: "MC", align: "right", render: (_v, it) => (it.weighted ? money(it.mc_amount) : "—") },
            { title: "Purchase Value", align: "right", render: (_v, it) => (it.purchase_value == null ? "Not known" : money(it.purchase_value)) },
            { title: "Metal", align: "right", render: (_v, it) => `${wt(it.debit_metal)} g` },
            { title: "Amount", align: "right", render: (_v, it) => `₹${money(it.settle_value)}` },
          ]} />
        {r.warnings.map((w, i) => <Alert key={i} type="warning" showIcon style={{ marginTop: 6 }} message={w} />)}
      </Card>

      <DealerCreditNotes returnId={r.id} active={active} />

      <Card size="small" title="Ledger application" style={{ marginBottom: 12 }}>
        {r.applications.length === 0 ? <Typography.Text type="secondary">No current entries (cancelled).</Typography.Text> : (
          <Table size="small" rowKey={(_a, i) => String(i)} pagination={false} dataSource={r.applications}
            columns={[
              { title: "Against", render: (_v, a) => (a.target === "purchase" ? `Purchase ${a.ref}` : "Owed by the dealer on this note") },
              { title: "Value (Dr)", align: "right", render: (_v, a) => `₹${money(a.value)}` },
              { title: "Metal (Dr)", align: "right", render: (_v, a) => `${wt(a.metal)} g` },
            ]} />
        )}
      </Card>

      <Card size="small" title="History">
        <Timeline items={r.history.map((h) => ({
          color: h.action === "cancel" ? "red" : h.action === "create" ? "green" : "blue",
          children: <div><b>{ACTION[h.action] ?? h.action}</b>{h.version ? ` (version ${h.version})` : ""} · {dayjs(h.created_at).format("DD-MM-YYYY HH:mm")} · {h.actor_name}{h.reason ? <div style={{ color: "#64748b" }}>{h.reason}</div> : null}</div>,
        }))} />
      </Card>
    </div>
  );
}
