/** Small rules of the login (docs/LOGIN_SAFETY.md). The server decides; these only keep the screens honest. */
export const IDLE_MS = 12 * 60 * 60 * 1000;

/** Nobody touched this page for 12 hours: its background requests must not keep the login alive. */
export function unattended(lastTouch: number, now: number): boolean {
  return now - lastTouch >= IDLE_MS;
}

/** What to do when the short token could not be renewed: only a refusal ends the login, a broken connection does not. */
export function loginOver(status: number | undefined): boolean {
  return status === 401 || status === 403;
}

/** The digits of a code, however they were typed or pasted ("123 456"). */
export const digits = (text: string) => text.replace(/\D/g, "").slice(0, 6);

/** Groups of four, easier to type into the phone. */
export const inFours = (secret: string) => secret.match(/.{1,4}/g)?.join(" ") ?? "";

/** "1:05" for the wait that is left. */
export function clock(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

const escaped = (text: string) => text.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

/** The A4 page with the ten recovery codes. */
export function codesHtml(app: string, username: string, codes: string[], made: string): string {
  return `<!doctype html><html><head><meta charset="utf-8"><title>Recovery codes</title><style>@page{size:A4;margin:20mm}
body{font-family:Arial,sans-serif;color:#111}li{font:18px/2 Menlo,Consolas,monospace}p{font-size:14px;line-height:1.5}</style></head><body>
<h2>${escaped(app)}: recovery codes of ${escaped(username)}</h2>
<p>Use one of these when the phone is not at hand. Each works once. Keep this page locked away, not with the phone.</p>
<ol>${codes.map((c) => `<li>${escaped(c)}</li>`).join("")}</ol><p>Made on ${escaped(made)}. Codes made earlier no longer work.</p></body></html>`;
}
