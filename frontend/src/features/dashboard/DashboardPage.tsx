/**
 * Dashboard (Phase 3, item 12). Read-only: everything comes from GET /dashboard/summary.
 * Figures with no data say so ("Not Available", "Rate Not Set"); a period without sales shows
 * zeros. Nothing is invented. The only estimate is the rate trend line, labelled "Estimate".
 */
import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  Alert, Button, Card, Col, ConfigProvider, DatePicker, Empty, Row, Segmented, Space, Statistic, Tabs, Tag, Typography,
} from "antd";
import { Table } from "@/components/SortableTable";
import { ArrowRightOutlined, GoldOutlined, ReloadOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { OrderDashboardTab } from "@/features/orders/OrderDashboardTab";
import { SchemeDashboardTab } from "@/features/schemes/SchemeDashboardTab";
import { ForecastTab } from "@/features/analytics/ForecastTab";
import { LoginAlert } from "@/features/auth/LoginsPage";
import { CashWarning } from "@/features/cashbook/CashWarning";
import { BranchCheckWarning } from "@/features/transfers/BranchCheck";
import { TrendsTab } from "@/features/analytics/TrendsTab";
import { SILVER_RATE_PATH } from "@/features/metal-rates/api";
import { BRAND } from "@/theme";
import { PROCESS_STATUS_LABEL } from "@/features/oldSilver/oldSilverRules";
import { useDashboardSummary, type DashboardSummary, type ProductRow } from "./api";
import {
  PERIOD_OPTIONS, periodRange, rateChange, rateStripText, trendEstimate, type Period, type RatePoint,
  markupNote, paymentModeLines, type PaymentModeLine,
} from "./dashboardRules";

const INK_MUTED = "#64748b";
const GRID = "#E2E8F0";
const NOT_SET = "#c2410c";

const inr = (v: string | number) =>
  `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
const grams = (v: string | number) => `${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} g`;
const dmy = (iso: string) => dayjs(iso).format("DD-MM-YYYY");

/* ---------- scrolling rate strip ---------- */
const STRIP_CSS = `
.silvix-rate-strip { display: block; overflow: hidden; white-space: nowrap; border-radius: 8px;
  background: ${BRAND.surface}; border: 1px solid ${BRAND.border}; padding: 8px 0; margin-bottom: 16px; }
.silvix-rate-strip__track { display: inline-flex; gap: 40px; padding-left: 40px; animation: silvix-rate-scroll 40s linear infinite; }
.silvix-rate-strip:hover .silvix-rate-strip__track, .silvix-rate-strip:focus .silvix-rate-strip__track { animation-play-state: paused; }
@keyframes silvix-rate-scroll { from { transform: translateX(0); } to { transform: translateX(-50%); } }
@media (prefers-reduced-motion: reduce) {
  .silvix-rate-strip { overflow-x: auto; }
  .silvix-rate-strip__track { animation: none; }
}`;

function RateStrip({ rows }: { rows: NonNullable<DashboardSummary["rates_today"]> }) {
  if (rows.length === 0) return null;
  const items = (hidden: boolean) => rows.map((r) => (
    <span key={`${hidden ? "b" : "a"}-${r.purity_id}`} aria-hidden={hidden || undefined}
      style={{ color: r.rate_per_gram === null ? NOT_SET : BRAND.ink, fontWeight: 600 }}>
      <GoldOutlined style={{ color: BRAND.gold, marginRight: 6 }} />{rateStripText(r)}
    </span>
  ));
  return (
    <Link to={SILVER_RATE_PATH} className="silvix-rate-strip" aria-label="Today's rates. Open Silver Rate">
      <style>{STRIP_CSS}</style>
      {/* Two copies so the loop is seamless; the second is hidden from screen readers. */}
      <span className="silvix-rate-strip__track">{items(false)}{items(true)}</span>
    </Link>
  );
}

/* ---------- charts (single series; SVG, no chart library) ---------- */
const W = 600;

/** Bar with a 4px rounded top, anchored to the baseline. */
function barPath(x: number, y: number, w: number, h: number) {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

function DailyBars({ days }: { days: { date: string; value: number; count: number }[] }) {
  const [hover, setHover] = useState<number | null>(null);
  if (days.length === 0) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No posted purchases in this period" />;
  const H = 150, top = 16, base = H - 22, left = 8;
  const max = Math.max(...days.map((d) => d.value), 1);
  const slot = (W - left * 2) / days.length;
  const bw = Math.max(2, Math.min(28, slot - 2));
  const hd = hover !== null ? days[hover] : null;
  return (
    <div style={{ position: "relative" }}>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="Gross Value of posted purchases per day">
        <line x1={left} x2={W - left} y1={base} y2={base} stroke={GRID} />
        {days.map((d, i) => {
          const h = Math.max(d.value > 0 ? 2 : 0, ((base - top) * d.value) / max);
          const x = left + i * slot + (slot - bw) / 2;
          return (
            <g key={d.date} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
              <rect x={left + i * slot} y={top} width={slot} height={base - top} fill="transparent" />
              <path d={barPath(x, base - h, bw, h)} fill={BRAND.primary} opacity={hover === null || hover === i ? 1 : 0.55} />
            </g>
          );
        })}
        <text x={left} y={H - 6} fontSize={11} fill={INK_MUTED}>{dmy(days[0].date)}</text>
        {days.length > 1 && <text x={W - left} y={H - 6} fontSize={11} fill={INK_MUTED} textAnchor="end">{dmy(days[days.length - 1].date)}</text>}
      </svg>
      <div style={{ fontSize: 12, color: INK_MUTED, minHeight: 18 }}>
        {hd ? <span><b style={{ color: BRAND.ink }}>{dmy(hd.date)}</b> · {hd.count} purchase(s) · Gross Value {inr(hd.value)}</span>
          : `Highest day ${inr(max)}. Point at a bar for its day.`}
      </div>
    </div>
  );
}

function RateLine({ points, estimate }: { points: RatePoint[]; estimate: RatePoint[] | null }) {
  const [hover, setHover] = useState<number | null>(null);
  if (points.length === 0) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="No rates entered in the last 30 days" />;
  const H = 180, top = 14, bottom = H - 22, left = 8, right = W - 60;
  const all = [...points, ...(estimate ?? [])];
  const first = points[0].date;
  const last = all[all.length - 1].date;
  const span = Math.max(1, dayjs(last).diff(dayjs(first), "day"));
  const lo = Math.min(...all.map((p) => p.rate)), hi = Math.max(...all.map((p) => p.rate));
  const pad = Math.max((hi - lo) * 0.1, 1);
  const x = (d: string) => left + ((right - left) * dayjs(d).diff(dayjs(first), "day")) / span;
  const y = (v: number) => bottom - ((bottom - top) * (v - (lo - pad))) / (hi - lo + 2 * pad);
  const line = (ps: RatePoint[]) => ps.map((p) => `${x(p.date)},${y(p.rate)}`).join(" ");
  const hp = hover !== null ? points[hover] : null;
  const end = estimate?.[estimate.length - 1];
  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${points.length} recorded rates of the last 30 days`}>
        <line x1={left} x2={right} y1={bottom} y2={bottom} stroke={GRID} />
        {estimate && <polyline points={line(estimate)} fill="none" stroke={INK_MUTED} strokeWidth={2} strokeDasharray="5 4" />}
        {end && <text x={x(end.date) + 6} y={y(end.rate) + 4} fontSize={11} fill={INK_MUTED}>Estimate</text>}
        <polyline points={line(points)} fill="none" stroke={BRAND.primary} strokeWidth={2} strokeLinejoin="round" />
        {points.map((p, i) => (
          <g key={p.date} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}>
            <circle cx={x(p.date)} cy={y(p.rate)} r={9} fill="transparent" />
            {(hover === i || i === points.length - 1) && (
              <circle cx={x(p.date)} cy={y(p.rate)} r={4} fill={BRAND.primary} stroke="#fff" strokeWidth={2} />
            )}
          </g>
        ))}
        <text x={left} y={H - 6} fontSize={11} fill={INK_MUTED}>{dmy(first)}</text>
        <text x={right} y={H - 6} fontSize={11} fill={INK_MUTED} textAnchor="end">{dmy(last)}</text>
      </svg>
      <div style={{ fontSize: 12, color: INK_MUTED, minHeight: 18 }}>
        {hp ? <span><b style={{ color: BRAND.ink }}>{dmy(hp.date)}</b> · {inr(hp.rate)}/g</span>
          : estimate ? "Dashed line: a straight-line Estimate from these rates only, not a market forecast."
            : "At least two days of rates are needed for an Estimate."}
      </div>
    </div>
  );
}

