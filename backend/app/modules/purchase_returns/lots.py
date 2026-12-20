"""What can be returned from a purchase line, and the figures of each returned item.

Every purchased unit of a line is counted exactly once:

    Purchased = live tagged pieces (in stock, sold, returned, ...) + active untagged returns + pending

A TAGGED item is one inventory piece in stock: its CURRENT Gross / Net / Pure Wt, its Purchase
MC (``net_mc``) and its stored Purchase Value are used (D1); nothing on the piece changes except
its status.

An UNTAGGED item is a quantity (and, on a weight line, a gross weight) of the line that was never
tagged. No asset and no Tag Number are created. Its figures are the line's, in proportion:
Net / Pure = round3(line x g / L), MC = round2(line MC x g / L) (weight lines; a Piece line has
no weight and no MC). Its cost follows the inventory costing sequence (``inventory.costing``):
it is placed after the pieces that exist when it is saved, so its value is
round2(S x (B + g) / L) - round2(S x B / L), B = what the pieces and earlier untagged returns
already took (D5). When it uses up the line completely (no piece and no weight left), it takes
the EXACT remainder S - (Purchase Values of the live pieces) - (earlier untagged returns), so the
line reconciles to the paisa; if that remainder is far from the proportional value (historical
data, a value that cannot be known), the proportional value is used and the difference is
recorded in ``cost_discrepancy`` and reported, never hidden and never pushed onto other records.

D7: a return may not leave a weight line with pieces but no weight, or weight but no pieces.
"""
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.inventory import costing
from app.modules.inventory.models import Product
from app.modules.inventory.tagging import tagged_totals
from app.modules.purchase_returns import queries
from app.modules.purchase_returns.settlement import w3
from app.modules.purchases.models import Purchase, PurchaseItem
from app.modules.purchases.pricing import PIECE

_ZERO = Decimal("0")
_PAISA = Decimal("0.01")


def is_weight_line(line: PurchaseItem) -> bool:
    return line.transaction_type != PIECE


@dataclass
class LineUse:
    pcs: int
    gross: Decimal
    tagged_qty: int
    tagged_g: Decimal
    returned_qty: int
    returned_g: Decimal

    @property
    def pending_qty(self) -> int:
        return self.pcs - self.tagged_qty - self.returned_qty

    @property
    def pending_g(self) -> Decimal:
        return w3(self.gross - self.tagged_g - self.returned_g)


async def line_use(session: AsyncSession, lines: list[PurchaseItem], *,
                   exclude_return_id: int | None = None) -> dict[int, LineUse]:
    ids = [ln.id for ln in lines]
    tagged = await tagged_totals(session, ids)
    returned = await queries.returned_untagged(session, ids, exclude_return_id=exclude_return_id)
    out = {}
    for ln in lines:
        t_qty, t_g = tagged.get(ln.id, (0, _ZERO))
        r_qty, r_g = returned.get(ln.id, (0, _ZERO))
        out[ln.id] = LineUse(int(ln.pcs or 0), w3(ln.gross_wt) if is_weight_line(ln) else _ZERO,
                             t_qty, w3(t_g) if is_weight_line(ln) else _ZERO, r_qty, w3(r_g))
    return out


def untagged_problem(line: PurchaseItem, use: LineUse, qty: int, gross: Decimal) -> str | None:
    """Why ``qty`` / ``gross`` cannot be returned untagged from ``line``, or None."""
    if qty < 1:
        return "Enter how many untagged pieces are returned (at least 1)."
    if qty > use.pending_qty:
        return (f"Line {line.line_no}: only {max(use.pending_qty, 0)} untagged piece(s) are left to return; "
                f"{qty} entered.")
    if not is_weight_line(line):
        if gross:
            return f"Line {line.line_no} is priced per piece and has no weight: enter only the quantity."
        return None
    if gross <= 0:
        return f"Line {line.line_no}: enter the gross weight of the untagged pieces returned."
    if gross > use.pending_g:
        return (f"Line {line.line_no}: only {max(use.pending_g, _ZERO):.3f} g of untagged weight is left to "
                f"return; {gross:.3f} g entered.")
    left_qty, left_g = use.pending_qty - qty, w3(use.pending_g - gross)
    if left_qty == 0 and left_g > 0:
        return (f"Line {line.line_no}: returning all {qty} untagged piece(s) would leave {left_g:.3f} g with no "
                f"piece. Return the remaining {use.pending_g:.3f} g with them, or keep at least one piece.")
    if left_qty > 0 and left_g <= 0:
        return (f"Line {line.line_no}: returning {gross:.3f} g would leave {left_qty} untagged piece(s) with no "
                "weight. Return all of them, or less weight.")
    return None


async def _pieces(session: AsyncSession, line_id: int) -> list[Product]:
    return list((await session.execute(
        select(Product).where(Product.purchase_item_id == line_id, Product.is_deleted.is_(False))
        .order_by(Product.id).execution_options(populate_existing=True))).unique().scalars())


