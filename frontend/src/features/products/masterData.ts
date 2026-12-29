/** A new ERP starts without product master data (owner 2026-12-29): an empty list says where its first entry is made. */
export const firstEntry = (list: unknown[] | undefined, screen: string): string | undefined =>
  list && !list.length ? `None yet. Add the first one under Products > Master Data > ${screen}.` : undefined;

/** The product types a purity can belong to: every active purity gets a rate from the silver rate of the day, so only the
 *  silver ones, by their name. While no type is named silver, all are offered. */
export function silverTypes<T extends { label: string }>(types: T[]): T[] {
  const silver = types.filter((t) => t.label.toLowerCase().includes("silver"));
  return silver.length ? silver : types;
}
