/** Parts shared by the tagging dialogs (from a purchase line, and for a Product Order): the Category / Subcategory /
 *  Section pickers of a piece, and the recovery of a tagging whose answer was lost (see tagOperations.ts). */
import { Alert, Button, Select } from "antd";
import { RedoOutlined, SaveOutlined } from "@ant-design/icons";
import dayjs from "dayjs";
import { useCategoryOptions, useSections, useSubcategoryOptions } from "@/features/products/api";
import type { IncompatibleAck, PendingTagOperation } from "./tagOperations";
import { subcategoriesFor, withCategory, type PieceClass } from "./tagRows";

export const wt = (v: string | number) => Number(v).toFixed(3);
export const num = (v: unknown) => Number(v ?? 0) || 0;

/** Short description of what an operation tags (for the recovery prompts). */
export const describeOp = (op: PendingTagOperation) => {
  if (op.incompatible) return "a saved tagging request that cannot be read";
  const p = op.payload as { quantity?: number; items?: { gross_wt?: string }[] };
  if (typeof p.quantity === "number") return `${p.quantity} piece(s)`;
  const items = p.items ?? [];
  return `${items.length} piece(s), ${wt(items.reduce((s, i) => s + num(i.gross_wt), 0))} g`;
};

/** Category / Subcategory / Section picker of one piece (or of a common row). */
export function PieceClassSelect({ cls, onChange, part, width = 140 }: {
  cls: PieceClass; onChange: (c: PieceClass) => void; part: keyof PieceClass; width?: number | string;
}) {
  const { data: sections } = useSections();
  const { data: categories } = useCategoryOptions();
  const subs = useSubcategoryOptions().data ?? [];
  const common = { showSearch: true, optionFilterProp: "label", style: { width } };
  if (part === "category_id") {
    return <Select {...common} placeholder="Category" status={cls.category_id === null ? "error" : undefined}
      value={cls.category_id ?? undefined} onChange={(v: number | undefined) => onChange(withCategory(cls, v ?? null, subs))}
      options={(categories ?? []).map((c) => ({ value: c.id, label: c.name }))} />;
  }
  if (part === "subcategory_id") {
    return <Select {...common} placeholder="Subcategory" status={cls.subcategory_id === null ? "error" : undefined}
      value={cls.subcategory_id ?? undefined} onChange={(v: number | undefined) => onChange({ ...cls, subcategory_id: v ?? null })}
      options={subcategoriesFor(subs, cls.category_id).map((x) => ({ value: x.id, label: x.name }))} />;
  }
  return <Select {...common} placeholder="Section" status={cls.section_id === null ? "error" : undefined}
    value={cls.section_id ?? undefined} onChange={(v: number | undefined) => onChange({ ...cls, section_id: v ?? null })}
    options={(sections ?? []).map((x) => ({ value: x.id, label: x.name }))} />;
}

/** Why a stored entry cannot be used (shown to the employee). */
const INCOMPATIBLE_TEXT: Record<string, string> = {
  unsupported_version: "it was saved by a different version of this app",
  fingerprint_mismatch: "its saved request no longer matches its own check value",
  corrupt: "its saved data is damaged",
  unidentified: "its saved data cannot be attributed to a purchase line",
};

export interface PendingTagProps {
  /** An earlier operation on this line whose outcome is not confirmed yet. */
  pendingOp: PendingTagOperation | null;
  running: boolean;
  /** Re-reads the source, then clears a conflict the server confirmed was never committed. */
  onAcknowledge: (op: PendingTagOperation) => Promise<void>;
  /** Asks the server whether the caller's own request under the operation's key was committed. */
  onCheckStatus: (op: PendingTagOperation) => Promise<void>;
  /** Set after a status check found nothing recorded for this incompatible entry. */
  incompatibleAck: IncompatibleAck | null;
  onAcknowledgeIncompatible: (ack: IncompatibleAck) => Promise<void>;
  onClose: () => void;
}

