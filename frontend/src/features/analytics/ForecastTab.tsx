/**
 * Forecast & Suggestions (ERP-DEV-098 Phase 4; docs/ANALYTICS_MODULE.md §5). Read-only: everything comes
 * from GET /analytics/forecast, as of yesterday, from complete days and weeks only. An estimate is
 * shown only once its minimum history exists; until then its card says what it needs and from when.
 * Every number is the server's (plain arithmetic, no AI); this file only lays them out.
 */
import { useState } from "react";
import { Alert, Button, Card, Col, Collapse, Row, Space, Table, Tag, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import axios from "axios";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { BRAND } from "@/theme";
import { LineChart } from "@/components/charts/LineChart";
import {
  fetchForecast, fetchForecastNow, fetchInsightsNow, useForecast, useInsights, type Forecast, type Quality, type Waiting,
} from "./api";
import { InsightsPanel } from "./InsightsPanel";
import {
  CONFIDENCE_TEXT, aboutDays, dmy, forecastDetails, forecastProblem, inr, monthLabel, noSaleText, rangeText,
  reliabilityText, shortInr, stockSignals, waitingText, weekLabel,
} from "./analyticsRules";

function problemOf(err: unknown) {
  const res = axios.isAxiosError(err) ? err.response : undefined;
  const reason = (res?.data as { details?: { reason?: string } } | undefined)?.details?.reason;
  return forecastProblem({ status: res?.status, reason, message: errorMessage(err) });
}

const MUTED = "#64748b";
const small = { fontSize: 12 } as const;
const CONF_COLOR: Record<string, string> = { high: "green", medium: "blue", low: "gold", withheld: "default" };
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function Conf({ q }: { q: { confidence: string } }) {
  return <Tag color={CONF_COLOR[q.confidence]} style={{ marginInlineStart: 6 }}>{CONFIDENCE_TEXT[q.confidence]}</Tag>;
}

function Note({ children }: { children: React.ReactNode }) {
  return <Typography.Paragraph type="secondary" style={{ ...small, margin: "6px 0 0" }}>{children}</Typography.Paragraph>;
}

/** Technical detail, kept one click away from the owner's main message. */
function Details({ label, lines }: { label: string; lines: React.ReactNode[] }) {
  return (
    <Collapse size="small" ghost style={{ marginTop: 6 }} items={[{
      key: "d", label: <span style={small}>{label}</span>,
      children: <ul style={{ ...small, color: MUTED, margin: 0, paddingInlineStart: 18 }}>
        {lines.map((x, i) => <li key={i} style={{ marginBottom: 4 }}>{x}</li>)}</ul>,
    }]} />
  );
}

function WaitingCard({ w }: { w: Waiting }) {
  return (
    <Card size="small" style={{ height: "100%", background: "#f8fafc" }}
      title={<>{w.title}<Tag style={{ marginInlineStart: 6 }}>{w.state === "waiting" ? "Waiting for history" : "Not available yet"}</Tag></>}>
      <Typography.Text type="secondary" style={small}>{waitingText(w)}</Typography.Text>
    </Card>
  );
}

function EstimateCard({ title, value, range, q, what = "sales", children }: {
  title: string; value: string; range: string; q: Quality; what?: "sales" | "bills"; children?: React.ReactNode;
}) {
  const withheld = q.confidence === "withheld";
  return (
    <Card size="small" style={{ height: "100%" }} title={<>{title}<Conf q={q} /></>}>
      {!withheld && <>
        <div style={{ fontSize: 20, fontWeight: 700, color: BRAND.ink }}>About {value}</div>
        {range && <Typography.Text type="secondary" style={small}>{range}</Typography.Text>}
        {children}
      </>}
      <Typography.Paragraph style={{ margin: "6px 0 0" }}>{reliabilityText(q, what)}</Typography.Paragraph>
      <Details label="How was this estimate calculated?" lines={forecastDetails(q, what)} />
    </Card>
  );
}

function Estimates({ f }: { f: Forecast }) {
  const cards: React.ReactNode[] = [];
  const nd = f.next_days;
  if (nd) {
    const quiet = noSaleText(nd.days);
    cards.push(
      <EstimateCard key="sales7" title={`Sales, next 7 days (${dmy(nd.date_from)} to ${dmy(nd.date_to)})`}
        value={inr(nd.sales.value)} range={rangeText(nd.sales, inr)} q={nd.sales_quality}>
        {quiet && <Note>{quiet}</Note>}
      </EstimateCard>,
      <EstimateCard key="bills7" title="Bills, next 7 days" value={`${nd.bills.value} bills`}
        range={rangeText(nd.bills, (v) => `${v} bills`)} q={nd.bills_quality} what="bills" />);
  }
  if (f.next_weeks) {
    const nw = f.next_weeks;
    cards.push(
      <EstimateCard key="weeks" title="Sales, next 4 weeks" value={inr(nw.total)} range="" q={nw.quality}>
        {nw.weeks.map((w) => (
          <div key={w.week_start} style={small}>{weekLabel(w.week_start, w.week_end)}: about {inr(w.sales.value)}
            {rangeText(w.sales, shortInr) && <span style={{ color: MUTED }}> ({rangeText(w.sales, shortInr)})</span>}</div>
        ))}
      </EstimateCard>);
  }
  if (f.next_months) {
    const nm = f.next_months;
    cards.push(
      <EstimateCard key="months" title="Sales, next 1–3 months" value={inr(nm.months[0].sales.value)}
        range={`${monthLabel(nm.months[0].month)}; ${rangeText(nm.months[0].sales, shortInr)}`} q={nm.quality}>
        {nm.months.slice(1).map((m) => <div key={m.month} style={small}>{monthLabel(m.month)}: about {inr(m.sales.value)}</div>)}
      </EstimateCard>);
  }
  if (f.seasons) {
    cards.push(
      <Card key="seasons" size="small" style={{ height: "100%" }} title="Busier and quieter months">
        {f.seasons.map((s) => (
          <Tag key={s.month} color={Number(s.factor) >= 1.15 ? "green" : Number(s.factor) <= 0.85 ? "default" : "blue"}>
            {MONTH_NAMES[s.month - 1]} ×{s.factor}</Tag>
        ))}
        <Note>Each month compared with an average month over {f.complete_months} months of records: ×1.30 means about 30%
          busier than usual, ×0.85 about 15% quieter.</Note>
      </Card>);
  }
  if (f.categories) {
    cards.push(
      <Card key="cats" size="small" style={{ height: "100%" }} title="Expected demand by category, next 4 weeks">
        {f.categories.length === 0 ? <Typography.Text type="secondary">No category sold in the last 12 weeks.</Typography.Text>
          : f.categories.map((c) => (
            <div key={c.category}>{c.category}: {c.expected_pieces === null
              ? <span style={{ color: MUTED }}>not enough recent sales to estimate</span>
              : <>about <b>{c.expected_pieces}</b> pieces, roughly {inr(c.value_allocation ?? 0)} of the expected sales</>}
              <span style={{ color: MUTED, ...small }}> · {c.pieces_12w} sold in the last 12 weeks</span></div>))}
        <Note>The ₹ figure is an estimated value allocation: the shop's expected sales for the next 4 weeks, shared out by
          each category's share of recent sales. It is not a separate forecast for each category.</Note>
        <Details label="How are these worked out?" lines={[
          "Pieces: the category's pieces sold in the last 12 complete weeks, scaled by how the next 4 weeks are expected to compare with those 12 weeks.",
          "₹ allocation: the category's share of item value in those 12 weeks (after item discounts, before bill discounts and GST) × the 4-week sales estimate.",
          "A category needs at least 30 pieces sold in 12 weeks for an estimate; below that the pattern is too uncertain.",
          "These figures are never more reliable than the 4-week sales estimate they come from.",
        ]} />
      </Card>);
  }
  const waits = f.waiting.filter((w) => w.state === "waiting" && w.key !== "stock" && w.key !== "slow_moving");
  return (
    <Row gutter={[12, 12]}>
      {cards.map((c, i) => <Col key={i} xs={24} md={12} xl={8}>{c}</Col>)}
      {waits.map((w) => <Col key={w.key} xs={24} md={12} xl={8}><WaitingCard w={w} /></Col>)}
    </Row>
  );
}

function Weekly({ f }: { f: Forecast }) {
  const weeks = f.weekly;
  const ahead = f.next_weeks?.weeks ?? [];
  if (weeks.length === 0) return null;
  const n = weeks.length + ahead.length;
  const actual = [...weeks.map((w) => Number(w.sales)), ...ahead.map(() => null)];
  const est = [...weeks.map((_, i) => (i === weeks.length - 1 && ahead.length ? Number(weeks[i].sales) : null)),
    ...ahead.map((w) => Number(w.sales.value))];
  const labels = [...weeks.map((w) => [w.week_start, w.week_end]), ...ahead.map((w) => [w.week_start, w.week_end])];
  return (
    <Row style={{ marginTop: 12 }}><Col xs={24} lg={12}>
    <Card size="small" title="Sales by complete week">
      <LineChart ariaLabel="Net sales by complete week" firstLabel={dmy(labels[0][0])} lastLabel={dmy(labels[n - 1][1])}
        series={[{ points: est, dashed: true, color: "#94a3b8", label: "Estimate" }, { points: actual, label: "Net sales" }]}
        describe={(i) => i < weeks.length
          ? `${weekLabel(labels[i][0], labels[i][1])}: ${inr(weeks[i].sales)}, ${weeks[i].bills} bill(s)`
          : `${weekLabel(labels[i][0], labels[i][1])}: estimate about ${inr(ahead[i - weeks.length].sales.value)}`} />
      <Note>Weekly sales before GST, Monday to Sunday. {ahead.length ? "The dashed line shows the expected sales for the next 4 weeks." : ""}</Note>
    </Card>
    </Col></Row>
  );
}

function StockOutlook({ f }: { f: Forecast }) {
  const s = f.stock;
  const wait = f.waiting.find((w) => w.key === "stock");
  const slowWait = f.waiting.find((w) => w.key === "slow_moving");
  if (!s) return null;
  const TONE = { low: "red", slow: "gold", info: "default" } as const;
  return (
    <Card size="small" style={{ marginTop: 12 }}
      title={<>Stock outlook{s.state === "early" && <Tag color="gold" style={{ marginInlineStart: 6 }}>Early: under 12 weeks of sales</Tag>}</>}>
      <Table size="small" pagination={false} rowKey="category" dataSource={s.rows} scroll={{ x: true }}
        columns={[
          { title: "Category", dataIndex: "category" },
          { title: "In stock", dataIndex: "in_stock", align: "right" },
          { title: "Reserved for orders", dataIndex: "reserved", align: "right", render: (v: number) => v || "" },
          { title: "Available to sell", dataIndex: "available", align: "right" },
          { title: s.weeks_used ? `Sold in last ${s.weeks_used} weeks` : "Sold", dataIndex: "sold", align: "right",
            render: (v: number, r) => (r.pace === "waiting" ? "" : v) },
          { title: `Needed for ${s.cover_target_days} days`, dataIndex: "needed_for_target", align: "right",
            render: (v: string, r) => (r.pace === "ok" ? `about ${Math.round(Number(v))}` : "") },
          { title: "Stock lasts about", dataIndex: "days_of_cover", align: "right", render: (v: string | null) => aboutDays(v) },
          { title: "Last sale", dataIndex: "last_sale", render: (v: string | null) => <span style={{ whiteSpace: "nowrap" }}>{v ? dmy(v) : "None since go-live"}</span> },
          { title: "What to look at", key: "sig", render: (_: unknown, r) => stockSignals(r, s.cover_target_days, s.slow_moving_days)
            .map((x) => <Tag key={x.text} color={TONE[x.tone]} style={{ whiteSpace: "normal", marginBottom: 2 }}>{x.text}</Tag>) },
        ]} />
      <Note>
        "Stock lasts about" is how long the pieces available to sell would last at the recent selling pace. A warning
        appears when stock may last under {s.cover_target_days} days, and slow-moving signals appear once Silvix has
        {" "}{s.slow_moving_days} days of records. These are pointers to look at, not certainties.
        {wait && <> {waitingText(wait)}</>}{slowWait && <> Slow-moving signals: {waitingText(slowWait)}</>}
      </Note>
      <Details label="How is this worked out?" lines={[
        "Available to sell = pieces in stock, less pieces reserved for customer orders.",
        `Selling pace = pieces sold from open stock in the last ${s.weeks_used || "few"} complete week(s), per day; deliveries of customer orders are not counted. Shown once at least 10 pieces were sold.`,
        `Needed for ${s.cover_target_days} days = the selling pace × ${s.cover_target_days} days.`,
        `Stock may run low: the available pieces would last under ${s.cover_target_days} days at that pace.`,
        `No sale recorded in the last ${s.slow_moving_days} days: no piece of the category sold on any bill for ${s.slow_moving_days} days.`,
        `Pieces in stock for ${s.slow_moving_days} days or more: shown when that is more than 30% of the available pieces. Each piece counts from its inward date, or from Silvix go-live if it came in earlier.`,
        "More than six months to sell: the available pieces would last over 182 days at the recent pace.",
      ]} />
    </Card>
  );
}

export function ForecastTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const query = useForecast();
  const insights = useInsights();
  const [refreshing, setRefreshing] = useState(false);
  const [refreshError, setRefreshError] = useState<unknown>(null);
  const [insightsError, setInsightsError] = useState<unknown>(null);
  const err = refreshError ?? query.error;
  const problem = err ? problemOf(err) : null;
  // Figures that no longer reconcile are not left on screen after a failed Refresh.
  const f = problem && !problem.reconciled ? undefined : query.data;
  const refreshInsights = async () => {
    try {
      qc.setQueryData(["analytics-insights"], await fetchInsightsNow());
      setInsightsError(null);
      return true;
    } catch (e) {
      setInsightsError(e);
      return false;
    }
  };
  const refreshForecast = async (now: boolean) => {
    try {
      qc.setQueryData(["analytics-forecast"], now ? await fetchForecastNow() : await fetchForecast());
      setRefreshError(null);
    } catch (e) {
      setRefreshError(e);
    }
  };
  // With inventory:read the forecast and the suggestions share one stock outlook: the suggestions'
  // Refresh recalculates it, and the forecast then reads that result (never calculated twice).
  const refresh = async () => {
    setRefreshing(true);
    try {
      if (can("inventory:read")) await refreshForecast(!(await refreshInsights()));
      else await Promise.all([refreshInsights(), refreshForecast(true)]);
    } finally {
      setRefreshing(false);
    }
  };
  const later = f?.waiting.filter((w) => w.state === "not_available") ?? [];
  return (
    <div>
      <Space wrap style={{ marginBottom: 12, justifyContent: "space-between", width: "100%" }}>
        <Typography.Text type="secondary">
          {f ? <>As of {dmy(f.as_of)} · records since {f.records_start ? dmy(f.records_start) : "—"} · {f.complete_weeks} complete
            week(s), {f.bills_in_weeks} bill(s) in them</> : "Forecast"}
        </Typography.Text>
        <Button icon={<ReloadOutlined />} loading={refreshing || query.isFetching || insights.isFetching} onClick={refresh}>Refresh</Button>
      </Space>
      <InsightsPanel data={insightsError ? undefined : insights.data} error={insightsError ?? insights.error}
        loading={insights.isLoading} />
      {problem && <Alert type={problem.type} showIcon message={problem.message} description={problem.description} style={{ marginBottom: 12 }} />}
      {query.isLoading && <Card loading />}
      {f && <>
        <Alert type="info" showIcon style={{ marginBottom: 12 }}
          message="These estimates come only from the shop's own sales records, up to yesterday."
          description="They do not know about upcoming festivals, weddings or large one-off orders, and the silver rate is not predicted. Each estimate appears once there is enough history; until then its card says when." />
        <Estimates f={f} />
        <Weekly f={f} />
        {can("inventory:read") && <StockOutlook f={f} />}
        <Card size="small" title="Coming later" style={{ marginTop: 12 }}>
          {f.waiting.filter((w) => w.state === "waiting").map((w) => (
            <div key={w.key} style={small}><b>{w.title}</b>: {w.available_from ? `from ${dmy(w.available_from)}` : "after the first bill"}</div>))}
          {later.map((w) => <div key={w.key} style={small}><b>{w.title}</b>: {waitingText(w)}</div>)}
        </Card>
      </>}
    </div>
  );
}
