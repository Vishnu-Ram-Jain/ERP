/** The State of an address is chosen from the GST list while the country is India; for another country it is typed
 *  (owner 2026-12-29). A customer's *Home Country* starts as "LOCAL". */
export const isIndia = (country: string | null | undefined) => ["", "india", "local"].includes((country ?? "").trim().toLowerCase());

/** The code of a State chosen by name, or undefined: an old spelling is never guessed here (the server knows a few). */
export function codeOfState(states: Record<string, string>, name: string | null | undefined): string | undefined {
  return Object.keys(states).find((code) => states[code] === name);
}