/** Footer of a tagging dialog: Save & Tag, or the way out of an unresolved earlier request. */
export function tagModalFooter({ pendingOp, running, onAcknowledge, onCheckStatus, incompatibleAck, onAcknowledgeIncompatible,
  onClose }: PendingTagProps, save: () => void) {
  return [
    <Button key="cancel" onClick={onClose}>{pendingOp ? "Close" : "Cancel"}</Button>,
    // Read-only recovery for an unresolved or unreadable request that has a usable key.
    ...(pendingOp && !pendingOp.conflict && pendingOp.key && !(incompatibleAck && pendingOp.incompatible)
      ? [<Button key="status" loading={running} onClick={() => onCheckStatus(pendingOp)}>Check status</Button>]
      : []),
    pendingOp?.incompatible
      ? (incompatibleAck
        ? <Button key="ack-incompatible" type="primary" loading={running} onClick={() => onAcknowledgeIncompatible(incompatibleAck)}>I have checked the counts — clear it</Button>
        : null)
      : pendingOp?.conflict
        ? <Button key="ack" type="primary" loading={running} onClick={() => onAcknowledge(pendingOp)}>I have checked the counts — start a new tagging</Button>
        : pendingOp
          ? <Button key="retry" type="primary" danger icon={<RedoOutlined />} loading={running} onClick={save}>Retry the same tagging</Button>
          : <Button key="save" type="primary" icon={<SaveOutlined />} loading={running} onClick={save}>Save & Tag</Button>,
  ];
}

/** What is known about an unresolved earlier request on this line. */
export function PendingTagAlerts({ pendingOp, incompatibleAck }: Pick<PendingTagProps, "pendingOp" | "incompatibleAck">) {
  return (
    <>
      {pendingOp?.incompatible && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
          message="A saved tagging request for this line cannot be used"
          description={`This browser tab holds an unresolved tagging request for this line, but ${INCOMPATIBLE_TEXT[pendingOp.incompatible.reason] ?? "it cannot be read"}. It is kept unchanged and is never sent again, and this line stays blocked until it is resolved. ${pendingOp.key
            ? (incompatibleAck
              ? "The server confirms nothing is recorded for you under its request key on this line. Check the counts below, then clear it."
              : "Use Check status: if it was saved, its result is shown and it is cleared; if not, you can clear it after checking the counts.")
            : "It contains no usable request key, so its outcome cannot be checked here. The counts below come from the server; ask an administrator to confirm them before tagging this line in a new tab."}`} />
      )}
      {pendingOp?.conflict && (
        <Alert type="error" showIcon style={{ marginBottom: 12 }}
          message={`${pendingOp.conflict.source === "status_check" ? "Not saved" : "Request rejected"}: ${describeOp(pendingOp)} (sent ${dayjs(pendingOp.createdAt).format("DD-MM-YYYY HH:mm")})`}
          description={pendingOp.conflict.source === "status_check"
            ? "The server confirms that no tagging is recorded for you under this request's key on this line, so it was never saved. The Tagged and Pending counts below come from the server. Check them; if pieces still need tagging, start a new tagging (it gets a new request key)."
            : "The server rejected this request because its request key belongs to a different tagging operation. The server confirms this request tagged nothing and that no tagging was ever recorded under its key for this line. The Tagged and Pending counts below come from the server. Check them; if pieces still need tagging, start a new tagging (it gets a new request key)."} />
      )}
      {pendingOp && !pendingOp.conflict && !pendingOp.incompatible && (
        <Alert type="warning" showIcon style={{ marginBottom: 12 }}
          message={`Unconfirmed tagging: ${describeOp(pendingOp)} (sent ${dayjs(pendingOp.createdAt).format("DD-MM-YYYY HH:mm")})`}
          description="The server's answer to this request was not received, so it may or may not have been saved. Retry it unchanged: if it was saved you get its original tags and nothing is tagged twice; if not, it is tagged now. A different quantity or new pieces can be entered once it is resolved." />
      )}
    </>
  );
}
