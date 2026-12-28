/** The branch this browser tab works in. The server checks it at every request; with one branch nothing is sent or asked.
 *  Each tab keeps its own, so a bill open in one tab never moves to the branch chosen in another. */
export interface Branch {
  id: number;
  code: string;
  name: string;
  is_active: boolean;
  status: "prepared" | "open" | "paused" | "closed";
  is_default: boolean;
  /** The shop has more than one branch, also when this person has only this one. */
  several?: boolean;
}

const KEY = "silvix_branch";
const HEADER = "X-Branch";
export const ALL = "all";

type Box = Pick<Storage, "getItem" | "setItem" | "removeItem">;
const boxes = (): Box[] => (typeof window === "undefined" ? [] : [window.sessionStorage, window.localStorage]);

let chosen: string | null = boxes().map((b) => b.getItem(KEY)).find(Boolean) ?? null;
let together = false;

/** Keeps the choice for this tab, and as the start of the next new tab. */
export function chooseBranch(id: number) {
  chosen = String(id);
  boxes().forEach((b) => b.setItem(KEY, String(id)));
}

export function forgetBranch() {
  chosen = null;
  together = false;
  boxes().forEach((b) => b.removeItem(KEY));
}

export function chosenBranch(): number | null {
  return chosen === null ? null : Number(chosen);
}

/** All branches together: only the dashboard and the reports ask for it. */
export function showTogether(on: boolean) {
  together = on;
}

/** What goes to the server, and what keeps the figures of two branches apart in the page's memory. */
export function requestBranch(): string {
  return together ? ALL : (chosen ?? "");
}

export function branchHeaders(): Record<string, string> {
  const b = requestBranch();
  return b ? { [HEADER]: b } : {};
}

/** The server no longer accepts the branch of this tab (taken away, or another login on this computer). */
export function branchRefused(status: number | undefined, details: unknown): boolean {
  return status === 403 && (details as { branch?: string } | undefined)?.branch === "not_allowed" && requestBranch() !== "";
}

/** The branch to work in: the chosen one while it is still there, else the person's own. */
export function startBranch(branches: Branch[], wanted: number | null): Branch | undefined {
  return branches.find((b) => b.id === wanted) ?? branches.find((b) => b.is_default) ?? branches[0];
}

/** Pages whose figures can be of all branches together. */
export function canShowTogether(path: string): boolean {
  return path === "/" || path.startsWith("/reports/");
}

/** Where to be after a change of branch: a page about one record goes back to its list; every other page stays. */
export function pageAfterChange(path: string, list: string | undefined): string {
  return /\/\d+(\/|$)/.test(path) ? (list ?? "/") : path;
}

/** Pages where something is typed that a change of branch would lose. */
export function isEntryPage(path: string): boolean {
  return /\/(new|add|edit)$/.test(path);
}
