import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Col,
  DatePicker,
  InputNumber,
  Row,
  Space,
  Tag,
  Typography,
  message,
} from "antd";
import { SaveOutlined } from "@ant-design/icons";
import dayjs, { type Dayjs } from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { useDailyRates, useSetDailyRates } from "./api";

type RateMap = Record<number, number | null>;

export function RateEntryPage() {
  const { can } = useAuth();
  const canManage = can("metal_rate:manage");

  const [date, setDate] = useState<Dayjs>(dayjs());
  const dateStr = date.format("YYYY-MM-DD");

  const { data: rows, isLoading } = useDailyRates(dateStr);
  const setRates = useSetDailyRates();

  const [values, setValues] = useState<RateMap>({});

  // Seed local inputs whenever the fetched rates change.
  useEffect(() => {
    if (!rows) return;
    const next: RateMap = {};
    for (const r of rows) {
      next[r.purity_id] = r.rate_per_gram === null ? null : Number(r.rate_per_gram);
    }
    setValues(next);
  }, [rows]);

  // Group rows by rate group for display.
  const groups = useMemo(() => {
    const map = new Map<string, typeof rows>();
    for (const r of rows ?? []) {
      const list = map.get(r.group_name) ?? [];
      list.push(r);
      map.set(r.group_name, list);
    }
    return Array.from(map.entries());
  }, [rows]);

  const dirtyCount = useMemo(() => {
    if (!rows) return 0;
    let n = 0;
    for (const r of rows) {
      const orig = r.rate_per_gram === null ? null : Number(r.rate_per_gram);
      const cur = values[r.purity_id] ?? null;
      if (cur !== null && cur !== orig) n++;
    }
    return n;
  }, [rows, values]);

  async function handleSave() {
    const payload = {
      rate_date: dateStr,
      rates: Object.entries(values)
        .filter(([, v]) => v !== null && v !== undefined && Number(v) > 0)
        .map(([purity_id, v]) => ({
          purity_id: Number(purity_id),
          rate_per_gram: String(v),
        })),
    };
    if (payload.rates.length === 0) {
      message.warning("Enter at least one rate before saving.");
      return;
    }
    try {
      await setRates.mutateAsync(payload);
      message.success(`Saved rates for ${date.format("DD MMM YYYY")}.`);
    } catch (err) {
      message.error(errorMessage(err, "Could not save rates"));
    }
  }

  const isToday = date.isSame(dayjs(), "day");

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          flexWrap: "wrap",
          gap: 12,
          marginBottom: 16,
        }}
      >
        <div>
          <Typography.Title level={3} style={{ marginBottom: 2 }}>
            Silver Rates
          </Typography.Title>
          <Typography.Text type="secondary">
            Set the per-gram rate for each purity. Once saved for a day it stays for
            that day.
          </Typography.Text>
        </div>
        <Space>
          <DatePicker
            value={date}
            onChange={(d) => d && setDate(d)}
            allowClear={false}
            format="DD MMM YYYY"
            disabledDate={(d) => d.isAfter(dayjs(), "day")}
          />
          {canManage && (
            <Button
              type="primary"
              icon={<SaveOutlined />}
              loading={setRates.isPending}
              onClick={handleSave}
            >
              Save {dirtyCount > 0 ? `(${dirtyCount})` : ""}
            </Button>
          )}
        </Space>
      </div>

      {!isToday && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={`You are ${date.isBefore(dayjs(), "day") ? "viewing/editing a past date" : "editing"}: ${date.format("DD MMM YYYY")}.`}
        />
      )}
      {!canManage && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="You have read-only access to rates. Ask an Admin to make changes."
        />
      )}

      <Row gutter={[16, 16]}>
        {groups.map(([groupName, list]) => (
          <Col xs={24} md={12} key={groupName}>
            <Card title={groupName} loading={isLoading}>
              <Space direction="vertical" style={{ width: "100%" }} size={12}>
                {(list ?? []).map((r) => (
                  <div
                    key={r.purity_id}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 12,
                    }}
                  >
                    <Space>
                      <Tag color="green" style={{ margin: 0 }}>
                        {r.purity_label}
                      </Tag>
                      {r.rate_per_gram !== null && (
                        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                          saved: ₹{Number(r.rate_per_gram).toLocaleString("en-IN")}
                        </Typography.Text>
                      )}
                    </Space>
                    <InputNumber
                      value={values[r.purity_id] ?? null}
                      onChange={(v) =>
                        setValues((prev) => ({ ...prev, [r.purity_id]: v }))
                      }
                      disabled={!canManage}
                      min={0}
                      step={0.5}
                      precision={2}
                      prefix="₹"
                      placeholder="rate / gm"
                      style={{ width: 150 }}
                    />
                  </div>
                ))}
              </Space>
            </Card>
          </Col>
        ))}
      </Row>
    </div>
  );
}
