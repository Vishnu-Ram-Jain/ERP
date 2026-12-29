import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  App,
  Button,
  Card,
  DatePicker,
  InputNumber,
  Space,
  Table,
  Tag,
  Typography,
} from "antd";
import { SaveOutlined } from "@ant-design/icons";
import dayjs, { type Dayjs } from "dayjs";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";
import { type DailyRateRow, useDailyRates, useRatePreview, useSetBaseRate } from "./api";
import { RateHistory } from "./RateHistory";

/** A positive rupee amount with at most two decimals (what the backend accepts). */
const VALID_RATE = /^\d{1,12}(\.\d{1,2})?$/;

function normalise(v: string | null): string | null {
  if (v === null || v === "") return null;
  const t = v.trim();
  return VALID_RATE.test(t) && Number(t) > 0 ? Number(t).toFixed(2) : null;
}

const inr = (v: string | null) =>
  v === null ? null : `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function RateEntryPage() {
  const { can } = useAuth();
  const { message } = App.useApp();
  const canManage = can("metal_rate:manage");

  const [date, setDate] = useState<Dayjs>(dayjs());
  const dateStr = date.format("YYYY-MM-DD");
  const isToday = date.isSame(dayjs(), "day");

  const { data: rows, isLoading } = useDailyRates(dateStr);
  const saveBase = useSetBaseRate();

  const savedBase = useMemo(
    () => (rows ?? []).find((r) => r.is_base)?.rate_per_gram ?? null,
    [rows],
  );

  // The one editable value: the 99.9 rate. Seeded from the saved rate of the chosen date.
  const [input, setInput] = useState<string | null>(null);
  useEffect(() => {
    setInput(savedBase === null ? null : Number(savedBase).toFixed(2));
  }, [savedBase, dateStr]);

  // Debounce what we ask the backend to preview.
  const entered = normalise(input);
  const [debounced, setDebounced] = useState<string | null>(null);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(entered), 300);
    return () => clearTimeout(t);
  }, [entered]);

  const changed = entered !== null && entered !== (savedBase === null ? null : Number(savedBase).toFixed(2));
  const preview = useRatePreview(canManage && changed && debounced === entered ? debounced : null);

  const showPreview = changed && preview.data !== undefined;
  const tableRows: DailyRateRow[] = showPreview ? preview.data! : rows ?? [];
  const priced = (rows ?? []).filter((r) => r.rate_per_gram !== null).length;

  async function handleSave() {
    if (entered === null) {
      message.warning("Enter a valid 99.9 silver rate (more than 0, up to 2 decimals).");
      return;
    }
    try {
      const saved = await saveBase.mutateAsync({ rate_date: dateStr, base_rate: entered });
      message.success(
        `Saved ${inr(entered)}/gm for 99.9 on ${date.format("DD MMM YYYY")} · ${saved.length - 1} other purities calculated.`,
      );
    } catch (err) {
      message.error(errorMessage(err, "Could not save the rate"));
    }
  }

  const columns = [
    { title: "Group", dataIndex: "group_name", key: "group" },
    {
      title: "Purity",
      dataIndex: "purity_label",
      key: "purity",
      render: (v: string) => <Tag style={{ margin: 0 }}>{v}</Tag>,
    },
    {
      title: "Source",
      key: "source",
      render: (r: DailyRateRow) =>
        r.is_base ? <Tag color="green">Entered</Tag> : <Typography.Text type="secondary">Calculated</Typography.Text>,
    },
    {
      title: "Rate / gram",
      dataIndex: "rate_per_gram",
      key: "rate",
      align: "right" as const,
      render: (v: string | null) =>
        v === null ? <Typography.Text type="secondary">Not set</Typography.Text> : <strong>{inr(v)}</strong>,
    },
  ];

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
            Silver Rate
          </Typography.Title>
          <Typography.Text type="secondary">
            Enter the day's rate for 99.9 silver. Every other purity is calculated automatically
            (rate × purity ÷ 100).
          </Typography.Text>
        </div>
        <DatePicker
          value={date}
          onChange={(d) => d && setDate(d)}
          allowClear={false}
          format="DD MMM YYYY"
          disabledDate={(d) => d.isAfter(dayjs(), "day")}
        />
      </div>

      {!isToday && (
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 16 }}
          message={`You are viewing ${date.format("DD MMM YYYY")}. Saving changes the rates of that day only.`}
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

      {rows && !rows.some((r) => r.is_base) && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }}
          message="There is no 99.9 purity yet. Add it under Products > Master Data > Purity, then enter the rate." />
      )}

      <Card style={{ marginBottom: 16 }} loading={isLoading}>
        <Space align="end" wrap size={16}>
          <div>
            <Typography.Text strong>Silver Rate (99.9 Purity)</Typography.Text>
            <div style={{ marginTop: 6 }}>
              <InputNumber<string>
                stringMode
                value={input}
                onChange={(v) => setInput(v)}
                disabled={!canManage}
                min="0.01"
                precision={2}
                step="0.5"
                prefix="₹"
                addonAfter="/ gram"
                placeholder="e.g. 250.00"
                style={{ width: 240 }}
                onPressEnter={canManage ? handleSave : undefined}
              />
            </div>
          </div>
          {canManage && (
            <Button
              type="primary"
              icon={<SaveOutlined />}
              loading={saveBase.isPending}
              disabled={entered === null || !changed}
              onClick={handleSave}
            >
              Save rate
            </Button>
          )}
          <Typography.Text type="secondary">
            {savedBase === null
              ? `No rate saved for ${date.format("DD MMM YYYY")} yet.`
              : `Saved for ${date.format("DD MMM YYYY")}: ${inr(savedBase)} / gram`}
          </Typography.Text>
        </Space>
        {input !== null && input !== "" && entered === null && (
          <div style={{ marginTop: 8 }}>
            <Typography.Text type="danger">Enter a rate above 0 with at most 2 decimals.</Typography.Text>
          </div>
        )}
      </Card>

      <Card
        title={showPreview ? "Preview — not saved yet" : "Rates for all purities"}
        extra={
          showPreview ? (
            <Tag color="gold">Calculated from {inr(entered)}</Tag>
          ) : (
            <Typography.Text type="secondary">
              {priced} / {(rows ?? []).length} purities priced
            </Typography.Text>
          )
        }
      >
        <Table
          size="middle"
          loading={isLoading || (changed && preview.isFetching && !showPreview)}
          columns={columns}
          dataSource={tableRows}
          rowKey="purity_id"
          pagination={false}
        />
        <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
          Only the 99.9 rate is entered. All other rates are calculated by the system from it and
          cannot be edited individually.
        </Typography.Paragraph>
      </Card>

      <RateHistory />
    </div>
  );
}
