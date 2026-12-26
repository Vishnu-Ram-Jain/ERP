import { useState } from "react";
import { Button, Card, Space } from "antd";
import { useAuth } from "@/core/auth";
import { useCreditOf } from "./creditApi";
import { CREDIT_STATE, NEXT_STEP, RESULT_2B } from "./creditRules";
import { CreditDrawer, TextTag } from "./CreditRegister";
import { money } from "./gstKit";
import { shortMonth } from "./returnRules";

/** What became of the GST of one purchase, silver entry or GST bill. Nothing when it has no credit record. */
export function CreditCard({ source, id }: { source: "purchase" | "silver" | "bill"; id: number | null | undefined }) {
  const { can } = useAuth();
  const { data: d } = useCreditOf(source, id, can("gst:read"));
  const [open, setOpen] = useState(false);
  if (!d) return null;
  return (
    <Card size="small" title="Input credit" style={{ marginBottom: 12 }} extra={<Button size="small" onClick={() => setOpen(true)}>Open</Button>}>
      <Space wrap>
        <TextTag of={NEXT_STEP[d.row.state]} />
        {Object.keys(CREDIT_STATE).filter((k) => Number(d.states[k]?.total)).map((k) => <span key={k}>{CREDIT_STATE[k].label} <b>{money(d.states[k].total)}</b></span>)}
        {d.row.match_result && <TextTag of={RESULT_2B[d.row.match_result]} more={d.row.match_period ? ` · GSTR-2B ${shortMonth(d.row.match_period)}` : ""} />}
        {d.row.waiting_for && <span style={{ color: "#64748b" }}>{d.row.waiting_for}</span>}
      </Space>
      {open && <CreditDrawer id={d.row.id} onClose={() => setOpen(false)} />}
    </Card>
  );
}
