/**
 * The receipt of money collected on a customer bill (owner 2026-12-22): it refers to the tax invoice it pays and is
 * never a tax invoice. Its money figures are the ones recorded with the collection (balance before, received, balance
 * after, the modes), so a reprint after later payments, an edit or a cancellation prints the same figures; what has
 * happened to the bill since is stated, not recalculated. Pure (unit-tested); drawn by PaymentReceiptPage.
 */

// The fields of a saved bill (SaleDetail in ./api) this module reads; structural, so it needs no API client.
interface ReceiptSale {
  bill_no: string; bill_date: string; status: string; bill_total: string; net_payable: string;
  items: { product_id: number; is_active: boolean; tag_number: string; item_name: string; category_name: string; purity: string | null; net_wt: string }[];
  payments: { event_no: number; event_kind: string; date: string; kind: string; mode: string; amount: string; reference: string }[];
  events: { event_no: number; kind: string; date: string; details: Record<string, unknown> | null }[];
}

export interface CollectionReceipt {
  receiptNo: string;
  date: string;                        // ISO date of the collection
  billNo: string;
  billDate: string;
  payments: { mode: string; amount: string; reference: string }[];
  received: string;
  dueBefore: string;
  dueAfter: string;
  deliveredNow: string[];              // tags delivered with this payment
  /** Said on the receipt, never applied to its figures. */
  laterChanges: string[];
  cancelled: boolean;
  /** The invoice as it stood when the payment was taken (see invoiceAtPayment). */
  atPayment: InvoiceAtPayment;
}

export interface InvoiceAtPayment {
  revisedAfter: string | null;         // date of the first revision after the payment; null: unchanged since
  billTotal: string | null;           // null: not recorded by the revision (then nothing of the old invoice is shown)
  netPayable: string | null;
  /** The pieces on the invoice then; null when the revision history cannot rebuild them reliably. */
  items: { tag: string; item: string; purity: string | null; netWt: string }[] | null;
}

const money = (v: unknown) => (Math.round(Number(v ?? 0) * 100) / 100).toFixed(2);
const dmy = (iso: string) => iso.slice(0, 10).split("-").reverse().join("-");

/** The collection entries of a bill, newest first: [event no, date, total]. */
/** A gift is an "edit" event in the history that does not change the invoice (backend sales.models.is_revision). */
const isRevision = (e: ReceiptSale["events"][number]) => e.kind === "edit" && !e.details?.gift;

export function collections(s: Pick<ReceiptSale, "payments">): { eventNo: number; date: string; total: number }[] {
  const by = new Map<number, { eventNo: number; date: string; total: number }>();
  for (const p of s.payments) {
    if (p.event_kind !== "collection" || p.kind !== "payment") continue;
    const e = by.get(p.event_no) ?? { eventNo: p.event_no, date: p.date, total: 0 };
    e.total = Math.round((e.total + Number(p.amount)) * 100) / 100;
    by.set(p.event_no, e);
  }
  return [...by.values()].sort((a, b) => b.eventNo - a.eventNo);
}

export function collectionReceipt(s: ReceiptSale, eventNo: number): CollectionReceipt {
  const ev = s.events.find((e) => e.event_no === eventNo && e.kind === "collection");
  const mine = s.payments.filter((p) => p.event_no === eventNo && p.event_kind === "collection" && p.kind === "payment");
  if (!ev || !mine.length) throw new Error("No payment was collected with that entry.");
  const d = ev.details ?? {};
  const prev = (d.previous ?? {}) as Record<string, unknown>;
  const recorded = Array.isArray(d.payments) ? (d.payments as { mode: string; amount: string; reference?: string }[]) : null;
  const payments = (recorded ?? mine).map((p) => ({ mode: p.mode, amount: money(p.amount), reference: p.reference ?? "" }));
  const received = d.collected !== undefined ? money(d.collected) : money(payments.reduce((t, p) => t + Number(p.amount), 0));
  const dueAfter = money(d.amount_due);
  const dueBefore = prev.amount_due !== undefined ? money(prev.amount_due) : money(Number(dueAfter) + Number(received));
  const later = s.events.filter((e) => e.event_no > eventNo);
  const laterChanges = [
    ...later.filter((e) => e.kind === "collection").map((e) => `Further payment received on ${dmy(e.date)}.`),
    ...later.filter(isRevision).map((e) => `The invoice was revised on ${dmy(e.date)}.`),
    ...later.filter((e) => e.kind === "cancel").map((e) => `The invoice was CANCELLED on ${dmy(e.date)}; money received was refunded or kept as credit at the cancellation.`),
  ];
  return {
    atPayment: invoiceAtPayment(s, eventNo),
    receiptNo: `${s.bill_no}/R${eventNo}`, date: mine[0].date, billNo: s.bill_no, billDate: s.bill_date,
    payments, received, dueBefore, dueAfter,
    deliveredNow: Array.isArray(d.delivered) ? (d.delivered as { tag?: string }[]).map((x) => x.tag ?? "").filter(Boolean) : [],
    laterChanges, cancelled: s.status === "cancelled",
  };
}

/**
 * The invoice as it stood at a payment, rebuilt from the revision history: each later edit records the bill's figures
 * before it ("previous") and the pieces it removed and added, and removed pieces stay on the bill as inactive lines.
 * Pieces and totals are rebuilt; per-line amounts are not, because a revision can re-spread the bill discount over the
 * pieces it kept. Nothing is stored or recalculated.
 */
export function invoiceAtPayment(s: ReceiptSale, eventNo: number): InvoiceAtPayment {
  const edits = s.events.filter((e) => isRevision(e) && e.event_no > eventNo).sort((a, b) => a.event_no - b.event_no);
  const piece = (i: ReceiptSale["items"][number]) => ({ tag: i.tag_number, item: i.item_name || i.category_name, purity: i.purity, netWt: i.net_wt });
  if (!edits.length) {
    return { revisedAfter: null, billTotal: money(s.bill_total), netPayable: money(s.net_payable), items: s.items.filter((i) => i.is_active).map(piece) };
  }
  const prev = (edits[0].details?.previous ?? {}) as Record<string, unknown>;
  const ids = (e: (typeof edits)[number], key: string) =>
    Array.isArray(e.details?.[key]) ? (e.details![key] as { product_id?: number }[]).map((x) => Number(x.product_id)) : null;
  const held = new Set(s.items.filter((i) => i.is_active).map((i) => i.product_id));
  const removedLater = new Set<number>();
  let items: InvoiceAtPayment["items"] = [];
  for (const e of [...edits].reverse()) {
    const added = ids(e, "added"), removed = ids(e, "removed");
    if (!added || !removed) { items = null; break; }
    added.forEach((p) => held.delete(p));
    removed.forEach((p) => { held.add(p); removedLater.add(p); });
  }
  if (items) {
    for (const p of held) {
      const lines = s.items.filter((i) => i.product_id === p && (removedLater.has(p) ? !i.is_active : i.is_active));
      const line = lines[lines.length - 1];
      if (!line) { items = null; break; }
      items.push(piece(line));
    }
  }
  return {
    revisedAfter: edits[0].date,
    billTotal: prev.bill_total !== undefined ? money(prev.bill_total) : null,
    netPayable: prev.net_payable !== undefined ? money(prev.net_payable) : null,
    items: prev.bill_total !== undefined ? items : null,
  };
}
