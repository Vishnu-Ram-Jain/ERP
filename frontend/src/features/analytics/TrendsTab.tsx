/**
 * Business Trends (ERP-DEV-098 Phases 1–3; docs/ANALYTICS_MODULE.md §2–§4). Read-only: everything comes
 * from GET /analytics/trends, whose money figures are the Reports figures of the same period. A
 * figure is compared with the previous period only when the history supports it; otherwise the
 * screen says why. Nothing here is an estimate.
 */
import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, Col, DatePicker, Row, Segmented, Space, Tag, Typography } from "antd";
import { ReloadOutlined } from "@ant-design/icons";
import { useQueryClient } from "@tanstack/react-query";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { BRAND } from "@/theme";
import { BarList, type BarRow } from "@/components/charts/BarList";
import { LineChart } from "@/components/charts/LineChart";
import { fetchTrendsNow, useInsights, useTrends, type Trends } from "./api";
import { readHidden } from "./InsightsPanel";
import { TrendsSections } from "./TrendsSections";
import {
  TREND_BASIS, TREND_PERIOD_OPTIONS, changeLabel, comparisonNote, dmy, headline, inr, insightCounts, periodLabel,
  profitCoverage, shortInr, trendRange,
  type Figure, type TrendPeriod,
} from "./analyticsRules";

const MUTED = "#64748b";
const TONE = { up: BRAND.primary, down: "#b42318", same: MUTED };

function KpiCard({ title, value, figure, show, none, meaning }: {
  title: string; value: string; figure?: Figure; show?: (v: string | number) => string; none?: string; meaning: string;
}) {
  const change = figure && show ? changeLabel(figure, show) : null;
  return (
    <Card size="small" style={{ height: "100%" }}>
      <Typography.Text type="secondary" style={{ fontSize: 13 }}>{title}</Typography.Text>
      <div style={{ fontSize: 20, fontWeight: 700, color: BRAND.ink, margin: "2px 0" }}>{value}</div>
      <div style={{ fontSize: 13, fontWeight: 600, color: change ? TONE[change.tone] : MUTED, minHeight: 18 }}>
        {change ? change.text : none}
      </div>
      <div style={{ fontSize: 12, color: MUTED, marginTop: 4, lineHeight: 1.35 }}>{meaning}</div>
    </Card>
  );
}

