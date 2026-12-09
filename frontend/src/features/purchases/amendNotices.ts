/**
 * Notices shown before a purchase amendment is saved (ERP-DEV-033 3d). Pure; unit-tested.
 *
 * Changing the Piece Rate of a Piece line that has tagged pieces carries the new rate to
 * the pieces still in stock that hold the old rate (backend lifecycle._rerate_pieces).
 * A piece whose rate was edited to another value keeps it. Voided and reversed pieces
 * never change.
 */

export interface AmendRow {
  id: number | null;
  transaction_type: string | null;
  tagged_qty: number;
  piece_rate: number;
}

export interface OriginalLine {
  id: number;
  line_no: number;
  piece_rate: string | number;
}

export interface PieceRateNotice {
  lineNo: number;
  tagged: number;
  from: number;
  to: number;
}

const round2 = (v: unknown) => Math.round((Number(v) || 0) * 100) / 100;

/** Piece lines with tagged pieces whose Piece Rate this amendment changes. */
export function pieceRateNotices(rows: AmendRow[], original: OriginalLine[]): PieceRateNotice[] {
  const byId = new Map(original.map((l) => [l.id, l]));
  const out: PieceRateNotice[] = [];
  for (const r of rows) {
    if (r.id === null || r.transaction_type !== "piece" || r.tagged_qty <= 0) continue;
    const line = byId.get(r.id);
    if (!line) continue;
    const from = round2(line.piece_rate);
    const to = round2(r.piece_rate);
    if (from !== to) out.push({ lineNo: line.line_no, tagged: r.tagged_qty, from, to });
  }
  return out;
}

export function pieceRateNoticeText(n: PieceRateNotice): string {
  return `Line ${n.lineNo}: Piece Rate ${n.from.toFixed(2)} → ${n.to.toFixed(2)}. Of its ${n.tagged} tagged piece(s), those in stock that still hold ${n.from.toFixed(2)} take the new rate; a piece whose rate was edited keeps its own rate.`;
}
