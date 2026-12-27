/**
 * Business Trends, Phase 2 sections (ERP-DEV-098; docs/ANALYTICS_MODULE.md §3.2 P1–P4, K1–K3, K5–K6,
 * C1–C3, R1). Each section comes back null without its permission and is then not drawn. Every
 * figure is the server's (the Reports' own where a report has it); this file only lays them out.
 */
import { Link } from "react-router-dom";
import { Alert, Card, Col, Row, Table, Tag, Typography } from "antd";
import { BarList, type BarRow } from "@/components/charts/BarList";
import { LineChart } from "@/components/charts/LineChart";
import { BRAND } from "@/theme";
import type { CustomerTrends, DealersOwed, PurchaseTrends, RateHistory, StockTrends, Trends } from "./api";
import { dmy, grams, inr, monthLabel, ratePerDay, sharedRecordNote, shortInr, weekLabel } from "./analyticsRules";

const MUTED = "#64748b";
const small = { fontSize: 12 } as const;

function Note({ children }: { children: React.ReactNode }) {
  return <Typography.Paragraph type="secondary" style={{ ...small, margin: "6px 0 0" }}>{children}</Typography.Paragraph>;
}

function Early({ text }: { text: string }) {
  return <Tag color="gold" style={{ marginInlineStart: 6 }}>{text}</Tag>;
}

function StockHealth({ s, recordsStart }: { s: StockTrends; recordsStart: string | null }) {
  const ages: BarRow[] = s.ageing.filter((a) => a.pieces > 0)
    .map((a) => ({ key: a.bucket, label: a.bucket, value: a.pieces, figure: `${a.pieces} pcs`, note: <span style={{ color: MUTED }}>{a.pct}%</span> }));
  const st = s.sell_through;
  const k5 = s.rate_effect;
  return (
    <Card size="small" title={`Stock health · as of ${dmy(s.as_of)}`} style={{ height: "100%" }}
      extra={<Link to="/reports/stock-ageing">Stock Ageing</Link>}>
      <Typography.Paragraph style={{ margin: "0 0 6px" }}>
        <b>{s.pieces}</b> piece(s) in stock, {grams(s.gross_wt)} gross, {grams(s.net_wt)} net.
        {s.cost && <> Recorded cost <b>{inr(s.cost.known_value)}</b> on {s.cost.known_pieces} piece(s)
          ({s.cost.coverage_pct ?? "0"}%){s.cost.unknown_cost_pieces > 0 && <>; {s.cost.unknown_cost_pieces} piece(s) have no cost and are not counted as 0</>}.</>}
      </Typography.Paragraph>
      <BarList rows={ages} empty="No pieces in stock" />
      {recordsStart && s.tagged_by_records_start > 0 && (
        <Note>{s.tagged_by_records_start} piece(s) were tagged on or before the first bill ({dmy(recordsStart)}). Their age counts
          from tagging, not from when the shop received them. Inward Date can be corrected in Inventory.</Note>
      )}
      {st && (
        <Note>
          Sell-through: {st.pct ?? "0"}% ({st.sold} sold in the last {st.days} day(s), {st.in_stock} in stock).
          {st.early && <Early text={`Early observation · ${st.days} day(s)`} />}
        </Note>
      )}
      {k5 && (k5.state === "ok" ? (
        <Note>
          Rate effect on stock: {inr(k5.total ?? 0)} since {dmy(k5.then_date)} ({k5.rows.map((r) => `${r.purity} ${inr(r.rate_then)} → ${inr(r.rate_now)}`).join("; ")}).
          Indicative: what the silver in stock gained or lost with the rate. It is not profit.
          {k5.left_out_pieces > 0 && <> {k5.left_out_pieces} piece(s) left out (no rate on one of the days, or no purity).</>}
        </Note>
      ) : (
        <Note>
          Rate effect on stock: not enough historical data yet. It needs a rate on {dmy(k5.then_date)} and today
          {k5.available_from ? `; available from ${dmy(k5.available_from)}` : ""}.
        </Note>
      ))}
    </Card>
  );
}

