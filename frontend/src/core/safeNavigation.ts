/**
 * Internal navigation destinations (ERP-DEV-016; react-router advisory GHSA-wrjc-x8rr-h8h6 / CVE-2026-53669,
 * which has no fix in react-router 6).
 *
 * react-router 6 treats a path such as "/\evil.com" as a path inside the app, but browsers read the
 * backslash as "/", which makes it the protocol-relative URL "//evil.com" on another host (tab and newline
 * characters are dropped the same way). A destination that comes from the address bar or from navigation
 * state (the page to return to after sign-in) therefore goes through safeInternalPath: it is returned only
 * when it is an absolute path of this app; anything else gives the fallback.
 */
const BASE = "http://silvix.invalid";

export function safeInternalPath(value: unknown, fallback = "/"): string {
  if (typeof value !== "string" || value.length > 2048) return fallback;
  if (!value.startsWith("/") || value.startsWith("//")) return fallback; // relative, scheme, protocol-relative
  if (/[\\\u0000-\u001f\u007f]/.test(value)) return fallback;           // backslash, tab / CR / LF, controls
  try {
    if (new URL(value, BASE).origin !== BASE) return fallback;          // anything resolving to another host
  } catch {
    return fallback;
  }
  return value;
}

/**
 * The address-bar path the router may match (react-router advisory GHSA-x8j4-g9rr-8j87 / CVE-2026-139998,
 * no fix in react-router 6): route matching takes polynomial time on long runs of slashes, so a crafted
 * link could freeze the tab that opens it. No page of the app has "//" or a path anywhere near 2,048
 * characters. Returns the path to use instead, or null when the path is fine as it is.
 */
export const MAX_PATH_LENGTH = 2048;

export function routablePath(pathname: string): string | null {
  if (pathname.length > MAX_PATH_LENGTH) return "/";
  const collapsed = pathname.replace(/\/{2,}/g, "/");
  return collapsed === pathname ? null : collapsed;
}
