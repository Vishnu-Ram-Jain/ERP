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
import { useLiveRates, type DailyRateRow } from "@/features/metal-rates/api";
import { BRAND } from "@/theme";

export function DashboardPage() {
  const { user, can } = useAuth();
  const { data, isLoading } = useLiveRates();

  const rows = data ?? [];
  const priced = rows.filter((r) => r.rate_per_gram !== null);
  const today = new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  const topByGroup: Record<string, DailyRateRow> = {};
  for (const r of priced) {
    if (!topByGroup[r.group_name]) topByGroup[r.group_name] = r;
  }

  const columns = [
    { title: "Group", dataIndex: "group_name", key: "group" },
    {
      title: "Purity",
      dataIndex: "purity_label",
      key: "purity",
      render: (v: string) => <Tag>{v}</Tag>,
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
          <strong>₹{Number(v).toLocaleString("en-IN")}</strong>
        ),
    },
  ];

  return (
    <div>
      <div style={{ marginBottom: 20 }}>
        <Typography.Title level={3} style={{ marginBottom: 2 }}>
          Welcome, {user?.full_name || user?.username} 👋
        </Typography.Title>
        <Typography.Text type="secondary">{today}</Typography.Text>
      </div>

      <Row gutter={[16, 16]}>
        {Object.values(topByGroup).map((r) => (
          <Col xs={24} sm={12} md={8} key={r.group_name}>
            <Card>
              <Statistic
                title={
                  <span>
                    <GoldOutlined style={{ color: BRAND.primary, marginRight: 6 }} />
                    {r.group_name} · {r.purity_label}
                  </span>
                }
                value={Number(r.rate_per_gram!)}
                precision={2}
                prefix="₹"
                suffix="/gm"
                valueStyle={{ color: BRAND.primaryDark, fontWeight: 700 }}
              />
            </Card>
          </Col>
        ))}
        <Col xs={24} sm={12} md={8}>
          <Card>
            <Statistic
              title="Purities priced today"
              value={priced.length}
              suffix={`/ ${rows.length}`}
            />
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
                Set today's rates <ArrowRightOutlined />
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
