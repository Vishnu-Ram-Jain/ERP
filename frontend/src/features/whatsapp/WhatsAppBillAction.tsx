/**
 * The saved bill's Send to WhatsApp button and its status tag (plan §9). Shown only for a customer bill that is not
 * cancelled, while sending is on, to users with whatsapp:send. ``?whatsapp=1`` (Add Sale, after a save) opens the
 * dialog when the bill can be sent; otherwise the parameter is dropped and nothing is shown (D8: the employee always
 * presses Send).
 */
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Button, Tag, Tooltip } from "antd";
import { WhatsAppOutlined } from "@ant-design/icons";
import { useAuth } from "@/core/auth";
import { useSaleWhatsApp, useWhatsAppStatus } from "./api";
import { SendInvoiceDialog } from "./SendInvoiceDialog";
import { STATUS, last, tagText } from "./sendRules";

export function WhatsAppBillAction({ saleId }: { saleId: number }) {
  const { can } = useAuth();
  const allowed = can("whatsapp:send");
  const { data: status } = useWhatsAppStatus();
  const { data: view } = useSaleWhatsApp(saleId, allowed && !!status?.active);
  const [params, setParams] = useSearchParams();
  const [open, setOpen] = useState(false);
  const asked = params.get("whatsapp") === "1";

  useEffect(() => {
    if (!asked) return;
    const decided = !allowed || status?.active === false || view !== undefined;
    if (!decided) return;
    if (view && view.eligible && view.can_send && !view.accepted && !view.in_flight) setOpen(true);
    setParams((p) => { p.delete("whatsapp"); return p; }, { replace: true });
  }, [asked, allowed, status?.active, view, setParams]);

  if (!allowed || !status?.active || !view || !view.eligible) return null;
  const latest = last(view);
  return (
    <>
      {latest && <Tag color={STATUS[latest.status]?.color} style={{ marginInlineEnd: 0 }}>{tagText(latest)}</Tag>}
      <Tooltip title={view.accepted && !view.can_resend ? "Sending it again needs the resend right." : undefined}>
        <Button icon={<WhatsAppOutlined />} onClick={() => setOpen(true)}>
          {view.accepted ? "Send again" : "Send to WhatsApp"}</Button>
      </Tooltip>
      <SendInvoiceDialog view={view} open={open} onClose={() => setOpen(false)} />
    </>
  );
}
