import { useNavigate, useParams } from "react-router-dom";
import { Button, Empty, Space, Spin } from "antd";
import { ArrowLeftOutlined, FilePdfOutlined } from "@ant-design/icons";
import { useProduct } from "./api";
import { AssetDetails, printAsset } from "./AssetDetails";

/** Read-only Tag / Asset details opened from the Inventory list Tag Number link. */
export function AssetDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data: p, isLoading } = useProduct(id ? Number(id) : undefined);

  if (isLoading) return <Spin style={{ marginTop: 60 }} />;
  if (!p) return <Empty description="Inventory item not found" style={{ marginTop: 60 }} />;

  return (
    <div>
      <Space style={{ marginBottom: 12, justifyContent: "space-between", width: "100%" }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/products/products/inventory")}>Back to Inventory</Button>
        <Button icon={<FilePdfOutlined />} onClick={() => printAsset(p)}>Export PDF</Button>
      </Space>
      <AssetDetails p={p} />
    </div>
  );
}
