/** The GST cards of the Overview. Each opens the list it was counted from, with the same filters. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Card, Col, Input, Row, Select, Space, Tooltip } from "antd";
import { errorMessage } from "@/core/api";
import { useStateOptions } from "./api";
import { money } from "./gstKit";
import { RESULT_2B, SOURCE_NAME } from "./creditRules";
import { CARDS, type CardFilter, cardLink, yearsOf } from "./gstr3bRules";
import { shortMonth } from "./returnRules";
import { useDashboard } from "./returnsApi";

export function GstCards({ months }: { months: string[] }) {
  const [f, setF] = useState<CardFilter>({});
  const { data, error } = useDashboard(f);
  const states = useStateOptions();
  const set = (more: CardFilter) => setF((old) => Object.fromEntries(Object.entries({ ...old, ...more }).filter(([, v]) => v)));
  const pick = (label: string, value: string | undefined, options: { value: string; label: string }[], on: (v: string | undefined) => void, width = 170) =>
    <Select allowClear showSearch optionFilterProp="label" aria-label={label} placeholder={label} style={{ width }} value={value} options={options} onChange={on} />;
  const counted = (n: number, what: string) => `${n} ${n === 1 ? what.replace(/s$/, "") : what}`;
  return (
    <>
      <Space wrap className="no-print" style={{ margin: "4px 0 12px" }}>
        {pick("Last ended month", f.period ?? f.fy, [...yearsOf(months).map((y) => ({ value: y, label: `Year 20${y.slice(0, 2)}-${y.slice(2)}` })), ...months.map((m) => ({ value: m, label: shortMonth(m) }))],
          (v) => set({ period: v?.includes("-") ? v : undefined, fy: v && !v.includes("-") ? v : undefined }))}
        <Input.Search allowClear aria-label="Supplier" placeholder="Supplier or GSTIN" style={{ width: 200 }} maxLength={100} onSearch={(v) => set({ supplier: v.trim() })} />
        {pick("State", f.state, states, (v) => set({ state: v }))}
        {pick("Source", f.source, Object.entries(SOURCE_NAME).map(([value, label]) => ({ value, label })), (v) => set({ source: v }))}
        {pick("GSTR-2B result", f.result, [{ value: "none", label: "Not in a GSTR-2B" }, ...["exact", "difference", "probable", "amended", "later", "duplicate"].map((value) => ({ value, label: RESULT_2B[value].label }))], (v) => set({ result: v }))}
      </Space>
      {error ? <Alert type="error" showIcon message={errorMessage(error)} /> : null}
      {data && <Row gutter={[12, 12]}>{data.cards.map((c) => CARDS[c.key] && (
        <Col key={c.key} xs={12} md={8} xl={6}><Link to={cardLink(c.key, data.months, f)}><Tooltip title={CARDS[c.key].help}>
          <Card size="small" hoverable><div style={{ fontSize: 12, color: "#64748b" }}>{CARDS[c.key].title}</div>
            <div style={{ fontSize: 18, fontWeight: 700 }}>{c.amount != null ? money(c.amount) : c.count}</div>
            <div style={{ fontSize: 12, color: "#64748b" }}>{c.amount != null && CARDS[c.key].count ? counted(c.count, CARDS[c.key].count) : "\u00a0"}</div></Card>
        </Tooltip></Link></Col>))}</Row>}
      {data?.unread && <p style={{ fontSize: 12, color: "#64748b" }}>With a filter on suppliers, the shop's own return is not shown.</p>}
      <p style={{ fontSize: 12, color: "#64748b", marginTop: 8 }}>The first cards show how the register stands today. “Claimed”, “GST on sales” and “GST to pay in cash” belong to {data?.months.map(shortMonth).join(", ") || "the chosen month"}.</p>
    </>
  );
}
