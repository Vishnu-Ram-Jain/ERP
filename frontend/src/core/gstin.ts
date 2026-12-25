/** GSTIN rules, the same as backend app/common/gstin.py. The backend is authoritative. */
export const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
export const normaliseGstin = (v: string) => v.replace(/\s+/g, "").toUpperCase();
/** The format only; ``gstinProblem`` also checks the last character. */
export const isValidGstin = (v: string) => GSTIN_RE.test(normaliseGstin(v));

const CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ";

/** The 15th character that belongs to the first 14 (weights 1 and 2 in turn, base 36). */
export function gstinCheckCharacter(first14: string): string {
  let total = 0;
  for (let n = 0; n < first14.length; n += 1) {
    const value = CHARS.indexOf(first14[n]) * (1 + (n % 2));
    total += Math.floor(value / 36) + (value % 36);
  }
  return CHARS[(36 - (total % 36)) % 36];
}

/** Why a GSTIN cannot be saved; null when it is empty, correct, or the value already stored (an old value never
 *  blocks a save). */
export function gstinProblem(value: string | null | undefined, stored = ""): string | null {
  const v = normaliseGstin(value ?? "");
  if (!v || v === normaliseGstin(stored)) return null;
  if (!GSTIN_RE.test(v)) return "Enter the 15-character GSTIN, e.g. 36ABCDE1234F1Z1";
  if (v[14] !== gstinCheckCharacter(v.slice(0, 14))) return "This GSTIN is not correct: its last character does not match the rest";
  return null;
}

/** The State code of a correct GSTIN, else null. */
export const gstinState = (value: string | null | undefined): string | null => {
  const v = normaliseGstin(value ?? "");
  return v && gstinProblem(v) === null ? v.slice(0, 2) : null;
};

export type GstRegType = "unregistered" | "regular" | "composition";
export const REG_TYPE_LABEL: Record<string, string> = { unregistered: "Unregistered", regular: "Regular", composition: "Composition" };
export const REG_TYPE_OPTIONS = Object.entries(REG_TYPE_LABEL).map(([value, label]) => ({ value, label }));