function PiecesInOut({ s }: { s: StockTrends }) {
  return (
    <Card size="small" title="Pieces in and out, by week" style={{ height: "100%" }}>
      <Table size="small" pagination={false} rowKey="date_from" dataSource={s.pieces_by_week}
        scroll={{ y: 260 }}
        columns={[
          { title: "Week", dataIndex: "date_from", render: (_: string, w) => weekLabel(w.date_from, w.date_to) },
          { title: "Tagged", dataIndex: "tagged", align: "right" },
          { title: "Sold", dataIndex: "sold", align: "right" },
        ]} />
      <Note>Pieces tagged from receipts and orders, and pieces sold. A past stock level is not available, so this shows the flow only.</Note>
    </Card>
  );
}

function Purchases({ p, owed }: { p: PurchaseTrends | null; owed: DealersOwed | null }) {
  const dealers: BarRow[] = (p?.by_dealer ?? []).map((d) => ({
    key: String(d.dealer_id ?? d.dealer), label: d.dealer, value: Number(d.gross_value),
    figure: shortInr(d.gross_value), note: d.share_pct ? <span style={{ color: MUTED }}>{d.share_pct}%</span> : null,
  }));
  return (
    <Card size="small" title="Purchases" style={{ height: "100%" }}
      extra={p ? <Link to="/reports/purchases">Purchase Report</Link> : <Link to="/reports/dealer-outstanding">Dealer Outstanding</Link>}>
      {p && (
        <>
          <Typography.Paragraph style={{ margin: "0 0 6px" }}>
            <b>{p.purchases}</b> posted purchase(s): {inr(p.gross_value)} gross value, {grams(p.gross_wt)} gross, {grams(p.pure_wt)} pure.
            {p.earlier_calculation > 0 && <> {p.earlier_calculation} from before the current calculation are counted, not valued.</>}
          </Typography.Paragraph>
          {p.by_dealer && <BarList rows={dealers} empty="No purchases in this period" />}
        </>
      )}
      {owed && (
        <Note>
          Dealers, as of {dmy(owed.as_of)}: the shop owes {inr(owed.money_payable)} and {grams(owed.metal_payable)};
          dealers owe the shop {inr(owed.money_receivable)} and {grams(owed.metal_receivable)}. Today's position, so it has no comparison.
        </Note>
      )}
    </Card>
  );
}

function BoughtVsSold({ months }: { months: NonNullable<PurchaseTrends["bought_vs_sold"]> }) {
  const max = Math.max(1, ...months.flatMap((m) => [Number(m.bought_wt), Number(m.sold_wt)]));
  const bar = (v: string, color: string) => (
    <span style={{ display: "inline-block", height: 10, borderRadius: 4, background: color, width: `${(Number(v) / max) * 100}%`, minWidth: Number(v) > 0 ? 2 : 0 }} />
  );
  return (
    <Card size="small" title="Bought compared with sold, by weight" style={{ height: "100%" }}>
      {months.map((m) => (
        <div key={m.month} style={{ display: "grid", gridTemplateColumns: "72px minmax(0,1fr) auto", gap: 8, alignItems: "center", margin: "6px 0", fontSize: 13 }}>
          <span>{monthLabel(m.month)}</span>
          <span>{bar(m.bought_wt, BRAND.gold)}<br />{bar(m.sold_wt, BRAND.primary)}</span>
          <span style={{ textAlign: "right", whiteSpace: "nowrap" }}>{grams(m.bought_wt)} in<br />{grams(m.sold_wt)} out</span>
        </div>
      ))}
      <Note>Gross weight of posted purchases (gold bars) and of pieces sold (green bars). By weight only: purchase and sale values are not comparable in money.</Note>
    </Card>
  );
}

