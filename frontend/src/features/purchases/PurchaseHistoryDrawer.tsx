import { Drawer, Empty, Tag, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import dayjs from "dayjs";
import { BRAND } from "@/theme";
import { usePurchaseHistory, type ChangeLog } from "./api";

const TYPE: Record<ChangeLog["change_type"], { label: string; color: string }> = {
  update: { label: "Changed", color: "blue" },
  add_line: { label: "Line added", color: "green" },
  remove_line: { label: "Line removed", color: "volcano" },
  recompute: { label: "Recalculated", color: "default" },
  post: { label: "Posted", color: "green" },
  delete: { label: "Deleted", color: "red" },
  image: { label: "Bill image", color: "purple" },
  cancel: { label: "Cancelled", color: "red" },
  reverse: { label: "Stock reversed", color: "volcano" },
};

/** Read-only, field-level change history of a purchase (posting, amendments, deletion). */
export function PurchaseHistoryDrawer({
  purchaseId, receiptNo, open, onClose,
}: { purchaseId: number | undefined; receiptNo: string | null | undefined; open: boolean; onClose: () => void }) {
  const { data, isLoading } = usePurchaseHistory(purchaseId, open);

  const columns = [
    {
      title: "When / By", width: 150,
      render: (_: unknown, r: ChangeLog) => (
        <div style={{ whiteSpace: "nowrap" }}>
          <div>{dayjs(r.changed_at).format("DD-MM-YYYY HH:mm")}</div>
          <div style={{ fontSize: 12, color: "#64748b" }}>{r.changed_by_name || "—"}</div>
        </div>
      ),
    },
    {
      title: "#", width: 56,
      render: (_: unknown, r: ChangeLog) => (r.amendment_no ? <Tag>A{r.amendment_no}</Tag> : "—"),
    },
    {
      title: "Change", width: 190,
      render: (_: unknown, r: ChangeLog) => (
        <div>
          <Tag color={TYPE[r.change_type]?.color}>{TYPE[r.change_type]?.label ?? r.change_type}</Tag>
          <div style={{ fontWeight: 600, marginTop: 2 }}>
            {r.line_no ? `Line ${r.line_no} · ` : ""}{r.field}
          </div>
        </div>
      ),
    },
    {
      title: "Old → New",
      render: (_: unknown, r: ChangeLog) => (
        <div>
          <span style={{ color: "#b4433b", textDecoration: r.old_value ? "line-through" : undefined }}>{r.old_value || "—"}</span>
          <span style={{ margin: "0 6px", color: "#94a3b8" }}>→</span>
          <span style={{ color: BRAND.primary, fontWeight: 600 }}>{r.new_value || "—"}</span>
        </div>
      ),
    },
    { title: "Reason", width: 200, dataIndex: "reason" },
  ];

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={Math.min(980, typeof window !== "undefined" ? window.innerWidth - 24 : 980)}
      title={<span>Change History <Typography.Text type="secondary">— {receiptNo ?? "Draft"}</Typography.Text></span>}
    >
      {!isLoading && (data ?? []).length === 0 ? (
        <Empty description="No changes recorded. Amendments to a posted purchase appear here." />
      ) : (
        <Table<ChangeLog>
          rowKey="id" size="small" loading={isLoading} pagination={false}
          dataSource={data ?? []} columns={columns} scroll={{ x: "max-content" }}
        />
      )}
    </Drawer>
  );
}
