/**
 * The owner-approved "Failed" dialog (PUR-029, GM-012): pure logic, unit-tested.
 *
 * Refusals that must be acknowledged in the dialog — not a passing toast — carry these
 * application error codes. Their server message is shown exactly as sent, because it
 * already names the invoice number or the attempted / available weights.
 *
 * Any page can open the dialog with ``showFailed(message)``; the single
 * ``FailedDialogHost`` (mounted in the app layout) registers itself as the listener.
 */

export const FAILED_DIALOG_CODES: ReadonlySet<string> = new Set(["duplicate_invoice", "tag_weight_exceeded"]);

/** The message to show in the Failed dialog for this API error, or null when the error
 *  is not one of the refusals the dialog is for. */
export function failedDialogMessage(error: unknown): string | null {
  const data = (error as { response?: { data?: unknown } } | null)?.response?.data;
  if (!data || typeof data !== "object") return null;
  const { code, message } = data as { code?: unknown; message?: unknown };
  return typeof code === "string" && FAILED_DIALOG_CODES.has(code) && typeof message === "string" && message
    ? message
    : null;
}

type Listener = (message: string) => void;
let listener: Listener | null = null;

/** Registers the dialog host; returns the function that unregisters it. */
export function setFailedListener(fn: Listener): () => void {
  listener = fn;
  return () => {
    if (listener === fn) listener = null;
  };
}

/** Opens the Failed dialog. False when no host is mounted (the caller falls back). */
export function showFailed(message: string): boolean {
  if (!listener) return false;
  listener(message);
  return true;
}