function Customers({ c }: { c: CustomerTrends }) {
  const shared = sharedRecordNote(c.shared_record);
  return (
    <Card size="small" title="Customers" style={{ height: "100%" }} extra={<Link to="/customers">Customers</Link>}>
      <Typography.Paragraph style={{ margin: "0 0 6px" }}>
        <b>{c.buying}</b> customer(s) bought on {c.customer_bills} bill(s): {c.first_in_silvix} with their first Silvix bill, {c.returning} returning.
        {c.first_early && <Early text="Early observation" />}
      </Typography.Paragraph>
      {c.first_early && <Note>Silvix holds bills only from go-live, so a "first Silvix bill" may not be the customer's first purchase at the shop.</Note>}
      {shared && <Alert type="info" showIcon style={{ margin: "8px 0" }} message={shared} />}
      <Typography.Paragraph style={{ margin: "8px 0 4px" }}>
        The top {c.top.length} customer(s) gave {c.top_share_pct ?? "0"}% of customer net sales ({inr(c.customer_net_sales)}).
      </Typography.Paragraph>
      <BarList empty="No customer bills in this period"
        rows={c.top.map((x) => ({ key: String(x.customer_id), label: x.name ? `${x.name} · ${x.code}` : x.code, value: Number(x.net_sales), figure: shortInr(x.net_sales),
          note: <span style={{ color: MUTED }}>{x.bills} bill(s)</span> }))} />
    </Card>
  );
}

function SilverRate({ r, from, to }: { r: RateHistory; from: string; to: string }) {
  const days = ratePerDay(r.points, from, to);
  const last = r.points[r.points.length - 1];
  return (
    <Card size="small" title={`Silver rate · ${r.purity}`} style={{ height: "100%" }} extra={<Link to="/metal-rates">Silver Rate</Link>}>
      {r.points.length === 0 ? <Typography.Text type="secondary">No rate was set in this period.</Typography.Text> : (
        <LineChart ariaLabel={`${r.purity} rate per gram for each day of the period`} height={150}
          series={[{ label: "rate", points: days }]} firstLabel={dmy(from)} lastLabel={dmy(to)}
          describe={(i) => {
            const d = new Date(`${from}T00:00:00Z`);
            d.setUTCDate(d.getUTCDate() + i);
            const iso = d.toISOString().slice(0, 10);
            return days[i] === null ? `${dmy(iso)}: no rate set` : `${dmy(iso)}: ${inr(days[i] as number)} per gram`;
          }} />
      )}
      <Note>
        {last && <>Latest in the period: {inr(last.rate)} per gram on {dmy(last.date)}. </>}
        {r.days_without_rate > 0 && <>{r.days_without_rate} of {r.days} day(s) have no rate; they are left as gaps.</>}
      </Note>
    </Card>
  );
}

export function TrendsSections({ t }: { t: Trends }) {
  const s = t.stock;
  const months = t.purchases?.bought_vs_sold;
  const buying = t.purchases || t.dealers_owed;
  return (
    <>
      {s && (
        <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
          <Col xs={24} lg={14}><StockHealth s={s} recordsStart={t.coverage.records_start} /></Col>
          <Col xs={24} lg={10}><PiecesInOut s={s} /></Col>
        </Row>
      )}
      {(buying || months) && (
        <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
          {buying && <Col xs={24} lg={months ? 12 : 24}><Purchases p={t.purchases} owed={t.dealers_owed} /></Col>}
          {months && <Col xs={24} lg={12}><BoughtVsSold months={months} /></Col>}
        </Row>
      )}
      {(t.customers || t.silver_rate) && (
        <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
          {t.customers && <Col xs={24} lg={t.silver_rate ? 14 : 24}><Customers c={t.customers} /></Col>}
          {t.silver_rate && <Col xs={24} lg={t.customers ? 10 : 24}><SilverRate r={t.silver_rate} from={t.date_from} to={t.date_to} /></Col>}
        </Row>
      )}
    </>
  );
}
