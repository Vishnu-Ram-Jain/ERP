import type { ReactNode } from "react";
import { App, Button, Card, Dropdown, Table, Typography } from "antd";
import {
  DeleteOutlined,
  EditOutlined,
  MoreOutlined,
  PlusOutlined,
} from "@ant-design/icons";
import type { ColumnsType } from "antd/es/table";
import { estimateColWidth } from "@/components/DataTable";
import { GoldButton } from "@/components/GoldButton";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";

interface Props<T> {
  title: string;
  columns: ColumnsType<T>;
  data: T[] | undefined;
  loading?: boolean;
  rowKey?: string;
  addLabel?: string;
  onAdd?: () => void;
  /** Row actions — a default Action column (Edit + Delete) is rendered when provided. */
  onEdit?: (row: T) => void;
  onDelete?: (row: T) => void | Promise<void>;
  deleteTitle?: (row: T) => string;
  extra?: ReactNode;
}

/**
 * Simple, client-paginated list page for meta-data tables.
 * Convention: every table gets an Action column with at least Edit + Delete.
 */
export function MetaListPage<T extends object>({
  title,
  columns,
  data,
  loading,
  rowKey = "id",
  addLabel,
  onAdd,
  onEdit,
  onDelete,
  deleteTitle,
  extra,
}: Props<T>) {
  const { can } = useAuth();
  const { modal, message } = App.useApp();
  const canManage = can("product_meta:manage");

  const actionColumn: ColumnsType<T>[number] = {
    title: "Action",
    key: "action",
    fixed: "right",
    width: 90,
    render: (_v, row) => {
      const items = [
        onEdit && {
          key: "edit",
          icon: <EditOutlined />,
          label: "Edit",
          onClick: () => onEdit(row),
        },
        onDelete && {
          key: "delete",
          icon: <DeleteOutlined />,
          label: "Delete",
          danger: true,
          onClick: () =>
            modal.confirm({
              title: deleteTitle ? deleteTitle(row) : "Delete this record?",
              okText: "Delete",
              okButtonProps: { danger: true },
              onOk: async () => {
                try {
                  await onDelete(row);
                  message.success("Deleted");
                } catch (e) {
                  message.error(errorMessage(e));
                }
              },
            }),
        },
      ].filter(Boolean);
      return (
        <Dropdown menu={{ items: items as never }} trigger={["click"]}>
          <Button size="small" type="primary" ghost icon={<MoreOutlined />} />
        </Dropdown>
      );
    },
  };

  const allColumns = (
    canManage && (onEdit || onDelete) ? [...columns, actionColumn] : columns
  ).map((c) => ({
    ...c,
    width: c.width ?? (typeof c.title === "string" ? estimateColWidth(c.title) : 120),
  }));

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: 16,
        }}
      >
        <Typography.Title level={3} style={{ margin: 0 }}>
          {title}
        </Typography.Title>
        <div style={{ display: "flex", gap: 8 }}>
          {extra}
          {canManage && (addLabel || onAdd) && (
            <GoldButton icon={<PlusOutlined />} onClick={onAdd}>
              {addLabel ?? "Add"}
            </GoldButton>
          )}
        </div>
      </div>
      <Card styles={{ body: { padding: 0 } }}>
        <Table<T>
          rowKey={rowKey}
          columns={allColumns}
          dataSource={data ?? []}
          loading={loading}
          size="middle"
          scroll={{ x: "max-content", y: "calc(100vh - var(--silvix-header-h, 64px) - 256px)" }}
          pagination={false}
        />
      </Card>
    </div>
  );
}
