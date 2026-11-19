import { Link } from "react-router-dom";
import {
  Button,
  Card,
  Col,
  Empty,
  Row,
  Statistic,
  Table,
  Tag,
  Typography,
} from "antd";
import { ArrowRightOutlined, GoldOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { RATE_READ_PERMS, useLiveRates, type DailyRateRow } from "@/features/metal-rates/api";
import { BRAND } from "@/theme";

export function DashboardPage() {
  const { user, can } = useAuth();
  // Rate widgets need rate access; without it no rate request is made at all.
  const canReadRates = can(...RATE_READ_PERMS);
  const { data, isLoading } = useLiveRates({ enabled: canReadRates });

  const rows = data ?? [];
  const priced = rows.filter((r) => r.rate_per_gram !== null);
  // The one rate entered by hand today (99.9); every other purity is calculated from it.
  const base = rows.find((r) => r.is_base && r.rate_per_gram !== null) ?? null;
  const today = new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  const columns = [
    { title: "Group", dataIndex: "group_name", key: "group" },
    {
      title: "Purity",
      dataIndex: "purity_label",
      key: "purity",
      render: (v: string, r: DailyRateRow) => (
        <span>
          <Tag>{v}</Tag>
          {r.is_base && <Tag color="green">Entered</Tag>}
        </span>
      ),
    },
    {
      title: "Rate / gram",
      dataIndex: "rate_per_gram",
      key: "rate",
      align: "right" as const,
      render: (v: string | null) =>
        v === null ? (
          <Typography.Text type="secondary">Not set</Typography.Text>
        ) : (
          <strong>₹{Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</strong>
        ),
    },
  ];

  const greeting = (
    <div style={{ marginBottom: 20 }}>
      <Typography.Title level={3} style={{ marginBottom: 2 }}>
        Welcome, {user?.full_name || user?.username} 👋
      </Typography.Title>
      <Typography.Text type="secondary">{today}</Typography.Text>
    </div>
  );

  if (!canReadRates) {
    return (
      <div>
        {greeting}
        <Card>
          <Typography.Text type="secondary">
            Open your pages from the menu.
          </Typography.Text>
        </Card>
      </div>
    );
  }

  return (
    <div>
      {greeting}

      <Row gutter={[16, 16]}>
        <Col xs={24} sm={12} md={8}>
          <Card loading={isLoading}>
            <Statistic
              title={
                <span>
                  <GoldOutlined style={{ color: BRAND.primary, marginRight: 6 }} />
                  Silver 99.9 · today's rate
                </span>
              }
              value={base ? Number(base.rate_per_gram) : "Not set"}
              precision={base ? 2 : undefined}
              prefix={base ? "₹" : undefined}
              suffix={base ? "/gm" : undefined}
              valueStyle={{ color: base ? BRAND.primaryDark : "#c2410c", fontWeight: 700 }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={8}>
          <Card loading={isLoading}>
            <Statistic
              title="Purity rates calculated today"
              value={priced.length}
              suffix={`/ ${rows.length}`}
            />
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {base
                ? "All purities are calculated from the 99.9 rate."
                : "Set the 99.9 rate to price every purity."}
            </Typography.Text>
          </Card>
        </Col>
      </Row>

      <Card
        style={{ marginTop: 16 }}
        title="Today's silver rates"
        extra={
          can("metal_rate:manage") && (
            <Link to="/metal-rates">
              <Button type="primary" ghost>
                Set today's rate <ArrowRightOutlined />
              </Button>
            </Link>
          )
        }
      >
        {rows.length === 0 && !isLoading ? (
          <Empty description="No rate groups configured" />
        ) : (
          <Table
            size="middle"
            loading={isLoading}
            columns={columns}
            dataSource={rows}
            rowKey="purity_id"
            pagination={false}
          />
        )}
      </Card>
    </div>
  );
}
