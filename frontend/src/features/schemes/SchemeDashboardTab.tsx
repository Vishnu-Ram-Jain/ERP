/**
 * The Savings Scheme tab of the Dashboard (Batch D, owner 2026-12-23): ten cards, each opening the filtered
 * report (``report:scheme``) or, without it, the chit list where one fits. Figures from GET /schemes/dashboard.
 */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Alert, Card, Col, Row, Segmented, Statistic, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { fmtMoney } from "@/features/sales/SalesListPage";
import { g, today } from "@/features/reports/reportKit";
import { PRESETS } from "@/features/reports/reportRules";
import { useSchemeDashboard } from "./api";

type P = "thisMonth" | "thisFy";

export function SchemeDashboardTab() {
  const { can } = useAuth();
  const navigate = useNavigate();
  const [period, setPeriod] = useState<P>("thisMonth");
  const range = PRESETS[period](today());
  const { data: d, isLoading, error } = useSchemeDashboard(range);
  const reports = can("report:scheme");
  const to = (report: string, list?: string) => (reports ? `/reports/scheme/${report}` : list);
  const card = (title: string, value: React.ReactNode, sub: React.ReactNode, link: string | undefined) => (
    <Col xs={24} sm={12} lg={6} key={title}>
      <Card size="small" hoverable={!!link} loading={isLoading} onClick={link ? () => navigate(link) : undefined}
        style={{ height: "100%", cursor: link ? "pointer" : "default" }}>
        <Statistic title={title} value={value as string} />
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>{sub}</Typography.Text>
      </Card>
    </Col>
  );
  return (
    <>
      <div style={{ marginBottom: 12, display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
        <Segmented value={period} onChange={(v) => setPeriod(v as P)} options={[{ value: "thisMonth", label: "This Month" }, { value: "thisFy", label: "This FY" }]} />
        <Typography.Text type="secondary">Scheme money is held for customers: never sales, never Shop Metal Stock.</Typography.Text>
      </div>
      {error && <Alert type="error" showIcon message={errorMessage(error)} style={{ marginBottom: 12 }} />}
      {d && (
        <Row gutter={[16, 16]}>
          {card("Active schemes", d.active_chits, `${d.active_money} Money · ${d.active_weight} Weight`, to("active", "/schemes?status=active"))}
          {card("Today's collections", fmtMoney(d.today_amount), `${d.today_receipts} receipts · ${g(d.today_grams)} (Day Book date)`, to("collections?preset=today"))}
          {card(period === "thisMonth" ? "Collections this month" : "Collections this FY", fmtMoney(d.period_amount),
            `${d.period_receipts} receipts · ${g(d.period_grams)}`, to(`collections?preset=${period}`))}
          {card("Pending dues", fmtMoney(d.overdue_amount), `${d.overdue_dues} dues on ${d.overdue_chits} chits`, to("pending", "/schemes?progress=overdue"))}
          {card("Maturing in 30 days", d.maturing_chits, "Active chits", to("maturity"))}
          {card("Matured, not closed", d.matured_unclosed, "Maturity date reached; closure is manual", to("maturity?view=reached", "/schemes?progress=maturity_passed"))}
          {card("Unused disbursements", d.unused_disbursements, `${fmtMoney(d.unused_inr)} · ${g(d.unused_grams)} still to use`, to("unused", "/schemes?status=closed"))}
          {card("Accumulated money", fmtMoney(d.money_held), "Principal held on active Money chits", to("active?kind=money", "/schemes?status=active"))}
          {card("Accumulated weight", g(d.weight_held), d.weight_value ? `${fmtMoney(d.weight_value)} at today's rate · cost ${fmtMoney(d.weight_cost)}`
            : `Cost ${fmtMoney(d.weight_cost)} · no 99.9 rate today`, to("active?kind=weight", "/schemes?status=active"))}
          {card("Pending gifts", d.pending_gifts, "Active chits with no gift yet", to("gifts?tab=pending"))}
        </Row>
      )}
    </>
  );
}
