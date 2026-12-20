import { useNavigate, useParams } from "react-router-dom";
import { Button, Empty, Space, Spin } from "antd";
import { ArrowLeftOutlined, EditOutlined, FilePdfOutlined, PrinterOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { useProduct } from "./api";
import { AssetDetails, printAsset } from "./AssetDetails";
import { AssetHistory } from "./AssetHistory";
import { canEditAsset } from "./assetEdit";
import { openTagPrintPreview } from "@/features/tagPrint/openPreview";

/** Tag / Asset details opened from the Inventory list Tag Number link, with its Change
 *  History; an item in stock can be edited by users with inventory:update (ERP-DEV-033). */
export function AssetDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { can } = useAuth();
  const { data: p, isLoading } = useProduct(id ? Number(id) : undefined);

  if (isLoading) return <Spin style={{ marginTop: 60 }} />;
  if (!p) return <Empty description="Inventory item not found" style={{ marginTop: 60 }} />;

  return (
    <div>
      <Space style={{ marginBottom: 12, justifyContent: "space-between", width: "100%" }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate("/products/products/inventory")}>Back to Inventory</Button>
        <Space>
          {can("inventory:update") && canEditAsset(p) && (
            <Button type="primary" icon={<EditOutlined />} onClick={() => navigate(`/products/products/inventory/${p.id}/edit`)}>Edit</Button>
          )}
          {can("tag_print:print", "tag_print:reprint") && p.status === "in_stock" && (
            <Button icon={<PrinterOutlined />} onClick={() => openTagPrintPreview([p.id], `/products/products/inventory/${p.id}/view`)}>Print / Reprint Tag</Button>
          )}
          <Button icon={<FilePdfOutlined />} onClick={() => printAsset(p, can("sale:view_cost"))}>Export PDF</Button>
        </Space>
      </Space>
      <AssetDetails p={p} />
      <AssetHistory id={p.id} />
    </div>
  );
}
