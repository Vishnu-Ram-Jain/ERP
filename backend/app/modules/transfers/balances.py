"""How much of a purchase line is still untagged: in the whole instance, and in one branch.

Untagged goods never leave their purchase line. A transfer moves pieces and grams of it to another branch:

    Untagged here = purchased here + arrived here + came back here - sent from here - tagged here - returned from here

"Tagged here" goes by ``products.tagged_branch_id``, so a piece that moves on later does not change it. The balance is read
from the records each time and never stored. The caller of a save holds the purchase's lock.

Only models are imported here (no service), so that tagging, returns, purchases and reports can use it.
"""
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.models import Product
from app.modules.purchase_returns.queries import returned_untagged
from app.modules.purchases.models import Purchase, PurchaseItem
from app.modules.purchases.pricing import PIECE
from app.modules.transfers.models import (
    COMPLETED,
    IN_TRANSIT,
    UNTAGGED,
    StockTransfer,
    StockTransferLine,
)

_ZERO = Decimal("0")
_WT_Q = Decimal("0.001")
T, L = StockTransfer, StockTransferLine
SENT_LINE = L.status.in_((IN_TRANSIT, COMPLETED))


def w3(v) -> Decimal:
    return Decimal(str(v or 0)).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def weighted(line: PurchaseItem) -> bool:
    return line.transaction_type != PIECE


@dataclass
class LineUse:
    """Pieces and grams of a line, and what became of them. ``gone``: lost on the way, or an accepted scale difference."""
    pcs: int
    gross: Decimal
    tagged_qty: int
    tagged_g: Decimal
    returned_qty: int
    returned_g: Decimal
    gone_qty: int = 0
    gone_g: Decimal = _ZERO

    @property
    def pending_qty(self) -> int:
        return self.pcs - self.tagged_qty - self.returned_qty - self.gone_qty

    @property
    def pending_g(self) -> Decimal:
        return w3(self.gross - self.tagged_g - self.returned_g - self.gone_g)


@dataclass
class Moved:
    """What transfers did with the untagged goods of one line."""
    branch: dict[int, tuple[int, Decimal]] = field(default_factory=dict)      # net pieces and grams, + arrived, - sent
    received_at: set[int] = field(default_factory=set)
    way: tuple[int, Decimal] = (0, _ZERO)
    lost: tuple[int, Decimal] = (0, _ZERO)
    difference: Decimal = _ZERO

    def add(self, branch_id: int, qty: int, g: Decimal) -> None:
        q, w = self.branch.get(branch_id, (0, _ZERO))
        self.branch[branch_id] = (q + qty, w + g)


async def tagged_totals(session: AsyncSession, item_ids: Iterable[int], *, branch_id: int | None = None) -> dict[int, tuple[int, Decimal]]:
    """{purchase_item_id: (tagged piece count, tagged gross weight)} for live inventory; ``branch_id``: tagged there."""
    if not (ids := list(item_ids)):
        return {}
    where = [Product.purchase_item_id.in_(ids), Product.is_deleted.is_(False)]
    if branch_id is not None:
        where.append(Product.tagged_branch_id == branch_id)
    rows = (await session.execute(
        select(Product.purchase_item_id, func.count(), func.coalesce(func.sum(Product.gross_wt), 0))
        .where(*where).group_by(Product.purchase_item_id))).all()
    return {r[0]: (int(r[1]), Decimal(str(r[2]))) for r in rows}


async def moved(session: AsyncSession, item_ids: Iterable[int]) -> dict[int, Moved]:
    """Only lines that were sent at least once are in the result."""
    if not (ids := list(item_ids)):
        return {}
    out: dict[int, Moved] = {}
    for ln, frm, to in (await session.execute(
            select(L, T.from_branch_id, T.to_branch_id).join(T, L.transfer_id == T.id)
            .where(L.kind == UNTAGGED, L.purchase_item_id.in_(ids), SENT_LINE).execution_options(populate_existing=True))).all():
        m = out.setdefault(ln.purchase_item_id, Moved())
        m.add(frm, ln.returned_pcs - ln.sent_pcs, w3(ln.returned_wt) - w3(ln.sent_wt))
        m.add(to, ln.received_pcs, w3(ln.received_wt))
        if ln.received_pcs or ln.received_wt:
            m.received_at.add(to)
        m.way = (m.way[0] + ln.left_pcs, m.way[1] + ln.left_wt)
        m.lost = (m.lost[0] + ln.written_off_pcs, m.lost[1] + w3(ln.written_off_wt))
        m.difference += w3(ln.difference_wt)
    return out


async def line_use(session: AsyncSession, lines: list[PurchaseItem], *, branch_id: int | None = None,
                   exclude_return_id: int | None = None) -> dict[int, LineUse]:
    """The whole line, or with ``branch_id`` what that branch bought, received, tagged and returned of it."""
    ids = [ln.id for ln in lines]
    tagged = await tagged_totals(session, ids, branch_id=branch_id)
    returned = await returned_untagged(session, ids, exclude_return_id=exclude_return_id, branch_id=branch_id)
    moves = await moved(session, ids)
    bought_at = {} if branch_id is None else dict((await session.execute(
        select(Purchase.id, Purchase.branch_id).where(Purchase.id.in_({ln.purchase_id for ln in lines})))).all())
    out = {}
    for ln in lines:
        by_weight, m = weighted(ln), moves.get(ln.id, Moved())
        pcs, gross = int(ln.pcs or 0), w3(ln.gross_wt)
        gone_qty, gone_g = m.lost[0], m.lost[1] + m.difference
        if branch_id is not None:
            if bought_at.get(ln.purchase_id) != branch_id:
                pcs, gross = 0, _ZERO
            more = m.branch.get(branch_id, (0, _ZERO))
            pcs, gross, gone_qty, gone_g = pcs + more[0], gross + more[1], 0, _ZERO
        t_qty, t_g = tagged.get(ln.id, (0, _ZERO))
        r_qty, r_g = returned.get(ln.id, (0, _ZERO))
        out[ln.id] = LineUse(pcs, w3(gross) if by_weight else _ZERO, t_qty, w3(t_g) if by_weight else _ZERO, r_qty, w3(r_g),
                             gone_qty, w3(gone_g) if by_weight else _ZERO)
    return out


async def holding(session: AsyncSession, purchase_ids: Iterable[int], branch_ids: Iterable[int]) -> set[int]:
    """Those of the purchases whose untagged goods ever arrived in one of the branches."""
    return set((await session.execute(
        select(PurchaseItem.purchase_id).join(L, L.purchase_item_id == PurchaseItem.id).join(T, L.transfer_id == T.id)
        .where(L.kind == UNTAGGED, SENT_LINE, L.received_pcs > 0, PurchaseItem.purchase_id.in_(list(purchase_ids)),
               T.to_branch_id.in_(list(branch_ids))))).scalars())
