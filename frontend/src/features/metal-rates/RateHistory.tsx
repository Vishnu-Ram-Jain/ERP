import { useEffect, useMemo, useState } from "react";
import { App, Button, Card, Select, Space, Typography } from "antd";
import { Table } from "@/components/SortableTable";
import { DownloadOutlined, FilePdfOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { exportDoc } from "@/core/printDocument";
import { openPrintWindow } from "@/core/printWindow";
import dayjs from "dayjs";
import { errorMessage } from "@/core/api";
import { dateRangeError } from "@/core/listFilters";
import { DateFilter, FilterField, FilterGrid } from "@/components/FilterFields";
import { useRateGroups, useRateHistory, type RateHistoryQuery } from "./api";
import {
  HISTORY_EXPORT_COLUMNS, defaultPurityId, newestFirst, purityOptions, type HistoryFilters,
} from "./rateHistoryRules";

const inr = (v: string) =>
  `₹${Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/**
 * Rate History (Phase 3, item 2): the stored rates of one purity, newest first, with
 * From/To/Purity filters and an Excel download of the rows matching the applied filters.
 * Read-only: no stored rate is changed here.
 */
export function RateHistory() {
  const { message } = App.useApp();
  const { data: groups } = useRateGroups();
  const options = useMemo(() => purityOptions(groups ?? []), [groups]);
  const initialPurity = useMemo(() => defaultPurityId(groups ?? []), [groups]);

  const empty: HistoryFilters = { date_from: "", date_to: "", purity_id: initialPurity };
  const [draft, setDraft] = useState<HistoryFilters>(empty);
  const [applied, setApplied] = useState<HistoryFilters>(empty);

  // The configured purities arrive after the first render: default to 99.9 once known.
  useEffect(() => {
    if (initialPurity === null) return;
    setDraft((d) => (d.purity_id === null ? { ...d, purity_id: initialPurity } : d));
    setApplied((a) => (a.purity_id === null ? { ...a, purity_id: initialPurity } : a));
  }, [initialPurity]);

  const rangeError = dateRangeError(draft.date_from, draft.date_to);
  const query: RateHistoryQuery | null = applied.purity_id === null
    ? null
    : { purity_id: applied.purity_id, date_from: applied.date_from, date_to: applied.date_to };
  const { data, isFetching, error } = useRateHistory(query);
  const rows = useMemo(() => newestFirst(data ?? []), [data]);

  function search() {
    if (rangeError) { message.error(rangeError); return; }
    if (draft.purity_id === null) { message.error("Choose a Purity."); return; }
    setApplied(draft);
  }

  function reset() {
    const fresh = { date_from: "", date_to: "", purity_id: initialPurity };
    setDraft(fresh);
    setApplied(fresh);
  }

  async function download() {
    if (rows.length === 0) { message.info("There are no rates to download for the applied filters."); return; }
    try {
      const mod = await import("@/core/listExport");
      const label = options.find((o) => o.value === applied.purity_id)?.label ?? "Rate";
      mod.saveFile(mod.workbookBytes(`Rate History ${label}`, HISTORY_EXPORT_COLUMNS, rows),
        mod.exportFileName(`Rate_History_${label}`, "All"));
      message.success(`Downloaded ${rows.length} rate${rows.length === 1 ? "" : "s"} to Excel.`);
    } catch (e) {
      message.error(`The download failed: ${errorMessage(e)}`);
    }
  }

  return (
    <Card
      style={{ marginTop: 16 }}
      title="Rate History"
      extra={<Space>
        <Button icon={<DownloadOutlined />} onClick={download} disabled={isFetching}>Download Excel</Button>
        <Button icon={<FilePdfOutlined />} disabled={isFetching || rows.length === 0} onClick={() => {
          const label = options.find((o) => o.value === applied.purity_id)?.label ?? "Rate";
          void openPrintWindow("pdf").show(exportDoc(`Rate History ${label}`, undefined, HISTORY_EXPORT_COLUMNS, rows));
        }}>PDF</Button>
      </Space>}
    >
      <form onSubmit={(e) => { e.preventDefault(); search(); }}>
        <FilterGrid>
          <FilterField label="From Date">
            <DateFilter value={draft.date_from} status={rangeError ? "error" : undefined}
              onChange={(v) => setDraft({ ...draft, date_from: v })} />
          </FilterField>
          <FilterField label="To Date">
            <DateFilter value={draft.date_to} status={rangeError ? "error" : undefined}
              onChange={(v) => setDraft({ ...draft, date_to: v })} />
          </FilterField>
          <FilterField label="Purity">
            <Select style={{ width: "100%" }} value={draft.purity_id ?? undefined} options={options}
              showSearch optionFilterProp="label" onChange={(v) => setDraft({ ...draft, purity_id: v })} />
          </FilterField>
        </FilterGrid>
        {rangeError && <Typography.Text type="danger">{rangeError}</Typography.Text>}
        <Space style={{ display: "flex", marginBottom: 12 }}>
          <Button type="primary" htmlType="submit" icon={<SearchOutlined />}>Search</Button>
          <Button icon={<ReloadOutlined />} onClick={reset}>Reset</Button>
        </Space>
      </form>
      <Table
        size="middle"
        rowKey="rate_date"
        loading={isFetching}
        dataSource={rows}
        locale={{ emptyText: error ? errorMessage(error, "Could not load the rate history") : "No rates stored for these filters." }}
        pagination={{ defaultPageSize: 50, showSizeChanger: true, pageSizeOptions: [50, 200, 500], showTotal: (t) => `${t} rates` }}
        columns={[
          { title: "Date", dataIndex: "rate_date", render: (v: string) => dayjs(v).format("DD-MM-YYYY") },
          { title: "Rate per gram", dataIndex: "rate_per_gram", align: "right" as const, render: (v: string) => inr(v) },
        ]}
      />
    </Card>
  );
}
