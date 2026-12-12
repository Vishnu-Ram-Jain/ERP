/**
 * Money convention (same as the backend's app/common/money.py): two decimal places,
 * nearest paisa, ROUND_HALF_UP (halves away from zero). Pure; unit-tested.
 *
 * JavaScript numbers are binary, so 0.045 is really 0.04499999…; rounding works on
 * the decimal text (first normalised to 10 decimals) to round exact half-paisa
 * values the way the server does.
 */
export function roundMoney(value: number): number {
  if (!Number.isFinite(value)) return value;
  const sign = value < 0 ? -1 : 1;
  const [int, frac = ""] = Math.abs(value).toFixed(10).split(".");
  const paise = Number(int) * 100 + Number(frac.slice(0, 2)) + (Number(frac[2] ?? "0") >= 5 ? 1 : 0);
  const rounded = (sign * paise) / 100;
  return rounded === 0 ? 0 : rounded; // no "-0"
}

/** A number treated as an entered money amount: empty / invalid -> 0, else rounded. */
export const moneyInput = (v: unknown): number => roundMoney(Number(v ?? 0) || 0);
