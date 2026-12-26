import { useState } from "react";
import { Tabs, Typography } from "antd";
import { useAuth } from "@/core/auth";
import { CodesTab } from "./CodesTab";
import { GiftItemsTab } from "./GiftItemsTab";
import { MissingTab } from "./MissingTab";
import { OptionsTab } from "./OptionsTab";
import { RegistrationTab } from "./RegistrationTab";
import { TaxRatesTab } from "./TaxRatesTab";

/** /settings/gst (GST Phase 1A): the shop's registration, the statutory codes and rates, the Tax Master, the
 *  options of the GST register and the GST details still missing. Seen with gst:read, changed with gst:settings. */
export function GstSettingsPage() {
  const { can } = useAuth();
  const [tab, setTab] = useState("registration");
  const edit = can("gst:settings");
  return (
    <div>
      <Typography.Text type="secondary">Settings / GST</Typography.Text>
      <Typography.Title level={4} style={{ margin: "4px 0 8px" }}>GST</Typography.Title>
      <Tabs activeKey={tab} onChange={setTab} destroyInactiveTabPane items={[
        { key: "registration", label: "Registration", children: <RegistrationTab edit={edit} /> },
        { key: "codes", label: "Codes and rates", children: <CodesTab edit={edit} /> },
        { key: "taxes", label: "Tax rates", children: <TaxRatesTab edit={edit} /> },
        { key: "options", label: "Register and options", children: <OptionsTab edit={edit} /> },
        { key: "gifts", label: "Gift items", children: <GiftItemsTab edit={edit} /> },
        { key: "missing", label: "Missing details", children: <MissingTab edit={edit} /> },
      ]} />
    </div>
  );
}
