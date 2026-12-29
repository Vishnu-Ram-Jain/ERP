import { Button, InputNumber, Space } from "antd";
import { DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { formatMg, newMetalRow, pureOf, type MetalRow } from "./settlementRules";

/** The silver changing hands: gross weight and purity of each piece or bar, with its pure weight. */
export function MetalRows({ rows, onChange, readOnly, addLabel = "Add metal" }: {
  rows: MetalRow[]; onChange: (rows: MetalRow[]) => void; readOnly?: boolean; addLabel?: string;
}) {
  const set = (i: number, patch: Partial<MetalRow>) => onChange(rows.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (<>
    {rows.map((m, i) => (
      <Space key={i} style={{ marginBottom: 6, display: "flex" }} wrap>
        <InputNumber stringMode min="0.001" precision={3} placeholder="Gross Wt (g)" aria-label="Gross Wt (g)" style={{ width: 130 }} value={m.gross_wt || null}
          onChange={(v) => set(i, { gross_wt: v == null ? "" : String(v) })} />
        <InputNumber stringMode min="0.001" max="100" precision={3} placeholder="Purity %" aria-label="Purity %" style={{ width: 110 }} value={m.purity_pct || null}
          onChange={(v) => set(i, { purity_pct: v == null ? "" : String(v) })} />
        <span style={{ minWidth: 110, display: "inline-block" }}>= {formatMg(pureOf(m.gross_wt, m.purity_pct))} g pure</span>
        {!readOnly && <Button type="text" danger aria-label="Remove metal" icon={<DeleteOutlined />} onClick={() => onChange(rows.filter((_, j) => j !== i))} />}
      </Space>
    ))}
    {!readOnly && <Button size="small" icon={<PlusOutlined />} onClick={() => onChange([...rows, newMetalRow()])}>{addLabel}</Button>}
  </>);
}
