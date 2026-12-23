import { useState } from "react";
import { Form, Input, Radio, Space, Typography } from "antd";
import { errorMessage } from "@/core/api";
import { useAuth } from "@/core/auth";
import { saveCustomerNumber } from "./api";
import { type Capture, type CaptureResult, captureResult, creationBody, DEFAULT_CAPTURE } from "./numberRules";
import { displayNumber, suggestFromMobile } from "./phoneRules";

/**
 * The WhatsApp number asked for while creating a customer (D12, D14). Always shown (owner 2026-12-23: numbers are
 * collected before the Meta setup is finished), to whoever may create or edit customers. It is NOT part of the
 * customer payload (D6): after the customer is created, `afterCreate` saves it with a second request. If that fails,
 * the customer still exists and the caller says so.
 */
export function useWhatsAppCapture(mobile: string | null | undefined) {
  const { can } = useAuth();
  const shown = can("customer:create", "customer:update");
  const [capture, setCapture] = useState<Capture>(DEFAULT_CAPTURE);
  const result: CaptureResult = shown ? captureResult(capture, mobile) : { kind: "skip" };

  /** Null when saved or nothing to save; otherwise the reason it was not saved. */
  async function afterCreate(customerId: number): Promise<string | null> {
    const body = creationBody(result);
    if (!body) return null;
    try {
      await saveCustomerNumber(customerId, body);
      return null;
    } catch (e) {
      return errorMessage(e);
    }
  }
  const field = shown ? <WhatsAppCaptureField mobile={mobile} value={capture} onChange={setCapture} result={result} /> : null;
  return { shown, result, field, afterCreate, reset: () => setCapture(DEFAULT_CAPTURE) };
}

export const notSavedMessage = (reason: string) =>
  `The customer was added, but the WhatsApp number was not saved (${reason}). It can be entered on the customer profile or when sending a bill.`;

function WhatsAppCaptureField({ mobile, value, onChange, result }: {
  mobile: string | null | undefined; value: Capture; onChange: (c: Capture) => void; result: CaptureResult;
}) {
  const suggested = suggestFromMobile(mobile);
  const error = result.kind === "error" ? result.message : undefined;
  return (
    <Form.Item label="WhatsApp number (for invoices)" validateStatus={error ? "error" : undefined} help={error}
      extra="Ask the customer for the number to send bills to on WhatsApp.">
      <Radio.Group value={value.mode} onChange={(e) => onChange({ ...value, mode: e.target.value })}>
        <Space direction="vertical">
          <Radio value="mobile">
            Same as mobile{" "}
            <Typography.Text type="secondary">{suggested ? displayNumber(suggested) : (mobile ?? "").trim() ? "(not a valid WhatsApp mobile)" : ""}</Typography.Text>
          </Radio>
          <Radio value="other">Another number</Radio>
          {value.mode === "other" && (
            <Input autoFocus aria-label="WhatsApp number" placeholder="10-digit mobile, or + and country code" maxLength={25}
              value={value.other} onChange={(e) => onChange({ ...value, other: e.target.value })} style={{ maxWidth: 280 }} />
          )}
          <Radio value="none">No WhatsApp</Radio>
          <Radio value="later">Not given now</Radio>
        </Space>
      </Radio.Group>
    </Form.Item>
  );
}
