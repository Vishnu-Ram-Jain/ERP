/**
 * In-app navigation history for the shared Back button (owner 2026-12-22, item 2).
 *
 * Back returns to the ERP screen the user came from, skipping the edit / new / print
 * screens of the flow just finished, and never leaves the ERP: when the screen was opened
 * from a direct URL (no earlier ERP screen in this tab), Back goes to the module's list.
 * Pure: the router hook in AppLayout feeds it every location change.
 */
export interface NavEntry {
  key: string;
  path: string; // pathname + search
}

export type NavAction = "PUSH" | "REPLACE" | "POP";

const MAX = 50;

/** The history after a location change. A POP to a known key moves back (or forward) to it. */
export function recordNav(stack: NavEntry[], entry: NavEntry, action: NavAction): NavEntry[] {
  const at = stack.findIndex((e) => e.key === entry.key);
  if (at >= 0) return stack.slice(0, at + 1);
  if (action === "REPLACE" && stack.length) return [...stack.slice(0, -1), entry];
  return [...stack, entry].slice(-MAX);
}

/** A screen Back should not land on: a form or a print page. */
export function isTransient(path: string): boolean {
  const p = path.split("?")[0].replace(/\/+$/, "");
  return /\/(edit|new|print|receipt(\/[^/]+)?)$/.test(p) || /\/(create|add)$/.test(p);
}

/**
 * How many steps back the Back button should go (a negative number for navigate()), or null
 * when no earlier ERP screen qualifies (then the module's list is used).
 */
export function backSteps(stack: NavEntry[]): number | null {
  if (stack.length < 2) return null;
  const current = stack[stack.length - 1].path.split("?")[0];
  for (let i = stack.length - 2; i >= 0; i--) {
    const p = stack[i].path;
    if (p.split("?")[0] === current || isTransient(p)) continue;
    return i - (stack.length - 1);
  }
  return null;
}

let history: NavEntry[] = [];
export const navHistory = {
  record(entry: NavEntry, action: NavAction) { history = recordNav(history, entry, action); },
  steps(): number | null { return backSteps(history); },
};
