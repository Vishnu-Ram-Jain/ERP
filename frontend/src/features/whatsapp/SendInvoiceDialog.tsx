/**
 * "Send invoice on WhatsApp" (plan §9, D8, D12, D16): the employee checks the number and presses Send. No amounts are
 * shown, as in the message. While the dialog is open it follows the attempt every 2 s; closed, the send continues and
 * the bill's tag shows the result.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Alert, Button, Checkbox, Descriptions, Input, Modal, Radio, Space, Steps, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { newIdempotencyKey } from "@/features/inventory/api";
import { type Attempt, type SaleWhatsApp, useAttempt, useSendInvoice } from "./api";
import { INVALID_NUMBER, parseWhatsAppNumber } from "./phoneRules";
import {
  KIND_LABEL, SOURCE_TEXT, STEPS, type SaveChoice, fmtTime, inFlight, kindOf, last, lastDone, resultText, saveOffer,
  sendBody, stepOf,
} from "./sendRules";

const fmtDay = (d: string) => d.split("-").reverse().join("-");

export function SendInvoiceDialog({ view, open, onClose }: { view: SaleWhatsApp; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const send = useSendInvoice(view.sale_id);
  const suggested = view.suggestion?.display ?? "";
  const [raw, setRaw] = useState(suggested);
  const [editing, setEditing] = useState(!view.suggestion);
  const [choice, setChoice] = useState<SaveChoice>("save");
  const [ack, setAck] = useState(false);
  const [problem, setProblem] = useState("");
  const [attemptId, setAttemptId] = useState<number | null>(view.in_flight?.id ?? null);
  const keyRef = useRef(newIdempotencyKey());
  const { data: attempt } = useAttempt(open ? attemptId : null, inFlight);

  const number = parseWhatsAppNumber(raw);
  const offer = useMemo(() => saveOffer(view, number), [view, number]);
  const { kind } = kindOf(view);
  const previous = last(view);
  const done = lastDone(view);

  // Each opening starts from the bill's current state; a choice resets to its default when the number changes.
  useEffect(() => {
    if (!open) return;
    setRaw(view.suggestion?.display ?? ""); setEditing(!view.suggestion); setAck(false); setProblem("");
    setAttemptId(view.in_flight?.id ?? null); keyRef.current = newIdempotencyKey();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  useEffect(() => setChoice(offer.preset), [offer.mode, offer.preset]);
  // When the attempt is answered the bill's WhatsApp state (its tag, Retry / Send again) is read again.
  const settled = !!attempt && !inFlight(attempt);
  useEffect(() => {
    if (settled) qc.invalidateQueries({ queryKey: ["whatsapp", "sale", view.sale_id] });
  }, [settled, qc, view.sale_id]);

  async function submit() {
    const r = sendBody(view, raw, choice, ack);
    if ("problem" in r) { setProblem(r.problem); return; }
    setProblem("");
    try {
      const a = await send.mutateAsync({ body: r.body, key: keyRef.current });
      setAttemptId(a.id);
      keyRef.current = newIdempotencyKey();           // the next request (a retry) is a new one
    } catch (e) {
      keyRef.current = newIdempotencyKey();           // a refused request may be corrected and sent again
      setProblem(errorMessage(e, "The invoice could not be queued."));
    }
  }

  const following: Attempt | undefined = attemptId ? attempt : undefined;
  const header = (
    <Descriptions size="small" column={1} style={{ marginBottom: 12 }}>
      <Descriptions.Item label="Customer">{view.customer_name}</Descriptions.Item>
      <Descriptions.Item label="Invoice">{view.bill_no} · {fmtDay(view.bill_date)}</Descriptions.Item>
    </Descriptions>
  );

  if (attemptId) {
    const a = following;
    const moving = !a || inFlight(a);
    const failed = a?.status === "failed";
    const uncertain = a?.status === "uncertain";
    return (
      <Modal open={open} title="Send invoice on WhatsApp" onCancel={onClose} destroyOnClose
        footer={moving ? <Button onClick={onClose}>Close (the send continues)</Button>
          : <Space>{(failed || uncertain) && view.can_send && <Button onClick={() => { setAttemptId(null); setEditing(true); }}>Change number and send</Button>}
            {(failed || uncertain) && view.can_send && <Button type="primary" onClick={() => setAttemptId(null)}>{uncertain ? "Send again" : "Retry"}</Button>}
            <Button onClick={onClose}>Close</Button></Space>}>
        {header}
        <Typography.Paragraph>To <b>{a?.recipient ?? raw}</b></Typography.Paragraph>
        <Steps size="small" direction="vertical" current={a ? stepOf(a.status) : 0}
          status={failed ? "error" : uncertain ? "error" : moving ? "process" : "finish"}
          items={STEPS.map((title) => ({ title }))} />
        {a && !moving && (
          <Alert style={{ marginTop: 12 }} showIcon type={failed ? "error" : uncertain ? "warning" : "success"}
            message={resultText(a, view.delivery_status)}
            description={failed ? "Retry sends the same invoice to the same number. Change number and send lets you correct it first." : undefined} />
        )}
        {a && a.status === "pending" && a.next_attempt_at && (
          <Typography.Paragraph type="secondary" style={{ marginTop: 8 }}>WhatsApp is busy; trying again automatically at {fmtTime(a.next_attempt_at)}.</Typography.Paragraph>
        )}
      </Modal>
    );
  }

  const uncertainBefore = previous?.status === "uncertain";
  const canGo = view.can_send && (kind !== "resend" || view.can_resend) && !offer.blocked;
  return (
    <Modal open={open} title="Send invoice on WhatsApp" onCancel={onClose} destroyOnClose
      footer={<Space><Button onClick={onClose}>Not now</Button>
        <Button type="primary" loading={send.isPending} disabled={!canGo} onClick={submit}>
          {kind === "resend" ? KIND_LABEL.resend : kind === "retry" && !editing ? KIND_LABEL.retry : "Send to WhatsApp"}</Button></Space>}>
      {header}
      {done && (
        <Alert style={{ marginBottom: 12 }} type="info" showIcon
          message={`Already accepted on ${fmtTime(done.accepted_at)} to ${done.recipient}.`}
          description={<>{view.changed_since_sent && <div>The bill was revised after it was sent; the revised invoice will be sent.</div>}
            {!view.can_resend && <div>Sending it again needs the resend right.</div>}</>} />
      )}
      {previous?.status === "failed" && (
        <Alert style={{ marginBottom: 12 }} type="error" showIcon message={`The last attempt failed: ${previous.error_title || "not sent."}`} />
      )}
      {uncertainBefore && (
        <Alert style={{ marginBottom: 12 }} type="warning" showIcon message={resultText(previous!, view.delivery_status)}
          description={<Checkbox checked={ack} onChange={(e) => setAck(e.target.checked)}>I checked with the customer: send it again</Checkbox>} />
      )}
      {view.no_whatsapp && (
        <Alert style={{ marginBottom: 12 }} type="warning" showIcon
          message={`${view.customer_name} has no WhatsApp on record. Enter a number to send anyway.`}
          description={offer.blocked ? "Only someone who can change customers can send to a new number." : "The number you enter is saved as the customer's WhatsApp number."} />
      )}

      <Typography.Text strong>WhatsApp number</Typography.Text>
      {!editing ? (
        <div style={{ margin: "4px 0 8px" }}>
          <Space><Typography.Text style={{ fontSize: 16 }}>{suggested}</Typography.Text>
            <Button size="small" onClick={() => setEditing(true)}>Change</Button></Space>
          <div><Typography.Text type="secondary">
            {view.suggestion?.source === "stored_whatsapp" ? SOURCE_TEXT.stored : SOURCE_TEXT.mobile}</Typography.Text></div>
        </div>
      ) : (
        <div style={{ margin: "4px 0 8px" }}>
          <Input autoFocus value={raw} onChange={(e) => setRaw(e.target.value)} placeholder="10-digit mobile or +country code"
            status={raw.trim() && !number ? "error" : undefined} style={{ maxWidth: 300 }} onPressEnter={submit} />
          {raw.trim() && !number ? <div><Typography.Text type="danger">{INVALID_NUMBER}</Typography.Text></div>
            : !view.suggestion && !view.no_whatsapp && <div><Typography.Text type="secondary">{SOURCE_TEXT.none}</Typography.Text></div>}
        </div>
      )}

      {number && offer.mode === "tick" && (
        <Checkbox checked={choice === "save"} onChange={(e) => setChoice(e.target.checked ? "save" : "once")}>
          Save as WhatsApp number for future bills</Checkbox>
      )}
      {number && offer.mode === "choose" && (
        <Radio.Group value={choice} onChange={(e) => setChoice(e.target.value as SaveChoice)}>
          <Space direction="vertical">
            <Radio value="once">This invoice only</Radio>
            <Radio value="save">Save as {view.customer_name}'s WhatsApp number</Radio>
          </Space>
        </Radio.Group>
      )}
      {number && offer.mode === "choose" && choice === "save" && offer.replaces && (
        <div style={{ marginTop: 6 }}><Typography.Text type="warning">The saved number changes: {offer.replaces} → {raw}</Typography.Text></div>
      )}
      {problem && <Alert style={{ marginTop: 12 }} type="error" showIcon message={problem} />}
      {!view.delivery_status && <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
        Delivery to the phone is not tracked yet: the result shows whether WhatsApp accepted the invoice.</Typography.Paragraph>}
    </Modal>
  );
}
