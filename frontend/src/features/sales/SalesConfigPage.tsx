import { App, Alert, Button, Card, Space, Switch, Typography } from "antd";
import { useEffect, useState } from "react";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { useSalesConfig, useSaveSalesConfig } from "./api";

/** Settings → Sales Configuration (owner 2026-12-24). Changed with print_settings:manage, like Bill Print Configuration. */
export function SalesConfigPage() {
  const { message } = App.useApp();
  const { can } = useAuth();
  const manage = can("print_settings:manage");
  const { data, isLoading, error } = useSalesConfig();
  const save = useSaveSalesConfig();
  const [allow, setAllow] = useState(false);
  useEffect(() => { if (data) setAllow(data.settings.allow_non_tag_entry); }, [data]);
  const changed = data !== undefined && allow !== data.settings.allow_non_tag_entry;

  async function onSave() {
    if (!data) return;
    try {
      await save.mutateAsync({ base_version: data.version, settings: { allow_non_tag_entry: allow } });
      message.success("Sales Configuration saved");
    } catch (e) {
      message.error(errorMessage(e, "Could not save the Sales Configuration"));
    }
  }

  return (
    <Card loading={isLoading}>
      <Typography.Title level={4} style={{ marginTop: 0 }}>Sales Configuration</Typography.Title>
      {error ? <Alert type="error" showIcon message={errorMessage(error, "Could not load the Sales Configuration.")} /> : null}
      <Card size="small" style={{ maxWidth: 720 }}>
        <Space align="start" size={16}>
          <Switch checked={allow} onChange={setAllow} disabled={!manage} aria-label="Allow Non-Tag Entry from Add Sale" />
          <div>
            <Typography.Text strong>Allow Non-Tag Entry from Add Sale</Typography.Text>
            <Typography.Paragraph type="secondary" style={{ margin: "4px 0 0" }}>
              Shows the Non-Tag Entry button on Add Sale. Saving that form adds the item to stock with a new Tag Number
              (same rules and Purchase Value as Products → Non-Tag Entry) and puts it on the bill. Only people who may
              add stock can use it. If the bill is not saved, the item stays in stock.
            </Typography.Paragraph>
          </div>
        </Space>
      </Card>
      <Space style={{ marginTop: 16 }}>
        <Button type="primary" disabled={!manage || !changed} loading={save.isPending} onClick={onSave}>Save</Button>
        <Button disabled={!changed} onClick={() => data && setAllow(data.settings.allow_non_tag_entry)}>Reset</Button>
      </Space>
    </Card>
  );
}