export function TrendsTab() {
  const { can } = useAuth();
  const qc = useQueryClient();
  const today = dayjs().format("YYYY-MM-DD");
  const [period, setPeriod] = useState<TrendPeriod>("month");
  const [custom, setCustom] = useState<[string | null, string | null]>([null, null]);
  const [refreshing, setRefreshing] = useState(false);
  const range = trendRange(period, today, custom);
  const basis = TREND_BASIS[period];
  const query = useTrends(range.ok ? { from: range.from, to: range.to } : null, basis);
  const t = query.data;
  // P2: the suggestion counts only when the Forecast tab has already loaded them (no request from here).
  const insights = useInsights(false).data;
  const counts = insights ? insightCounts(insights, readHidden()) : null;

  const refresh = async () => {
    if (!range.ok) return;
    setRefreshing(true);
    try {
      qc.setQueryData(["analytics-trends", range.from, range.to, basis], await fetchTrendsNow({ from: range.from, to: range.to }, basis));
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div>
      <Space wrap style={{ marginBottom: 12 }}>
        <Segmented value={period} options={TREND_PERIOD_OPTIONS} onChange={(v) => setPeriod(v as TrendPeriod)} />
        {period === "custom" && (
          <DatePicker.RangePicker format="DD-MM-YYYY" allowEmpty={[true, true]}
            disabledDate={(d) => d.isAfter(dayjs(), "day")}
            value={[custom[0] ? dayjs(custom[0]) : null, custom[1] ? dayjs(custom[1]) : null]}
            onChange={(v) => setCustom([v?.[0]?.format("YYYY-MM-DD") ?? null, v?.[1]?.format("YYYY-MM-DD") ?? null])} />
        )}
        <Button icon={<ReloadOutlined />} loading={refreshing || query.isFetching} disabled={!range.ok} onClick={refresh}>Refresh</Button>
        {t && <Typography.Text type="secondary">
          {periodLabel(t.date_from, t.date_to)}
          {t.comparison.state === "ok" && <> · compared with {periodLabel(t.comparison.date_from, t.comparison.date_to)}</>}
        </Typography.Text>}
        {t?.coverage.records_start && <Tag>Records since {dmy(t.coverage.records_start)} · {t.coverage.days} day{t.coverage.days === 1 ? "" : "s"}</Tag>}
        {t && <Typography.Text type="secondary" style={{ fontSize: 12 }}>Figures as of {dayjs(t.generated_at).format("HH:mm")}</Typography.Text>}
      </Space>
      {can("sale:read") && (
        <Typography.Paragraph type="secondary" style={{ fontSize: 12, marginTop: -4 }}>
          {counts ? <>Suggestions: {counts.goingWell} going well, {counts.needsAttention} need{counts.needsAttention === 1 ? "s" : ""} attention · </> : null}
          <Link to="/?tab=forecast">{counts ? "See them" : "See the suggestions"} on Forecast &amp; Suggestions</Link>
        </Typography.Paragraph>)}
      {!range.ok && <Alert type="warning" showIcon message={range.message} style={{ marginBottom: 12 }} />}
      {query.error && <Alert type="error" showIcon message={errorMessage(query.error)} style={{ marginBottom: 12 }} />}
      {t && <TrendsBody t={t} canOutstanding={can("sale:read")} />}
      {query.isLoading && <Card loading />}
    </div>
  );
}

function TrendsBody({ t, canOutstanding }: { t: Trends; canOutstanding: boolean }) {
  const s = t.sales;
  const note = comparisonNote(t.comparison, t.coverage);
  const text = headline(t);
  if (!s) {
    return (
      <>
        <Typography.Paragraph type="secondary">Your permissions do not include sales, so sales figures are not shown.</Typography.Paragraph>
        <TrendsSections t={t} />
      </>
    );
  }
  const none = t.comparison.state === "too_few" ? "Too few sales to compare" : t.comparison.state === "no_history" ? "No comparison yet" : undefined;
  const count = (v: string | number) => String(v);
  const cats: BarRow[] = s.categories.map((c) => {
    const ch = c.comparable ? changeLabel({ value: c.value, previous: c.previous_value, change_pct: c.change_pct, direction: c.direction }, shortInr) : null;
    return {
      key: c.category, label: c.category, value: Number(c.value), figure: shortInr(c.value),
      note: ch ? <b style={{ color: TONE[ch.tone] }}>{ch.tone === "same" ? "≈" : ch.text.split(" (")[0]}</b> : null,
    };
  });
  if (Number(s.category_adjustment) !== 0) {
    cats.push({ key: "__adj", label: "Bill discounts and adjustments", value: Number(s.category_adjustment), figure: shortInr(s.category_adjustment) });
  }
  const days = s.daily;
  const prev = s.previous_daily;
  const modes: BarRow[] = s.collections.filter((m) => Number(m.net) !== 0)
    .map((m) => ({ key: m.mode, label: m.mode, value: Number(m.net), figure: inr(m.net) }));

  return (
    <>
      {text && <Card size="small" style={{ marginBottom: 12, fontSize: 16 }}>{text}</Card>}
      {note && <Typography.Paragraph type="secondary" style={{ fontSize: 13 }}>{note}</Typography.Paragraph>}
      <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
        <Col xs={12} md={8} xl={4}><KpiCard title="Net sales" value={inr(s.net_sales.value ?? 0)} figure={s.net_sales} show={inr} none={none}
          meaning={`Customer and dealer bills, after discounts, before GST. Cancelled bills are left out.${t.profit ? ` Discounts given: ${inr(s.discount.value ?? 0)}${s.discount_share_pct ? ` (${s.discount_share_pct}%)` : ""}, coupons included.` : ""}`} /></Col>
        <Col xs={12} md={8} xl={4}><KpiCard title="Bills" value={String(s.bills.value)} figure={s.bills} show={count} none={none}
          meaning={`Customer and dealer bills. ${s.items.value} item${s.items.value === 1 ? "" : "s"} sold${Number(s.weight_sold) > 0 ? `, ${Number(s.weight_sold).toLocaleString("en-IN", { minimumFractionDigits: 3 })} g` : ""}.`} /></Col>
        <Col xs={12} md={8} xl={4}><KpiCard title="Average bill" value={s.average_bill.value ? inr(s.average_bill.value) : "—"} figure={s.average_bill} show={inr} none={none}
          meaning={`Net sales ÷ bills, customer bills only (${s.customer_bills}).`} /></Col>
        {t.profit ? (
          <Col xs={12} md={8} xl={4}><KpiCard title="Gross profit on bills with known cost" value={inr(t.profit.gross_profit.value ?? 0)}
            figure={t.profit.gross_profit} show={inr}
            none={t.profit.is_complete ? none : "Not compared: some bills have no known cost"}
            meaning={`${profitCoverage(t.profit)}${t.profit.gross_margin_pct ? ` Margin ${t.profit.gross_margin_pct}%.` : ""}`} /></Col>
        ) : (
          <Col xs={12} md={8} xl={4}><KpiCard title="Discounts given" value={inr(s.discount.value ?? 0)} figure={s.discount} show={inr} none={none}
            meaning={s.discount_share_pct ? `${s.discount_share_pct}% of sales before discount; coupons included.` : "Coupons included."} /></Col>
        )}
        <Col xs={12} md={8} xl={4}><KpiCard title="Money collected" value={inr(s.money_collected.value ?? 0)} figure={s.money_collected} show={inr} none={none}
          meaning="Money received in the period on bills, dealer transactions and order advances, less refunds (by payment date), as on Summary." /></Col>
        <Col xs={12} md={8} xl={4}><KpiCard title="To collect" value={inr(s.to_collect.receivable)} none={`As of ${dmy(s.to_collect.as_of)}`}
          meaning={`Owed by ${s.to_collect.customers_owing} customer(s) on bills; ${inr(s.to_collect.overdue)} overdue on ${s.to_collect.overdue_bills} bill(s).`} /></Col>
      </Row>
      <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
        <Col xs={24} lg={14}>
          <Card size="small" title="Sales each day" style={{ height: "100%" }}
            extra={<Link to="/reports/sales">Sales Report</Link>}>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Net sales before GST. {prev ? "Solid line: this period. Dashed line: the previous period, day by day." : "Days before the first Silvix bill are not drawn."}
            </Typography.Paragraph>
            <LineChart
              ariaLabel="Net sales for each day of the period"
              series={[
                ...(prev ? [{ label: "previous", points: prev.map((p) => (p.net_sales === null ? null : Number(p.net_sales))), color: MUTED, dashed: true }] : []),
                { label: "current", points: days.map((p) => (p.net_sales === null ? null : Number(p.net_sales))) },
              ]}
              firstLabel={dmy(days[0].date)} lastLabel={dmy(days[days.length - 1].date)}
              describe={(i) => {
                const p = days[i];
                if (!p) return "";
                if (p.net_sales === null) return `${dmy(p.date)}: before the first Silvix bill`;
                const q = prev?.[i];
                return `${dmy(p.date)}: ${inr(p.net_sales)} from ${p.bills} bill(s)${q && q.net_sales !== null ? ` · ${dmy(q.date)}: ${inr(q.net_sales)}` : ""}`;
              }} />
          </Card>
        </Col>
        <Col xs={24} lg={10}>
          <Card size="small" title="Where the sales came from" style={{ height: "100%" }}
            extra={<Link to="/sales/sold-items">Sold Items</Link>}>
            <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
              Item value by category. Repairs are shown apart (no stock). Bill-level discounts are their own line, so the bars add up to net sales.
              {t.comparison.state === "ok" && " A change is shown for categories with at least 10 pieces in both periods; ≈ means about the same."}
            </Typography.Paragraph>
            <BarList rows={cats} empty="No sales in this period" />
          </Card>
        </Col>
      </Row>
      <Row gutter={[12, 12]}>
        <Col xs={24} lg={12}>
          <Card size="small" title="Money collected, by mode" style={{ height: "100%" }}
            extra={<Link to="/reports/day-book">Day Book</Link>}>
            <BarList rows={modes} empty="No money received in this period" />
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
              Received {inr(s.received)}, refunded {inr(s.refunded)}. Old silver taken in paid for {s.exchange_share_pct ?? "0"}% of the bills' value ({inr(s.exchange_applied)}).
            </Typography.Paragraph>
          </Card>
        </Col>
        {canOutstanding && (
          <Col xs={24} lg={12}>
            <Card size="small" title="Still to collect" style={{ height: "100%" }}
              extra={<Link to="/reports/customer-outstanding">Customer Outstanding</Link>}>
              <Typography.Paragraph style={{ margin: 0 }}>
                Customers owe <b>{inr(s.to_collect.receivable)}</b> on bills today, of which <b>{inr(s.to_collect.overdue)}</b> is past its due date
                ({s.to_collect.overdue_bills} bill(s)). This is today's position, so it has no comparison.
              </Typography.Paragraph>
            </Card>
          </Col>
        )}
      </Row>
      <TrendsSections t={t} />
    </>
  );
}
