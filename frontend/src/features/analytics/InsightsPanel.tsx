/**
 * Suggestions: Going well / Needs attention (ERP-DEV-098 Phase 5; docs/ANALYTICS_MODULE.md §9). Read-only:
 * everything comes from GET /analytics/insights, which decides every insight and holds only what this user's
 * permissions allow. This panel loads on its own: the rest of the Forecast tab does not wait for it.
 * Plain rules on the shop's own records, no AI.
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Col, Row, Space, Tag, Typography } from "antd";
import axios from "axios";
import { BRAND } from "@/theme";
import type { Insights } from "./api";
import {
  INSIGHTS_NOTE, INSIGHTS_VISIBLE, INSIGHTS_WITHHELD_TEXT, NA8_BASIS_TEXT, RULE_TITLE, dmy, hideInsight, insightText,
  insightTitle, insightWaitingText, insightsProblem, isHidden, pruneHidden, type HiddenInsights, type InsightCardData,
} from "./analyticsRules";

const HIDDEN_KEY = "silvix.analytics.hiddenInsights";
const MUTED = "#64748b";
const small = { fontSize: 12 } as const;

/** The cards hidden in this browser ("Hide for 4 weeks"). */
export function readHidden(): HiddenInsights {
  try {
    const v = JSON.parse(localStorage.getItem(HIDDEN_KEY) ?? "{}");
    return v && typeof v === "object" ? v as HiddenInsights : {};
  } catch {
    return {};
  }
}

function saveHidden(h: HiddenInsights) {
  localStorage.setItem(HIDDEN_KEY, JSON.stringify(h));
}

function InsightCard({ c, onHide }: { c: InsightCardData; onHide?: () => void }) {
  const multi = new Set(c.lines.map((l) => l.rule)).size > 1 || c.key.split(":")[1] === "category";
  return (
    <Card size="small" style={{ marginBottom: 8 }}
      title={<span style={{ fontSize: 13 }}>{insightTitle(c)}</span>}
      extra={onHide && <Button type="link" size="small" onClick={onHide}>Hide for 4 weeks</Button>}>
      {c.lines.map((l, i) => (
        <div key={i} style={{ ...small, marginBottom: 4 }}>
          <Tag color={l.kind === "estimate" ? "gold" : "blue"} style={{ fontSize: 11 }}>
            {l.kind === "estimate" ? "Estimate" : "Fact"}</Tag>
          {multi && <b>{RULE_TITLE[l.rule]}: </b>}
          {insightText(l).join(" ")}
        </div>))}
      {c.rule === "NA8" && <div style={{ ...small, color: MUTED }}>{NA8_BASIS_TEXT}</div>}
      {c.customers && c.customers.length > 0 && (
        <div style={{ ...small, marginTop: 4 }}>
          {c.customers.map((x) => (
            <div key={x.customer_id}>
              <Link to={`/customers/${x.customer_id}`}>{x.name}</Link> ({x.code}) · last purchase {dmy(x.last_purchase)}
              {x.last_activity !== x.last_purchase && <> · last activity {dmy(x.last_activity)}</>}
            </div>))}
          {c.more_customers > 0 && <div style={{ color: MUTED }}>and {c.more_customers} more</div>}
        </div>)}
    </Card>
  );
}

function Column({ title, color, cards, today, hidden, onHide }: {
  title: string; color: string; cards: InsightCardData[]; today: string; hidden: HiddenInsights;
  onHide: (key: string) => void;
}) {
  const [more, setMore] = useState(false);
  const shown = cards.filter((c) => !isHidden(hidden, c.key, today));
  const list = more ? shown : shown.slice(0, INSIGHTS_VISIBLE);
  return (
    <div>
      <Typography.Text strong style={{ color }}>{title} ({shown.length})</Typography.Text>
      <div style={{ marginTop: 6 }}>
        {shown.length === 0 && <div style={{ ...small, color: MUTED }}>Nothing to show.</div>}
        {list.map((c) => <InsightCard key={c.key} c={c} onHide={() => onHide(c.key)} />)}
        {shown.length > INSIGHTS_VISIBLE && (
          <Button type="link" size="small" onClick={() => setMore(!more)}>
            {more ? "Show fewer" : `Show ${shown.length - INSIGHTS_VISIBLE} more`}</Button>)}
      </div>
    </div>
  );
}

export function InsightsPanel({ data, error, loading }: { data?: Insights; error: unknown; loading: boolean }) {
  const [hidden, setHidden] = useState<HiddenInsights>(() => readHidden());
  const today = data?.today ?? "";
  const update = (h: HiddenInsights) => {
    const next = today ? pruneHidden(h, today) : h;
    saveHidden(next);
    setHidden(next);
  };
  const hiddenCards = data ? [...data.going_well, ...data.needs_attention].filter((c) => isHidden(hidden, c.key, today)) : [];
  const [showHidden, setShowHidden] = useState(false);
  const problem = error ? insightsProblem(axios.isAxiosError(error) ? error.response?.status : undefined) : null;
  return (
    <Card size="small" title="Suggestions" style={{ marginBottom: 12 }} loading={loading && !data}>
      {problem && <Alert type={problem.type} showIcon message={problem.message} />}
      {data && !problem && <>
        <Typography.Paragraph type="secondary" style={{ ...small, marginTop: 0 }}>
          The last 4 complete weeks ({dmy(data.windows.latest_from)} to {dmy(data.windows.latest_to)}) compared with the 4
          weeks before ({dmy(data.windows.earlier_from)} to {dmy(data.windows.earlier_to)}), and the current position.
          {" "}{INSIGHTS_NOTE}
        </Typography.Paragraph>
        {data.withheld && <Alert type="warning" showIcon style={{ marginBottom: 8 }} message={INSIGHTS_WITHHELD_TEXT} />}
        <Row gutter={[16, 8]}>
          <Col xs={24} md={12}>
            <Column title="Going well" color={BRAND.primary} cards={data.going_well} today={today} hidden={hidden}
              onHide={(k) => update(hideInsight(hidden, k, today))} />
          </Col>
          <Col xs={24} md={12}>
            <Column title="Needs attention" color="#b42318" cards={data.needs_attention} today={today} hidden={hidden}
              onHide={(k) => update(hideInsight(hidden, k, today))} />
          </Col>
        </Row>
        {hiddenCards.length > 0 && (
          <Space direction="vertical" size={4} style={{ width: "100%", marginTop: 4 }}>
            <Button type="link" size="small" style={{ padding: 0 }} onClick={() => setShowHidden(!showHidden)}>
              {showHidden ? "Hide the hidden cards" : `${hiddenCards.length} hidden in this browser: show`}</Button>
            {showHidden && hiddenCards.map((c) => (
              <div key={c.key} style={small}>
                {insightTitle(c)} · hidden until {dmy(hidden[c.key])}{" "}
                <Button type="link" size="small" onClick={() => {
                  const next = { ...hidden };
                  delete next[c.key];
                  update(next);
                }}>Show again</Button>
              </div>))}
          </Space>)}
        {data.waiting.length > 0 && (
          <div style={{ ...small, color: MUTED, marginTop: 8 }}>
            <b>Coming later</b>
            {data.waiting.map((w) => <div key={w.key}>{insightWaitingText(w)}</div>)}
          </div>)}
      </>}
    </Card>
  );
}
