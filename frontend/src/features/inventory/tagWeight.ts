/**
 * GM-012 pre-check for the gm tagging dialog (pure; unit-tested).
 *
 * Owner-confirmed rule: the tagged gross weight of a line may equal but never exceed its
 * purchased Gross Wt — zero tolerance. The server enforces it under the purchase lock and
 * is authoritative; this check only avoids sending a request that is certain to be
 * refused. It mirrors the server exactly: each piece is rounded to 3 decimals the way it
 * is stored (half to even), the pieces are summed in whole milligrams, and the total is
 * compared with the line's Pending G.Wt as returned by the server.
 */

export type WeightCheck =
  | { ok: true; attemptedMg: number }
  | { ok: false; attempted: string; available: string; message: string };

/** Whole milligrams of a gram value, rounded half-to-even at the 3rd decimal (as stored).
 *  null when the value is not a finite number. */
export function toMilligrams(value: unknown): number | null {
  // A number is read from the same text the request sends (String(value)), so the
  // client rounds exactly the digits the server rounds; exponent forms are expanded.
  const s = typeof value === "number"
    ? (!Number.isFinite(value) ? "" : /e/i.test(String(value)) ? value.toFixed(20).replace(/0+$/, "") : String(value))
    : typeof value === "string" ? value.trim() : "";
  const m = /^(-?)(\d*)(?:\.(\d*))?$/.exec(s);
  if (!m || (!m[2] && !m[3])) return null;
  const sign = m[1] === "-" ? -1 : 1;
  const frac = (m[3] ?? "").padEnd(4, "0");
  let mg = Number(m[2] || "0") * 1000 + Number(frac.slice(0, 3));
  const rest = frac.slice(3);
  const firstDropped = Number(rest[0]);
  const exactlyHalf = firstDropped === 5 && /^0*$/.test(rest.slice(1));
  if (firstDropped > 5 || (firstDropped === 5 && !exactlyHalf) || (exactlyHalf && mg % 2 === 1)) mg += 1;
  return sign * mg;
}

/** "4.500" for 4500 mg. */
export function formatGrams(mg: number): string {
  const sign = mg < 0 ? "-" : "";
  const abs = Math.abs(mg);
  return `${sign}${Math.floor(abs / 1000)}.${String(abs % 1000).padStart(3, "0")}`;
}

export function weightRefusalMessage(attempted: string, available: string): string {
  return `Cannot tag ${attempted} g. Only ${available} g is available for tagging against this purchase.`;
}

/** Checks the pieces entered in the dialog against the line's Pending G.Wt. */
export function checkTagWeight(pieceGrams: readonly unknown[], pendingG: unknown): WeightCheck {
  const pieces = pieceGrams.map(toMilligrams);
  const attemptedMg = pieces.reduce<number>((s, mg) => s + (mg ?? 0), 0);
  const availableMg = Math.max(toMilligrams(pendingG) ?? 0, 0);
  if (attemptedMg <= availableMg) return { ok: true, attemptedMg };
  const attempted = formatGrams(attemptedMg);
  const available = formatGrams(availableMg);
  return { ok: false, attempted, available, message: weightRefusalMessage(attempted, available) };
}
