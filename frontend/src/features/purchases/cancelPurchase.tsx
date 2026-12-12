import { Input } from "antd";
import type { useAppProps } from "antd/es/app/context";
import { errorMessage } from "@/core/api";
import type { useCancelPurchase } from "./api";

/**
 * Confirm + reason dialog for cancelling a POSTED purchase. Nothing is deleted: the
 * purchase keeps its Receipt No and becomes read-only, and every in-stock piece tagged
 * from it is reversed out of live stock (Tag Numbers are kept, never reused).
 */
export function confirmCancelPurchase(
  app: Pick<useAppProps, "modal" | "message">,
  cancel: ReturnType<typeof useCancelPurchase>,
  p: { id: number; receipt_no: string | null; tagged_qty?: number },
  onDone?: () => void,
) {
  let reason = "";
  app.modal.confirm({
    title: `Cancel purchase ${p.receipt_no}?`,
    width: 480,
    content: (
      <div>
        <p style={{ marginBottom: 6 }}>
          The purchase is kept (with its Purchase ID) but becomes read-only and drops out of the totals.
          {p.tagged_qty
            ? ` Its ${p.tagged_qty} tagged piece(s) will be reversed out of live stock — their Tag Numbers are kept for history.`
            : " Any pieces tagged from it will be reversed out of live stock."}
        </p>
        <p style={{ marginBottom: 6 }}>This cannot be undone.</p>
        <Input.TextArea rows={2} placeholder="Reason (required)" onChange={(e) => { reason = e.target.value; }} />
      </div>
    ),
    okText: "Cancel Purchase", okButtonProps: { danger: true }, cancelText: "Keep",
    onOk: async () => {
      if (reason.trim().length < 5) {
        app.message.error("Enter a reason (min 5 characters).");
        throw new Error("reason required"); // keeps the dialog open
      }
      try {
        const d = await cancel.mutateAsync({ id: p.id, reason: reason.trim() });
        app.message.success(`Purchase ${d.receipt_no} cancelled${d.tagged_qty ? ` — ${d.tagged_qty} piece(s) reversed` : ""}`);
        onDone?.();
      } catch (e) { app.message.error(errorMessage(e)); }
    },
  });
}
