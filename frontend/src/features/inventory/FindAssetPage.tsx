import { useState } from "react";
import { Button, Card, Empty, Input, Space, Spin, Typography } from "antd";
import { FilePdfOutlined, ReloadOutlined, SearchOutlined } from "@ant-design/icons";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useAssetByTag } from "./api";
import { AssetDetails, printAsset } from "./AssetDetails";

/** Find the Asset (no longer in the Products menu since 2026-12-22; the route stays): locate a tagged inventory item by its Tag Number. */
export function FindAssetPage() {
  const { can } = useAuth();
  const [input, setInput] = useState("");
  const [tag, setTag] = useState<string | null>(null);
  const { data: p, isLoading, isError, error } = useAssetByTag(tag);

  const view = () => setTag(input.trim() || null);
  const reset = () => { setInput(""); setTag(null); };

  return (
    <div>
      <Typography.Text type="secondary">Products / Find the Asset</Typography.Text>
      <Typography.Title level={4} style={{ margin: "4px 0 14px" }}>Find the Asset</Typography.Title>

      <Card size="small" style={{ marginBottom: 14 }}>
        <Space wrap>
          <Input allowClear style={{ width: 340 }} placeholder="Enter / scan Tag Number" prefix={<SearchOutlined style={{ color: "#94a3b8" }} />}
            value={input} onChange={(e) => setInput(e.target.value)} onPressEnter={view} />
          <Button type="primary" icon={<SearchOutlined />} onClick={view}>View Asset</Button>
          <Button icon={<ReloadOutlined />} onClick={reset}>Reset</Button>
          {p && <Button icon={<FilePdfOutlined />} onClick={() => printAsset(p, can("sale:view_cost"))}>Export PDF</Button>}
        </Space>
      </Card>

      {isLoading && <Spin />}
      {isError && <Card size="small"><Empty description={errorMessage(error, "No inventory item found for that Tag Number")} /></Card>}
      {p && <AssetDetails p={p} />}
      {!tag && !isLoading && (
        <Card size="small"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="Enter a Tag Number to view the asset details." /></Card>
      )}
    </div>
  );
}