async def untagged_cost(session: AsyncSession, line: PurchaseItem, use: LineUse, qty: int, gross: Decimal, *,
                        exclude_return_id: int | None = None,
                        restoring: set[int] = frozenset()) -> tuple[Decimal | None, Decimal | None, int]:
    """(Purchase Value, cost discrepancy, seq_after_product_id) of a NEW untagged return.

    ``restoring``: pieces an edit puts back in stock. They are re-sequenced after the save
    (``costing.recalc_line``), so the closing remainder counts them at that value, not at the
    value they kept while returned."""
    pieces = await _pieces(session, line.id)
    others = await queries.untagged_consumers(session, line.id, exclude_return_id=exclude_return_id)
    seq_after = (await session.execute(
        select(func.coalesce(func.max(Product.id), 0)).where(Product.purchase_item_id == line.id))).scalar_one()
    basis = w3(gross) if is_weight_line(line) else Decimal(qty)
    before = sum((costing.weight_of(p) for p in pieces), _ZERO) + sum((b for _, _, b, _ in others), _ZERO)
    proportional = costing.allocate(line.sub_total, costing.basis_of(line), [basis], before=before)[0]
    closing = use.pending_qty - qty == 0 and (not is_weight_line(line) or w3(use.pending_g - gross) == 0)
    if not closing or proportional is None:
        return proportional, None, int(seq_after)
    stored = [p.purchase_value for p in pieces]
    if restoring.intersection(p.id for p in pieces):
        seq = costing.piece_values(line, pieces, [*others, (int(seq_after), 1 << 62, basis, None)])
        stored = [seq[i] if p.id in restoring else v for i, (p, v) in enumerate(zip(pieces, stored))]
    known = stored + [pv for *_, pv in others]
    if any(v is None for v in known):
        return proportional, None, int(seq_after)
    remainder = money(Decimal(line.sub_total) - sum((money(v) for v in known), _ZERO))
    tolerance = _PAISA * (len(known) + 1)
    if remainder >= 0 and abs(remainder - proportional) <= tolerance:
        return remainder, None, int(seq_after)
    return proportional, money(remainder - proportional), int(seq_after)


def untagged_weights(line: PurchaseItem, gross: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """(net, pure, MC) of ``gross`` grams of a weight line, in proportion."""
    lg = Decimal(line.gross_wt or 0)
    if not is_weight_line(line) or lg <= 0:
        return _ZERO, _ZERO, money(0)
    return (w3(Decimal(line.net_wt or 0) * gross / lg), w3(Decimal(line.pure_wt or 0) * gross / lg),
            money(Decimal(line.mc_amt or 0) * gross / lg))


def _name(obj) -> str:
    return obj.name if obj is not None else ""


def line_snapshot(purchase: Purchase, line: PurchaseItem) -> dict:
    """The purchase-line details a return note keeps (frozen when saved)."""
    return {
        "receipt_no": purchase.receipt_no or "", "invoice_no": purchase.invoice_no or "",
        "purchase_date": purchase.transaction_date.isoformat() if purchase.transaction_date else None,
        "txn_adjust_type": purchase.txn_adjust_type or "", "business_model": purchase.business_model or "",
        "line_no": line.line_no, "transaction_type": line.transaction_type or "",
        "category_id": line.category_id, "category": _name(line.category),
        "subcategory_id": line.subcategory_id, "subcategory": _name(line.subcategory),
        "purity": str(line.purity) if line.purity is not None else None,
        "rate_per_gram": str(money(line.rate_per_gram)), "piece_rate": str(money(line.piece_rate)),
        "wastage": str(Decimal(line.wastage or 0)), "wst_type": line.wst_type or "",
        "mc_value": str(money(line.mc_value)), "mc_units": line.mc_units or "",
        "line_pcs": int(line.pcs or 0), "line_gross_wt": str(w3(line.gross_wt)),
        "line_pure_wt": str(w3(line.pure_wt)), "line_sub_total": str(money(line.sub_total)),
    }


def piece_snapshot(purchase: Purchase, line: PurchaseItem, p: Product) -> dict:
    """Line details plus the piece as it is now (it may have been edited since tagging)."""
    out = line_snapshot(purchase, line)
    out.update({
        "tag_number": p.tag_number, "category_id": p.category_id, "category": _name(p.category),
        "subcategory_id": p.subcategory_id, "subcategory": _name(p.subcategory),
        "purity": str(p.purity.value) if p.purity is not None else out["purity"],
        "purchase_rate": str(money(p.purchase_rate)), "piece_rate": str(money(p.pcs_rate)),
        "wastage": str(Decimal(p.wastage or 0)), "wst_type": p.wastage_type or "",
        "mc": str(money(p.mc)), "mc_type": p.mc_type or "", "inward_date": p.inward_date.isoformat()
        if p.inward_date else None,
    })
    return out
