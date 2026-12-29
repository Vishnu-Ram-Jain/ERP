"""Read helpers about ACTIVE Purchase Returns, used by tagging, costing, purchases and Dealer
Transactions. Only models are imported here (no service), so any module can use them without
an import cycle.

"Active" = the current version of a return whose status is active: items carry ``is_current``
(maintained on every save); applications are joined on the return's current version.
"""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.modules.gst.dealer_models import NOTE_ACTIVE, PurchaseReturnCreditNote
from app.modules.purchase_returns.models import (
    ACTIVE,
    TARGET_PURCHASE,
    UNTAGGED,
    PurchaseReturn,
    PurchaseReturnApplication,
    PurchaseReturnItem,
)
from app.modules.transfers.models import WRITTEN_OFF, StockTransferEvent, StockTransferLine

_WT_Q = Decimal("0.001")
LOSS = 1 << 40
E, L = StockTransferEvent, StockTransferLine
_ZERO = Decimal("0")
R = PurchaseReturn
I = PurchaseReturnItem  # noqa: E741
P = PurchaseReturnApplication


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


def current_application():
    """An application in force: goods of an active return, or the GST of a credit note that is active."""
    note = select(PurchaseReturnCreditNote.id).where(PurchaseReturnCreditNote.id == P.credit_note_id,
                                                     PurchaseReturnCreditNote.status == NOTE_ACTIVE).exists()
    return and_(P.return_id == R.id, P.version == R.version, R.status == ACTIVE, R.is_deleted.is_(False),
                or_(P.credit_note_id.is_(None), note))


async def returned_untagged(session: AsyncSession, item_ids, *,
                            exclude_return_id: int | None = None,
                            branch_id: int | None = None) -> dict[int, tuple[int, Decimal]]:
    """{purchase_item_id: (qty, gross g)} returned UNTAGGED on active returns (``branch_id``: by it). These units
    are no longer pending for tagging (counted exactly once: a returned TAGGED piece stays a
    live tagged piece and is counted by ``tagged_totals``)."""
    ids = [i for i in item_ids if i]
    if not ids:
        return {}
    where = [I.purchase_item_id.in_(ids), I.kind == UNTAGGED, I.is_current.is_(True)]
    if exclude_return_id is not None:
        where.append(I.return_id != exclude_return_id)
    if branch_id is not None:
        where.append(I.return_id.in_(select(R.id).where(R.branch_id == branch_id)))
    rows = (await session.execute(
        select(I.purchase_item_id, func.coalesce(func.sum(I.qty), 0), func.coalesce(func.sum(I.gross_wt), 0))
        .where(*where).group_by(I.purchase_item_id))).all()
    return {r[0]: (int(r[1]), _w(r[2])) for r in rows}


async def untagged_consumers(session: AsyncSession, line_id: int, *, exclude_return_id: int | None = None):
    """The active untagged returns of a line and its untagged goods lost on the way to a branch, as cost-sequence entries:
    [(seq_after_product_id, item id, basis, purchase_value)] in sequence order. A loss has the id LOSS + its event id."""
    where = [I.purchase_item_id == line_id, I.kind == UNTAGGED, I.is_current.is_(True)]
    if exclude_return_id is not None:
        where.append(I.return_id != exclude_return_id)
    rows = (await session.execute(
        select(I.seq_after_product_id, I.id, I.qty, I.gross_wt, I.weighted, I.purchase_value)
        .where(*where).order_by(I.seq_after_product_id, I.id))).all()
    out = [(r[0] or 0, r[1], (_w(r[3]) if r[4] else Decimal(int(r[2]))), r[5]) for r in rows]
    undone = select(E.reverses_id).where(E.reverses_id.is_not(None))
    lost = (await session.execute(
        select(E.seq_after_product_id, E.id, E.pieces, E.weight, E.cost_value, L.sent_wt).join(L, E.line_id == L.id)
        .where(L.purchase_item_id == line_id, L.kind == "untagged", E.kind == WRITTEN_OFF, E.id.not_in(undone)))).all()
    out += [(r[0] or 0, LOSS + r[1], (_w(r[3]) if r[5] else Decimal(int(r[2]))), r[4]) for r in lost]
    return sorted(out, key=lambda c: c[:2])


async def applied_to_purchases(session: AsyncSession, purchase_ids, *,
                               exclude_return_id: int | None = None) -> dict[int, tuple[Decimal, Decimal]]:
    """{purchase_id: (value, metal)} that active returns took off what is open on each
    purchase (positive amounts)."""
    ids = [i for i in purchase_ids if i]
    if not ids:
        return {}
    where = [P.target == TARGET_PURCHASE, P.purchase_id.in_(ids)]
    if exclude_return_id is not None:
        where.append(P.return_id != exclude_return_id)
    rows = (await session.execute(
        select(P.purchase_id, func.coalesce(func.sum(P.value), 0), func.coalesce(func.sum(P.metal), 0))
        .join(R, current_application()).where(*where).group_by(P.purchase_id))).all()
    return {r[0]: (money(r[1]), _w(r[2])) for r in rows}


async def applied_for_dealer(session: AsyncSession, dealer_id: int, *,
                             exclude_return_id: int | None = None) -> dict[int, tuple[Decimal, Decimal]]:
    """``applied_to_purchases`` for every purchase of one dealer's active returns."""
    where = [P.target == TARGET_PURCHASE, R.dealer_id == dealer_id]
    if exclude_return_id is not None:
        where.append(P.return_id != exclude_return_id)
    rows = (await session.execute(
        select(P.purchase_id, func.coalesce(func.sum(P.value), 0), func.coalesce(func.sum(P.metal), 0))
        .join(R, current_application()).where(*where).group_by(P.purchase_id))).all()
    return {r[0]: (money(r[1]), _w(r[2])) for r in rows}


async def return_nos_for_purchase(session: AsyncSession, purchase_id: int) -> list[str]:
    """Return IDs of the active returns that contain goods of this purchase."""
    return list((await session.execute(
        select(R.return_no).join(I, I.return_id == R.id)
        .where(I.purchase_id == purchase_id, I.is_current.is_(True)).distinct().order_by(R.return_no))).scalars())


async def returned_line_ids(session: AsyncSession, *purchase_ids: int) -> dict[int, list[str]]:
    """{purchase_item_id: [Return IDs]} of the purchases' lines that are on an active return."""
    rows = (await session.execute(
        select(I.purchase_item_id, R.return_no).join(R, I.return_id == R.id)
        .where(I.purchase_id.in_(purchase_ids), I.is_current.is_(True)).distinct())).all()
    out: dict[int, list[str]] = {}
    for line_id, no in rows:
        out.setdefault(line_id, []).append(no)
    return {k: sorted(v) for k, v in out.items()}


async def active_return_for_product(session: AsyncSession, product_id: int) -> str | None:
    return (await session.execute(
        select(R.return_no).join(I, I.return_id == R.id)
        .where(I.product_id == product_id, I.is_current.is_(True)).limit(1))).scalar_one_or_none()
