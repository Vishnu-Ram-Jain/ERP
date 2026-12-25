import { Button, Checkbox, Input, Space, Table, Tag } from "antd";
import { ArrowDownOutlined, ArrowUpOutlined } from "@ant-design/icons";
import type { PrintColumn } from "@/core/printColumns";

export type { PrintColumn };

/** A print layout's columns: order, heading and shown (mandatory ones cannot be hidden).
 * Shared by the sale invoice and the Purchase Return Note print settings. */
export function PrintColumnsTable({ columns, onChange, mandatory, labels }: {
  columns: PrintColumn[];
  onChange: (columns: PrintColumn[]) => void;
  mandatory: Set<string>;
  labels: Record<string, string>;
}) {
  const set = (i: number, patch: Partial<PrintColumn>) => onChange(columns.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const move = (i: number, d: -1 | 1) => {
    const j = i + d;
    if (j < 0 || j >= columns.length) return;
    const cols = [...columns];
    [cols[i], cols[j]] = [cols[j], cols[i]];
    onChange(cols);
  };
  return (
    <Table<PrintColumn> size="small" rowKey="key" pagination={false} dataSource={columns}
      columns={[
        { title: "", width: 70, render: (_v, _c, i) => <Space size={2}><Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={i === 0} onClick={() => move(i, -1)} /><Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={i === columns.length - 1} onClick={() => move(i, 1)} /></Space> },
        { title: "Field", render: (_v, c) => <span>{labels[c.key] ?? c.key} {mandatory.has(c.key) && <Tag>Required</Tag>}</span> },
        { title: "Heading", render: (_v, c, i) => <Input size="small" maxLength={40} value={c.heading} onChange={(e) => set(i, { heading: e.target.value })} /> },
        { title: "Show", width: 60, render: (_v, c, i) => <Checkbox checked={c.visible} disabled={mandatory.has(c.key)} onChange={(e) => set(i, { visible: e.target.checked })} /> },
      ]} />
  );
}
