import { useState } from "react";
import { Button, Input, Modal, Select, Space, App } from "antd";
import { PlusOutlined } from "@ant-design/icons";
import { useAddLookup, useLookup } from "@/features/lookups/api";
import { useAuth } from "@/core/auth";
import { errorMessage } from "@/core/api";

interface Props {
  category: string;
  value?: number | null;
  onChange?: (value: number | null) => void;
  placeholder?: string;
  allowAdd?: boolean;
}

/**
 * A dropdown backed by lookup master-data. Admins get a "+" button beside it to
 * add a new option inline (via a small modal). The Select itself stays a plain
 * AntD Select so option selection behaves normally.
 */
export function LookupSelect({
  category,
  value,
  onChange,
  placeholder = "Select…",
  allowAdd = true,
}: Props) {
  const { data, isLoading } = useLookup(category);
  const add = useAddLookup(category);
  const { can } = useAuth();
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [newLabel, setNewLabel] = useState("");

  const canAdd = allowAdd && can("lookup:manage");

  async function handleAdd() {
    const label = newLabel.trim();
    if (!label) return;
    try {
      const item = await add.mutateAsync(label);
      setNewLabel("");
      setOpen(false);
      onChange?.(item.id);
      message.success(`Added "${label}"`);
    } catch (err) {
      message.error(errorMessage(err, "Could not add"));
    }
  }

  const select = (
    <Select
      showSearch
      allowClear
      loading={isLoading}
      placeholder={placeholder}
      value={value ?? undefined}
      onChange={(v) => onChange?.(v ?? null)}
      optionFilterProp="label"
      options={(data ?? []).map((i) => ({ value: i.id, label: i.label }))}
      style={{ width: "100%" }}
    />
  );

  if (!canAdd) return select;

  return (
    <>
      <Space.Compact style={{ width: "100%" }}>
        {select}
        <Button icon={<PlusOutlined />} onClick={() => setOpen(true)} />
      </Space.Compact>
      <Modal
        title="Add new option"
        open={open}
        onCancel={() => setOpen(false)}
        onOk={handleAdd}
        okText="Add"
        confirmLoading={add.isPending}
        width={380}
      >
        <Input
          placeholder="Enter a new value"
          value={newLabel}
          onChange={(e) => setNewLabel(e.target.value)}
          onPressEnter={handleAdd}
          autoFocus
        />
      </Modal>
    </>
  );
}
