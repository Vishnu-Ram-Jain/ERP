/** Stock Transfer: what the screens check before the server does (mirror of backend app/modules/transfers). */
export type Kind = "piece" | "untagged" | "metal" | "old_silver" | "repair";
export type TransferStatus = "requested" | "draft" | "in_transit" | "coming_back" | "completed" | "cancelled";
export type Tab = "to_send" | "on_the_way" | "to_receive" | "differences" | "all";

export const TABS: { key: Tab; label: string; tip: string }[] = [
  { key: "to_receive", label: "To receive", tip: "Sent to this branch and not received yet, and what this branch asked for." },
  { key: "to_send", label: "To send", tip: "Drafts of this branch, and goods another branch asked for." },
  { key: "on_the_way", label: "On the way", tip: "Sent from this branch and not received yet." },
  { key: "differences", label: "Differences", tip: "Part of the goods arrived, part is still missing." },
  { key: "all", label: "All", tip: "" },
];
export const STATUS: Record<TransferStatus, { text: string; color: string }> = {
  requested: { text: "Asked for", color: "purple" },
  draft: { text: "Draft", color: "default" },
  in_transit: { text: "On the way", color: "orange" },
  coming_back: { text: "Called back", color: "gold" },
  completed: { text: "Completed", color: "green" },
  cancelled: { text: "Cancelled", color: "red" },
};
/** What the status says in branch ``here``. The goods a branch asked for are being prepared by the other one. */
export function statusOf(t: { status: TransferStatus; to_branch_id: number }, here: number | undefined) {
  return t.status === "draft" && t.to_branch_id === here ? { text: "Being prepared", color: "blue" } : STATUS[t.status];
}
export const KIND: Record<Kind, string> = {
  piece: "Tagged piece", untagged: "Untagged goods", metal: "Pure silver", old_silver: "Old silver", repair: "Customer's repair item",
};
/** The two steps that bring goods or money back, in their order (owner 2026-12-29). */
export const CALL_BACK = "1. Call back", TAKE_BACK = "2. Take back";
export const EVENT: Record<string, string> = {
  requested: "Asked for", sent: "Sent", received: "Received", called_back: "Called back", returned: "Taken back",
  written_off: "Written off as lost", write_off_reversed: "Found again", difference: "Scale difference accepted",
  surplus: "More on the scale (not stock)", settled: "Settled with the customer", reopened: "Settlement taken back", cancelled: "Cancelled",
};

export const g3 = (v: string | number) => Number(v).toFixed(3);
/** Grams as whole milligrams, so that sums and comparisons are exact. */
const mg = (v: string | number | null | undefined) => Math.round(Number(v || 0) * 1000);

// ------------------------------------------------------------------ preparing
export interface DraftLine {
  key: string; kind: Kind; tag_number: string; purchase_item_id: number | null; old_silver_item_id: number | null; order_id: number | null;
  item_name: string; purchase_ref: string; note: string;
  /** What is here. */
  pieces: number; weight: string;
  by_weight: boolean; needs_value: boolean;
  /** What is sent. */
  send_pieces: number | null; send_weight: string; value: string;
}
export interface LineBody {
  kind: Kind; tag_number?: string; purchase_item_id?: number; old_silver_item_id?: number; order_id?: number; pieces?: number;
  weight?: string; value?: string;
}

export const lineKey = (x: Pick<DraftLine, "kind" | "tag_number" | "purchase_item_id" | "old_silver_item_id" | "order_id">) =>
  `${x.kind}:${x.tag_number || x.purchase_item_id || x.old_silver_item_id || x.order_id || ""}`;

/** A new line, sending everything that is here. */
export function lineOf(x: Omit<DraftLine, "key" | "send_pieces" | "send_weight" | "value">): DraftLine {
  return { ...x, key: lineKey(x), send_pieces: x.pieces, send_weight: x.by_weight ? g3(x.weight) : "", value: "" };
}