/* ---------- page ---------- */
function ProductTable({ rows, unit }: { rows: ProductRow[]; unit: string }) {
  return (
    <Table size="small" pagination={false} rowKey="category" dataSource={rows} locale={{ emptyText: "None in this period" }}
      columns={[
        { title: "Product", dataIndex: "category", render: (v: string) => v || "Not categorised" },
        { title: unit, dataIndex: "pieces", align: "right" },
        { title: "Net Wt", align: "right", render: (_v, r) => grams(r.net_wt) },
        { title: "Value", align: "right", render: (_v, r) => inr(r.value) },
      ]} />
  );
}

/** The figure-card number size on every Dashboard tab (owner 2026-12-24). */
export const DASHBOARD_FIGURE_SIZE = 18;

export function DashboardPage() {
  const { user, can } = useAuth();
  const [params, setParams] = useSearchParams();
  const tabs = [{ key: "summary", label: "Summary" },
    ...(can("sale:read") || can("purchase:read") || can("inventory:read") ? [{ key: "trends", label: "Business Trends" }] : []),
    ...(can("sale:read") ? [{ key: "forecast", label: "Forecast & Suggestions" }] : []), ...(can("order:read") ? [{ key: "orders", label: "Orders" }] : []),
    ...(can("scheme:read") ? [{ key: "schemes", label: "Savings Scheme" }] : [])];
  const tab = tabs.some((t) => t.key === params.get("tab")) ? params.get("tab")! : "summary";
  const showOrders = tab === "orders";
  const today = dayjs().format("YYYY-MM-DD");
  const [period, setPeriod] = useState<Period>("today");
  const [custom, setCustom] = useState<[string | null, string | null]>([null, null]);
  const range = periodRange(period, today, custom);
  const { data, isFetching, isLoading, error, refetch } = useDashboardSummary(range.ok ? { from: range.from, to: range.to } : null);

  const greeting = (
    <div style={{ marginBottom: 12 }}>
      <Typography.Title level={3} style={{ marginBottom: 2 }}>Welcome, {user?.full_name || user?.username} 👋</Typography.Title>
      <Typography.Text type="secondary">{dayjs().format("dddd, D MMMM YYYY")}</Typography.Text>
    </div>
  );

  const toolbar = (
    <Space wrap style={{ marginBottom: 16 }}>
      <Segmented value={period} options={PERIOD_OPTIONS} onChange={(v) => setPeriod(v as Period)} />
      {period === "custom" && (
        <DatePicker.RangePicker format="DD-MM-YYYY" allowEmpty={[true, true]}
          disabledDate={(d) => d.isAfter(dayjs(), "day")}
          value={[custom[0] ? dayjs(custom[0]) : null, custom[1] ? dayjs(custom[1]) : null]}
          onChange={(v) => setCustom([v?.[0]?.format("YYYY-MM-DD") ?? null, v?.[1]?.format("YYYY-MM-DD") ?? null])} />
      )}
      <Button icon={<ReloadOutlined />} loading={isFetching} disabled={!range.ok} onClick={() => refetch()}>Refresh</Button>
      {range.ok && <Typography.Text type="secondary">{range.from === range.to ? dmy(range.from) : `${dmy(range.from)} to ${dmy(range.to)}`}</Typography.Text>}
    </Space>
  );

  const nothing = data && !data.rates_today && !data.purchases && !data.stock && !data.rate_trend && !data.sales
    && !data.shop_metal;

  // Smaller figure-card numbers in every tab (owner 2026-12-24; Ant Design's default is 24px).
  return (
    <ConfigProvider theme={{ components: { Statistic: { contentFontSize: DASHBOARD_FIGURE_SIZE } } }}>
    <div>
      {greeting}
      {data?.rates_today && <RateStrip rows={data.rates_today} />}
      {tabs.length > 1 && <Tabs activeKey={tab} onChange={(k) => setParams(k === "summary" ? {} : { tab: k }, { replace: true })}
        items={tabs} />}
      {tab === "trends" ? <TrendsTab /> : tab === "forecast" ? <ForecastTab /> : tab === "schemes" ? <SchemeDashboardTab /> : showOrders ? <OrderDashboardTab /> : <>
      {toolbar}
      <LoginAlert />
      <CashWarning />
      <BranchCheckWarning />
      {!range.ok && <Alert type="warning" showIcon message={range.message} style={{ marginBottom: 16 }} />}
      {error && <Alert type="error" showIcon message={errorMessage(error)} style={{ marginBottom: 16 }} />}
      {nothing && <Card><Typography.Text type="secondary">Open your pages from the menu.</Typography.Text></Card>}

      {/* Sales and Exchange (ERP-DEV-057 / 058). Estimation is not shown on the dashboard (ERP-DEV-031). */}
      {data?.sales && data.exchange && (() => {
        const sl = data.sales;
        const ex = data.exchange;
        return (
          <>
            <Typography.Title level={5} style={{ marginTop: 4 }}>Sales</Typography.Title>
            <Row gutter={[16, 16]}>
              <Col xs={24} lg={12}>
                <Card size="small" title="Sales" loading={isLoading} style={{ height: "100%" }}
                  extra={<Space size={12}><Link to="/sales">Bills</Link><Link to="/sales/sold-items">Sold Items</Link><Link to="/sales/pending-payments">Pending Payments</Link>
                    <ReportLink to="/reports/sales" label="Sales Report" perm="sale:read" /><ReportLink to="/reports/customer-outstanding" label="Outstanding" perm="sale:read" /></Space>}>
                  <Row gutter={[12, 12]}>
                    <Col xs={12} md={8}><Statistic title="Bills" value={sl.bills} /></Col>
                    <Col xs={12} md={8}><Statistic title="Items sold" value={sl.items} /></Col>
                    <Col xs={12} md={8}><Statistic title="Pending delivery" value={sl.pending_delivery} /></Col>
                    <Col xs={12} md={8}><Statistic title="Total Sales Value" value={inr(sl.bill_total)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Exchange adjustment" value={inr(sl.exchange_applied)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Net Payable" value={inr(sl.net_payable)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Payments received" value={inr(sl.net_received)} valueStyle={{ color: "#047857" }} /></Col>
                    <Col xs={12} md={8}><Statistic title="Outstanding" value={inr(sl.outstanding)} /></Col>
                    {Number(sl.credit_used) > 0 && <Col xs={12} md={8}><Statistic title="Customer Balance used" value={inr(sl.credit_used)} /></Col>}
                  </Row>
                  <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
                    Bills, items, values, outstanding and pending delivery: active bills dated in the period (outstanding and pending
                    delivery as they stand now). Total Sales Value is after discounts, with GST, before exchange.
                    Payments received: money received in the period on any bill ({inr(sl.received)}, of which {inr(sl.dealer_txn_received)} through
                    Dealer Transactions on dealer bills{Number(sl.order_advances) > 0 && <>, and {inr(sl.order_advances)} in advances on Product Orders, which are not sales yet</>}) less refunds ({inr(sl.refunded)}), by payment date; GST paid is part of it. Customer
                    Balance, old silver and metal settlements are not money.
                  </Typography.Paragraph>
                </Card>
              </Col>
              <Col xs={24} lg={12}>
                <Card size="small" title="Exchange (old silver received)" loading={isLoading} style={{ height: "100%" }}
                  extra={<ReportLink to="/reports/old-silver" label="Old Silver Register" perm="old_silver:read" />}>
                  <Row gutter={[12, 12]}>
                    <Col xs={12} md={8}><Statistic title="Bills with exchange" value={ex.bills} /></Col>
                    <Col xs={12} md={8}><Statistic title="Entries" value={ex.entries} /></Col>
                    <Col xs={12} md={8}><Statistic title="Total value" value={inr(ex.value)} /></Col>
                    <Col xs={12} md={6}><Statistic title="Gross Wt" value={grams(ex.gross_wt)} /></Col>
                    <Col xs={12} md={6}><Statistic title="Less Wt" value={grams(ex.less_wt)} /></Col>
                    <Col xs={12} md={6}><Statistic title="Net Wt" value={grams(ex.net_wt)} /></Col>
                    <Col xs={12} md={6}><Statistic title="Pure Wt" value={grams(ex.pure_wt)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Applied to bills" value={inr(ex.applied)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Excess credited" value={inr(ex.excess_credited)} /></Col>
                    <Col xs={12} md={8}><Statistic title="Excess paid out" value={inr(ex.excess_paid_out)} /></Col>
                    {ex.own_product_entries > 0 && (
                      <Col xs={24}><Statistic title={`Our products taken back (${ex.own_product_entries}, back in stock)`}
                        value={inr(ex.own_product_value)} /></Col>)}
                  </Row>
                  {ex.process && ex.process.length > 0 && (
                    <Row gutter={[12, 12]} style={{ marginTop: 8 }}>
                      {ex.process.map((p) => (
                        <Col xs={8} key={p.status}>
                          <Statistic title={PROCESS_STATUS_LABEL[p.status]} value={p.entries}
                            suffix={<span style={{ fontSize: 12 }}> · {grams(p.gross_wt)}</span>} />
                        </Col>
                      ))}
                    </Row>
                  )}
                  <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
                    Saved exchange rows of active bills dated in the period, at the rates they were taken in. Total value (plus our
                    products taken back) = applied to bills + excess (credited or paid out). Old silver is not sellable stock until
                    it is retagged (<Link to="/sales/old-silver-process">Old Silver Process</Link>); melted silver goes to the Shop
                    Metal Stock. Our products taken back are back in stock and are not old silver.
                  </Typography.Paragraph>
                </Card>
              </Col>
              <Col xs={24} md={12}>
                <Card size="small" title="Sales by product"><ProductTable rows={sl.by_product} unit="Pieces" /></Card>
              </Col>
              <Col xs={24} md={12}>
                <Card size="small" title="Exchange by product"><ProductTable rows={ex.by_product} unit="Entries" /></Card>
              </Col>
            </Row>
          </>
        );
      })()}

      {/* Shop Metal Stock (ERP-DEV-087): shown separately from the inventory stock. */}
      {data?.shop_metal && (
        <Card size="small" style={{ marginTop: 16 }} loading={isLoading} title="Shop Metal Stock (pure silver)"
          extra={<Space size={12}><Link to="/sales/shop-metal-stock">Movements</Link><ReportLink to="/reports/shop-metal" label="Report" perm="shop_metal:read" /></Space>}>
          <Row gutter={[12, 12]}>
            <Col xs={12} md={5}><Statistic title="Balance now" value={grams(data.shop_metal.balance)} /></Col>
            <Col xs={12} md={5}><Statistic title="From melting" value={grams(data.shop_metal.melting_in)} /></Col>
            <Col xs={12} md={5}><Statistic title="Received from dealers" value={grams(data.shop_metal.dealer_received)} /></Col>
            <Col xs={12} md={5}><Statistic title="Paid to dealers" value={grams(data.shop_metal.dealer_paid)} /></Col>
            <Col xs={12} md={4}><Statistic title="Opening / adjustments" value={grams(data.shop_metal.adjustments)} /></Col>
            {Number(data.shop_metal.transfers) !== 0 && <Col xs={12} md={5}><Statistic title="From / to other branches" value={grams(data.shop_metal.transfers)} /></Col>}
          </Row>
          <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
            The balance is today's; the other figures are movements dated in the period (pure grams, 100 %).
          </Typography.Paragraph>
        </Card>
      )}

      {/* Payments by mode (owner 2026-12-17, item 3): actual money by the date it moved. */}
      {data?.payments_by_mode && (() => {
        const pm = data.payments_by_mode;
        const lines = paymentModeLines(pm);
        const money = (v: string | undefined) => (v === undefined ? "—" : inr(v));
        const cols = [
          { title: "Mode", dataIndex: "mode", key: "mode" },
          ...(pm.sales ? [
            { title: "Sales received", key: "sr", align: "right" as const, render: (l: PaymentModeLine) => money(l.sales?.received) },
            { title: "Refunded", key: "sp", align: "right" as const, render: (l: PaymentModeLine) => money(l.sales?.paid) },
            { title: "Sales net", key: "sn", align: "right" as const, render: (l: PaymentModeLine) => <b>{money(l.sales?.net)}</b> },
          ] : []),
          ...(pm.dealer_transactions ? [
            { title: "Received from dealers", key: "dr", align: "right" as const, render: (l: PaymentModeLine) => money(l.dealer?.received) },
            { title: "Paid to dealers", key: "dp", align: "right" as const, render: (l: PaymentModeLine) => money(l.dealer?.paid) },
          ] : []),
        ];
        const total: PaymentModeLine = {
          mode: "Total",
          sales: pm.sales_total ? { received: pm.sales_total.received, paid: pm.sales_total.paid, net: pm.sales_total.net } : null,
          dealer: pm.dealer_transactions_total ? { received: pm.dealer_transactions_total.received, paid: pm.dealer_transactions_total.paid, net: pm.dealer_transactions_total.net } : null,
        };
        return (
          <Card size="small" style={{ marginTop: 16 }} loading={isLoading} title="Payments by mode"
            extra={<ReportLink to="/reports/day-book" label="Day Book" perm={["sale:read", "dealer_transaction:read", "purchase:read", "expense:read"]} />}>
            <Table<PaymentModeLine> size="small" pagination={false} rowKey="mode" columns={cols} dataSource={lines}
              summary={() => (
                <Table.Summary.Row style={{ fontWeight: 600 }}>
                  {cols.map((c, i) => (
                    <Table.Summary.Cell key={c.key} index={i} align={i ? "right" : undefined}>
                      {i === 0 ? "Total" : "render" in c && c.render ? c.render(total) : null}
                    </Table.Summary.Cell>
                  ))}
                </Table.Summary.Row>
              )} />
            <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "10px 0 0" }}>
              Actual money by the date it moved. Sales: money received and refunded on any bill (the Sales card's
              Payments received also includes money from dealers on dealer bills, shown here under Dealer Transactions).
              Dealer Transactions: money received from and paid to dealers (active transactions). Customer Balance, old
              silver exchange and metal are not money and are not counted.
            </Typography.Paragraph>
          </Card>
        );
      })()}

      {data?.purchases && (() => {
        const p = data.purchases;
        return (
          <Card style={{ marginTop: 16 }} loading={isLoading} title="Purchases"
            extra={<Space size={12}><Typography.Text type="secondary">Posted purchases dated in the period</Typography.Text>
              <ReportLink to="/reports/purchases" label="Purchase Report" perm="purchase:read" /><ReportLink to="/reports/dealer-outstanding" label="Dealer Outstanding" perm="dealer:read" /></Space>}>
            <Row gutter={[16, 16]}>
              <Col xs={12} md={4}><Statistic title="Purchases" value={p.totals.count} /></Col>
              <Col xs={12} md={5}><Statistic title="Gross Value (before tax)" value={inr(p.totals.gross_value)} /></Col>
              <Col xs={12} md={5}><Statistic title="Net Payable" value={inr(p.totals.net_payable)} /></Col>
              <Col xs={12} md={5}><Statistic title="Gross Wt" value={grams(p.totals.gross_wt)} /></Col>
              <Col xs={12} md={5}><Statistic title="Pure Wt" value={grams(p.totals.pure_wt)} /></Col>
            </Row>
            {p.totals.earlier_calculation > 0 && (
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "8px 0 0" }}>
                {p.totals.earlier_calculation} purchase(s) use the earlier calculation and have no Gross Value; they are counted,
                and their Net Payable and weights are included.
              </Typography.Paragraph>
            )}
            <Row gutter={[16, 16]} style={{ marginTop: 12 }}>
              <Col xs={24} lg={10}>
                <Table size="small" pagination={false} rowKey="business_model"
                  dataSource={[...p.by_business_model, p.totals]}
                  rowClassName={(r) => (r.business_model === "All" ? "ant-table-row-selected" : "")}
                  columns={[
                    { title: "Business Model", dataIndex: "business_model", render: (v: string) => (v === "All" ? <b>Total</b> : v) },
                    { title: "Count", dataIndex: "count", align: "right" as const },
                    { title: "Gross Value", dataIndex: "gross_value", align: "right" as const, render: inr },
                    { title: "Net Payable", dataIndex: "net_payable", align: "right" as const, render: inr },
                  ]} />
              </Col>
              <Col xs={24} lg={14}>
                <Typography.Text strong>Gross Value per day</Typography.Text>
                <DailyBars days={p.daily.map((d) => ({ date: d.date, value: Number(d.gross_value), count: d.count }))} />
              </Col>
            </Row>
          </Card>
        );
      })()}

      <Row gutter={[16, 16]} style={{ marginTop: 16 }}>
        {data?.stock && (
          <Col xs={24} lg={data.markup ? 14 : 24}>
            <Card title="Stock" loading={isLoading} style={{ height: "100%" }}
              extra={<Space size={12}><Typography.Text type="secondary">In stock now</Typography.Text>
                <ReportLink to="/reports/stock" label="Stock Report" perm="inventory:read" /><ReportLink to="/reports/stock-ageing" label="Ageing" perm="inventory:read" /></Space>}>
              <Row gutter={[16, 16]}>
                <Col xs={12} md={6}><Statistic title="Pieces" value={data.stock.pieces} /></Col>
                <Col xs={12} md={6}><Statistic title="Gross Wt" value={grams(data.stock.gross_wt)} /></Col>
                <Col xs={12} md={6}><Statistic title="Pure Wt" value={grams(data.stock.pure_wt)} /></Col>
                <Col xs={12} md={6}><Statistic title="Tagged in period" value={data.stock.tagged_in_period} /></Col>
              </Row>
              <Statistic style={{ marginTop: 12 }} title={`Indicative Stock Metal Value (today's rates, ${dmy(data.stock.rate_date)})`}
                value={data.stock.metal_value === null ? "Not Available" : inr(data.stock.metal_value)}
                valueStyle={data.stock.metal_value === null ? { color: NOT_SET } : undefined} />
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "6px 0 0" }}>
                Net metal weight (Gross Wt less Less Wt) of each piece in stock × today's rate for that piece's purity.
                Indicative only: not an accounting inventory value, a selling price or a profit.
                {data.stock.unrated_pieces > 0 && ` ${data.stock.unrated_pieces} piece(s) are not valued: their purity has no rate today.`}
                {data.stock.no_purity_pieces > 0 && ` ${data.stock.no_purity_pieces} piece(s) are not valued: they have no purity (bought per piece).`}
              </Typography.Paragraph>
            </Card>
          </Col>
        )}
        {data?.markup && (
          <Col xs={24} lg={10}>
            <Card title="Expected MC Markup" loading={isLoading} style={{ height: "100%" }}>
              <Statistic value={inr(data.markup.expected_markup)}
                valueStyle={{ color: Number(data.markup.expected_markup) < 0 ? NOT_SET : BRAND.primaryDark }} />
              <Typography.Paragraph type="secondary" style={{ fontSize: 12, margin: "6px 0 0" }}>
                {markupNote(data.markup)}
              </Typography.Paragraph>
            </Card>
          </Col>
        )}
      </Row>

      {data?.rate_trend && (() => {
        const t = data.rate_trend;
        const points = t.points.map((p) => ({ date: p.date, rate: Number(p.rate) }));
        const change = rateChange(t.latest_rate === null ? null : Number(t.latest_rate), t.previous_rate === null ? null : Number(t.previous_rate));
        return (
          <Card style={{ marginTop: 16 }} loading={isLoading} title={`Rate trend · Silver ${t.purity_label} · last 30 days`}
            extra={<Link to={SILVER_RATE_PATH}><Button type="link">Silver Rate <ArrowRightOutlined /></Button></Link>}>
            <Row gutter={[16, 16]}>
              <Col xs={24} md={7}>
                <Statistic title={t.latest_date ? `Latest rate (${dmy(t.latest_date)})` : "Latest rate"}
                  value={t.latest_rate === null ? "Not Set" : `${inr(t.latest_rate)}/g`} />
                {!t.today_set && <Link to={SILVER_RATE_PATH}><Tag color="orange" style={{ marginTop: 6 }}>Today's rate is not set</Tag></Link>}
                {change && (
                  <Typography.Paragraph style={{ marginTop: 10, marginBottom: 0 }}>
                    Change from {dmy(t.previous_date!)}: <b>{change.amount > 0 ? "+" : ""}{inr(change.amount)}</b>{" "}
                    ({change.pct > 0 ? "+" : ""}{change.pct.toFixed(2)} %)
                  </Typography.Paragraph>
                )}
              </Col>
              <Col xs={24} md={17}><RateLine points={points} estimate={trendEstimate(points)} /></Col>
            </Row>
          </Card>
        );
      })()}
      </>}
    </div>
    </ConfigProvider>
  );
}

/** A link to a report, shown only to users who can open it (owner 2026-12-19). */
function ReportLink({ to, label, perm }: { to: string; label: string; perm: string | string[] }) {
  const { can } = useAuth();
  return can(...(Array.isArray(perm) ? perm : [perm])) ? <Link to={to}>{label}</Link> : null;
}
