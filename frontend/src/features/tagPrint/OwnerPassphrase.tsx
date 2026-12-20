/**
 * The owner passphrase for one owner decision. Kept in the form's state only, sent in a header, cleared after
 * use. The server decides; this only explains why a decision cannot be recorded here.
 */
import { Alert, Input, Typography } from "antd";
import { connectionIsPrivate, OWNER_PASSPHRASE_MIN } from "./physicalForms.ts";
import type { ReadinessOut } from "./types.ts";

/** Why the signed-in user cannot record owner decisions, or null when only the passphrase is missing. */
export function ownerBlocked(a: ReadinessOut["owner_authority"] | undefined): string | null {
  if (!a) return "The owner's identity could not be checked.";
  if (!a.identity_configured) {
    return "The owner's identity is not set up on the server yet. The owner runs the setup once (see the Tag Printing status document); until then every owner decision is refused.";
  }
  if (!a.unambiguous) return `${a.active_admins} Admin users are active. Owner decisions need exactly one.`;
  if (!a.you_are_owner) return "Only the shop owner can record this. You are signed in as someone else.";
  return connectionIsPrivate() ? null
    : "This page was opened over plain http, so others on the network could read the passphrase. Open the ERP over https, or on the server computer itself (localhost).";
}

export function OwnerPassphrase({ authority, value, onChange, disabled }: {
  authority: ReadinessOut["owner_authority"] | undefined; value: string; onChange: (v: string) => void; disabled?: boolean;
}) {
  const blocked = ownerBlocked(authority);
  if (blocked) return <Alert type="warning" showIcon message="Owner decision not available" description={blocked} />;
  return (
    <div>
      <Typography.Text strong>Owner passphrase</Typography.Text>
      <Input.Password value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} maxLength={128}
        autoComplete="off" aria-label="Owner passphrase" style={{ maxWidth: 360, display: "flex" }} />
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        Not your login password. It is checked for this decision only and is not saved. Wrong entries are recorded.
      </Typography.Text>
    </div>
  );
}

/** Enough to send: allowed here and long enough to be a passphrase. */
export function ownerReady(a: ReadinessOut["owner_authority"] | undefined, passphrase: string): boolean {
  return ownerBlocked(a) === null && passphrase.length >= OWNER_PASSPHRASE_MIN;
}
