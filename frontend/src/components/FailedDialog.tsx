import { useEffect, useState } from "react";
import { Button, Modal } from "antd";
import { setFailedListener } from "./failedDialogState.ts";

/**
 * Owner-approved error dialog: red header "Failed" with a failure icon, the message,
 * and one acknowledgement button "OK". Used for refusals the user must acknowledge
 * (duplicate dealer invoice, overweight tagging).
 */

const RED = "#D32F2F";

/** The dialog's content (header, message, OK). Plain elements, so it can be rendered
 *  and checked on its own. */
export function FailedDialogContent({ message, onOk }: { message: string; onOk: () => void }) {
  return (
    <div role="alertdialog" aria-labelledby="failed-dialog-title" aria-describedby="failed-dialog-message">
      <div style={{ background: RED, color: "#fff", padding: "14px 20px", display: "flex", alignItems: "center", gap: 10, borderRadius: "8px 8px 0 0" }}>
        <svg width="22" height="22" viewBox="0 0 24 24" aria-hidden="true" focusable="false">
          <circle cx="12" cy="12" r="11" fill="#fff" />
          <path d="M8 8l8 8M16 8l-8 8" stroke={RED} strokeWidth="2.4" strokeLinecap="round" />
        </svg>
        <span id="failed-dialog-title" style={{ fontSize: 18, fontWeight: 700 }}>Failed</span>
      </div>
      <div id="failed-dialog-message" style={{ padding: "20px 22px 8px", fontSize: 15, lineHeight: 1.5, color: "#1f2937" }}>
        {message}
      </div>
      <div style={{ padding: "12px 22px 18px", textAlign: "right" }}>
        <Button type="primary" danger onClick={onOk} autoFocus style={{ minWidth: 88 }}>OK</Button>
      </div>
    </div>
  );
}

export function FailedDialog({ open, message, onOk }: { open: boolean; message: string; onOk: () => void }) {
  return (
    <Modal
      open={open}
      onCancel={onOk}
      footer={null}
      closable={false}
      centered
      width={440}
      destroyOnClose
      styles={{ content: { padding: 0, overflow: "hidden" } }}
    >
      <FailedDialogContent message={message} onOk={onOk} />
    </Modal>
  );
}

/** Mounted once (app layout): shows the dialog whenever ``showFailed`` is called. */
export function FailedDialogHost() {
  const [message, setMessage] = useState<string | null>(null);
  useEffect(() => setFailedListener(setMessage), []);
  return <FailedDialog open={message !== null} message={message ?? ""} onOk={() => setMessage(null)} />;
}