/** "" when the line can be sent. */
export function lineProblem(x: DraftLine): string {
  const weight = mg(x.send_weight), here = mg(x.weight);
  if (x.kind === "metal") {
    if (weight <= 0) return "Enter the grams of pure silver.";
    return weight > here ? `Only ${g3(x.weight)} g is here.` : "";
  }
  if (x.kind === "untagged") {
    const n = x.send_pieces ?? 0;
    if (!Number.isInteger(n) || n < 1) return "Enter the pieces.";
    if (n > x.pieces) return `Only ${x.pieces} ${x.pieces === 1 ? "piece is" : "pieces are"} here.`;
    if (x.by_weight) {
      if (weight <= 0) return "Enter the gross weight.";
      if (weight > here) return `Only ${g3(x.weight)} g is here.`;
      if (n < x.pieces && weight === here) return `${x.pieces - n} pieces would stay here with no weight.`;
      if (n === x.pieces && weight < here) return `${((here - weight) / 1000).toFixed(3)} g would stay here with no piece.`;
    }
  }
  if (x.needs_value && !(Number(x.value) > 0)) {
    return x.kind === "repair" ? "Enter the value of the item for the challan." : "Enter the value of one piece for the challan.";
  }
  return "";
}

export function lineBody(x: DraftLine): LineBody {
  const value = x.needs_value ? { value: x.value } : {};
  switch (x.kind) {
    case "piece": return { kind: x.kind, tag_number: x.tag_number };
    case "metal": return { kind: x.kind, weight: x.send_weight };
    case "old_silver": return { kind: x.kind, old_silver_item_id: x.old_silver_item_id! };
    case "repair": return { kind: x.kind, order_id: x.order_id!, ...value };
    default: return { kind: x.kind, purchase_item_id: x.purchase_item_id!, pieces: x.send_pieces!, weight: x.by_weight ? x.send_weight : "0", ...value };
  }
}

export function draftTotals(lines: DraftLine[]) {
  const grams = lines.reduce((s, x) => s + mg(x.kind === "untagged" || x.kind === "metal" ? x.send_weight : x.weight), 0);
  return { pieces: lines.reduce((s, x) => s + (x.kind === "metal" ? 0 : x.kind === "untagged" ? x.send_pieces ?? 0 : 1), 0), weight: g3(grams / 1000) };
}

// ------------------------------------------------------------------ receiving
export interface OnTheWay {
  id: number; kind: Kind; tag_number: string; item_name: string; sent_wt: string; left_pcs: number; left_wt: string; difference_allowed: string;
}
export interface Counted { seen: boolean; pieces: number | null; weight: string }
export interface ArrivedBody { line_id: number; pieces: number; weight: string | null }

const COUNTED_BY_SCALE: Kind[] = ["untagged", "metal", "old_silver"];
/** Goods that are weighed on arrival. A tagged piece is scanned; a repair item is only looked at. */
export const isWeighed = (x: OnTheWay) => COUNTED_BY_SCALE.includes(x.kind) && mg(x.sent_wt) > 0;

/** Finds a scanned Tag Number among the pieces on the way: its line, or why not. */
export function scanned(lines: OnTheWay[], counted: Record<number, Counted>, text: string): { id: number } | { error: string } {
  const tag = text.trim().toLowerCase();
  const ln = lines.find((x) => x.kind === "piece" && x.tag_number.toLowerCase() === tag);
  if (!ln) return { error: `${text.trim()} is not on this transfer. Put it aside and tell the other branch.` };
  if (!ln.left_pcs) return { error: `${ln.tag_number} was received already.` };
  if (counted[ln.id]?.seen) return { error: `${ln.tag_number} is scanned already.` };
  return { id: ln.id };
}

/** ``stop``: it cannot be saved like this. ``note``: it can, and this is what happens. */
export function arrival(x: OnTheWay, c: Counted | undefined): { stop?: string; note?: string } {
  if (!c?.seen) return {};
  if (x.kind === "untagged" && x.left_pcs > 0) {
    if (c.pieces === null || !Number.isInteger(c.pieces) || c.pieces < 1) return { stop: "Enter how many pieces were counted." };
    if (c.pieces > x.left_pcs) return { stop: `Only ${x.left_pcs} ${x.left_pcs === 1 ? "piece is" : "pieces are"} on the way. The other branch must call the goods back and send them again.` };
  }
  const rest = x.kind === "untagged" ? x.left_pcs - (c.pieces ?? 0) : 0;
  const restText = rest ? `${rest} ${rest === 1 ? "piece stays" : "pieces stay"} on the way. ` : "";
  if (!isWeighed(x)) return rest ? { note: restText.trim() } : {};
  const w = mg(c.weight), left = mg(x.left_wt), limit = mg(x.difference_allowed);
  if (w <= 0) return { stop: "Enter what the scale shows." };
  if (w - left > limit) return { stop: `More than the ${g3(x.left_wt)} g on the way. The other branch must call the goods back and send them again.` };
  if (rest && w >= left) return { stop: `${rest} pieces would stay on the way without any weight. Weigh again.` };
  if (w > left) return { note: `${((w - left) / 1000).toFixed(3)} g more than sent: it is noted, but does not become stock.` };
  if (w < left) return { note: `${restText}${((left - w) / 1000).toFixed(3)} g stays on the way until it is found or settled.` };
  return rest ? { note: restText.trim() } : {};
}

