/**
 * Validation of the "Pieces to tag" quantity of a Piece line (pure; unit-tested with
 * Node's test runner). The employee's entry is never changed: an invalid quantity is
 * reported and nothing is sent (no request, no stored tagging operation).
 */

export type QuantityCheck = { ok: true; quantity: number } | { ok: false; message: string };

/** ``entered``: what the input holds (null/undefined when empty or not a number). */
export function checkTagQuantity(entered: number | null | undefined, pending: number): QuantityCheck {
  if (!(pending > 0)) return { ok: false, message: "No pieces are pending on this line." };
  const range = `Enter a whole number from 1 to ${pending}.`;
  if (entered === null || entered === undefined || typeof entered !== "number" || !Number.isFinite(entered)) {
    return { ok: false, message: `Enter how many pieces to tag. ${range}` };
  }
  if (!Number.isInteger(entered)) return { ok: false, message: `Pieces to tag must be a whole number. ${range}` };
  if (entered < 1) return { ok: false, message: `Pieces to tag must be at least 1. ${range}` };
  if (entered > pending) {
    return { ok: false, message: `Only ${pending} piece(s) are pending on this line. ${range}` };
  }
  return { ok: true, quantity: entered };
}
