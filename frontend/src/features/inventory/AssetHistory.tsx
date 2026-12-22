import { Card, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import dayjs from "dayjs";
import { BRAND } from "@/theme";
import { useProductHistory } from "./api";
import { historyRows, type HistoryRow } from "./assetEdit";

/** Change History of an asset (ERP-DEV-033): every recorded change, with who, when and why. */
export function AssetHistory({ id }: { id: number }) {
  const { data, isLoading } = useProductHistory(id);
  const rows = historyRows(data ?? []);
  return (
    <Card size="small" title="Change History" style={{ marginTop: 14, borderLeft: `3px solid ${BRAND.primary}` }}>
      <Table<HistoryRow>
        size="small" rowKey="key" loading={isLoading} dataSource={rows} pagination={false}
        locale={{ emptyText: "No changes recorded for this item." }}
        scroll={{ x: "max-content" }}
        columns={[
          { title: "When", key: "when", width: 140, render: (_v, r) => dayjs(r.when).format("DD-MM-YYYY HH:mm") },
          { title: "By", key: "who", dataIndex: "who", width: 140 },
          { title: "Action", key: "action", dataIndex: "action", width: 180 },
          {
            title: "Changes", key: "changes",
            render: (_v, r) => r.changes.length
              ? r.changes.map((c) => (
                <div key={c.field} style={{ whiteSpace: "nowrap" }}>
                  <Typography.Text type="secondary">{c.field}:</Typography.Text> {c.from} → <b>{c.to}</b>
                </div>))
              : "—",
          },
          { title: "Reason", key: "reason", render: (_v, r) => <span style={{ whiteSpace: "normal" }}>{r.reason || "—"}</span> },
        ]}
      />
    </Card>
  );
}