export function arrivedBody(lines: OnTheWay[], counted: Record<number, Counted>): ArrivedBody[] {
  return lines.filter((x) => counted[x.id]?.seen).map((x) => ({
    line_id: x.id, pieces: x.kind === "untagged" ? counted[x.id].pieces ?? 0 : 0, weight: isWeighed(x) ? counted[x.id].weight : null }));
}

// ------------------------------------------------------------------ what can be done
export interface Actions {
  edit: boolean; send: boolean; cancel: boolean; receive: boolean; call_back: boolean; take_back: boolean; settle: boolean;
}

/** ``here``: the branch the person works in now. Goods move only at the branch where they are. */
export function actionsFor(t: { status: TransferStatus; from_branch_id: number; to_branch_id: number }, here: number | undefined,
  can: (code: string) => boolean): Actions {
  const from = t.from_branch_id === here, to = t.to_branch_id === here;
  const open = t.status === "requested" || t.status === "draft", settle = can("stock_transfer:settle");
  const way = t.status === "in_transit", back = t.status === "coming_back";
  return {
    edit: open && from && can("stock_transfer:dispatch"),
    send: t.status === "draft" && from && can("stock_transfer:dispatch"),
    cancel: (open && from && can("stock_transfer:dispatch")) || (t.status === "requested" && to && can("stock_transfer:request")),
    receive: to && ((way && can("stock_transfer:receive")) || (back && settle)),
    call_back: way && from && can("stock_transfer:call_back"),
    take_back: from && ((back && can("stock_transfer:call_back")) || (way && settle)),
    settle: (way || back) && (from || to) && settle,
  };
}

// ------------------------------------------------------------------ what happened
interface Happened { event_no: number; kind: string; reason: string; pieces: number; weight: string }

/** One save has one entry per line: they are shown together. */
export function steps<E extends Happened>(events: E[]): { first: E; rows: E[]; pieces: number; weight: string }[] {
  const out: { first: E; rows: E[] }[] = [];
  for (const e of events) {
    const last = out[out.length - 1];
    if (last && last.first.event_no === e.event_no && last.first.kind === e.kind && last.first.reason === e.reason) last.rows.push(e);
    else out.push({ first: e, rows: [e] });
  }
  return out.map((s) => ({ ...s, pieces: s.rows.reduce((n, e) => n + e.pieces, 0), weight: g3(s.rows.reduce((n, e) => n + mg(e.weight), 0) / 1000) }));
}

/** "3 pieces, 30.000 g"; what is not there is not said. */
export const goodsText = (pieces: number, weight: string) =>
  [pieces ? `${pieces} ${pieces === 1 ? "piece" : "pieces"}` : "", Number(weight) ? `${g3(weight)} g` : ""].filter(Boolean).join(", ") || "Nothing yet";

/** The comparison of all branches was clean today (kept on this computer): it is not repeated before tomorrow. */
export const checkedToday = (saved: string | null, now = new Date()): boolean => saved === now.toDateString();

/** One line of the Purchase ID list: the ID (and its earlier one), the day and what is still untagged here. */
export function purchaseText(p: { receipt_no: string; original_receipt_no: string | null; transaction_date: string | null; dealer_name: string;
  pieces: number; weight: string }) {
  const id = p.original_receipt_no && p.original_receipt_no !== p.receipt_no ? `${p.receipt_no} (earlier ${p.original_receipt_no})` : p.receipt_no;
  return [id, p.transaction_date?.split("-").reverse().join("-"), p.dealer_name, goodsText(p.pieces, p.weight)].filter(Boolean).join(" · ");
}
