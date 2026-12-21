/**
 * A row's actions (owner 2026-12-20): a gear button at the far left of the row that opens every option
 * the user may take (View, Edit, Cancel…). The column header shows a gear too, in place of "Action".
 * Used by every table's action column, always the first column, kept in view (fixed left).
 */
import { Button, Dropdown, Tooltip, type MenuProps } from "antd";
import { SettingOutlined } from "@ant-design/icons";

export const ACTION_COLUMN_WIDTH = 56;

/** The action column's header: a gear in place of the word "Action". */
export function ActionHeader() {
  return <Tooltip title="Actions"><SettingOutlined aria-label="Actions" /></Tooltip>;
}

export function RowActions({ items, disabled }: { items: MenuProps["items"]; disabled?: boolean }) {
  const none = !items || items.filter(Boolean).length === 0;
  return (
    <Dropdown menu={{ items }} trigger={["click"]} disabled={disabled || none} placement="bottomLeft">
      <Button size="small" type="text" aria-label="Actions" icon={<SettingOutlined style={{ fontSize: 16 }} />}
        onClick={(e) => e.stopPropagation()} />
    </Dropdown>
  );
}
