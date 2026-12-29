"""What active Dealer Transactions have settled, and the safeguards that protect it.

A settlement points at a liability: a dealer's opening balance, one posted Credit
purchase or (Stage 5, ERP-DEV-042) one active dealer sale bill. While a settlement is
active, the liability may not shrink below what is settled, flip between Credit and Debit,
move to another dealer or stop being a Credit purchase: the purchase amendment /
cancellation, the bill edit / cancellation and the dealer edit that would do so are refused
with a message naming the transactions (owner rule L, ERP-DEV-034). Nothing is ever
reallocated silently.

"Active" = the rows of a transaction's CURRENT version while the transaction is active.

A Cash and Carry purchase may own one entry: the silver given on it (owner 2026-12-26). It is written, changed and
cancelled only with its purchase (``purchases.silver``), so it never blocks that purchase.
"""
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.money import money
from app.core.exceptions import ConflictError
from app.modules.dealer_transactions.models import (
    ACTIVE,
    CREDIT_SIDE,
    METAL_GST,
    OPENING,
    PAY,
    PURCHASE,
    PURCHASE_RETURN,
    SALE,
    SALE_CREDIT,
    DealerTransaction,
    DealerTransactionAllocation,
)

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")
A = DealerTransactionAllocation
T = DealerTransaction


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT_Q, rounding=ROUND_HALF_UP)


# The idempotency key of a purchase's own silver entry: "purchase:<purchase id>:<n>". The column is unique, so a purchase
# can never make the same entry twice.
OWN_KEY = "purchase:"


def owner_id(txn: DealerTransaction) -> int | None:
    """The Cash and Carry purchase this entry belongs to."""
    key = txn.idempotency_key or ""
    return int(key.split(":")[1]) if key.startswith(OWN_KEY) else None


def not_owned():
    return or_(T.idempotency_key.is_(None), T.idempotency_key.not_like(f"{OWN_KEY}%"))


def active_join():
    return and_(A.transaction_id == T.id, A.version == T.version, T.status == ACTIVE, T.is_deleted.is_(False))


def sign_of(direction: str, side: str | None = None) -> int:
    """How a settlement moves the ledger: against a Credit balance it takes off (-1), against a Debit balance it adds (+1).
    An Adjust says so on each row (``side``)."""
    return -1 if direction == PAY or side == CREDIT_SIDE else 1


async def moves(session: AsyncSession, *where) -> dict[tuple[str, int | None], tuple[Decimal, Decimal]]:
    """Signed ledger movement of every active settlement matching ``where``, by row:
    {("opening", None) | ("purchase", purchase_id) | ("sale", sale_id) | ("purchase_return",
    return_id) | ("metal_gst", transaction_id): (value, metal)}, the GST of silver included. A Pay settles a Credit balance (movement -), a Receive settles
    a Debit balance (movement +); an Adjust does both, row by row."""
    rows = await session.execute(
        select(A.target, A.purchase_id, A.sale_id, A.purchase_return_id, A.gst_txn_id, T.direction, A.side,
               func.coalesce(func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst), 0),
               func.coalesce(func.sum(A.metal_by_metal + A.metal_by_money), 0))
        .join(T, active_join())
        .where(*where)
        .group_by(A.target, A.purchase_id, A.sale_id, A.purchase_return_id, A.gst_txn_id, T.direction, A.side))
    out: dict[tuple[str, int | None], tuple[Decimal, Decimal]] = {}
    for target, pid, sid, rid, gid, direction, side, value, metal in rows:
        sign = sign_of(direction, side)
        key = (target, source_id(target, pid, sid, rid, gid))
        v, m = out.get(key, (_ZERO, _ZERO))
        out[key] = (money(v + sign * money(value)), _w(m + sign * _w(metal)))
    return out


def source_id(target: str, purchase_id, sale_id, return_id, gst_txn_id=None) -> int | None:
    return {PURCHASE: purchase_id, SALE: sale_id, SALE_CREDIT: sale_id, PURCHASE_RETURN: return_id,
            METAL_GST: gst_txn_id}.get(target)


async def _txn_nos(session: AsyncSession, *where) -> list[str]:
    return list((await session.execute(
        select(T.txn_no).join(A, active_join()).where(*where).distinct().order_by(T.txn_no))).scalars())


def problem(new_original: Decimal, move: Decimal) -> bool:
    """True when a liability of ``new_original`` (signed) can no longer carry a settled
    movement of ``move`` (signed, toward zero): it shrank below it or changed side."""
    if move == 0:
        return False
    if new_original == 0 or (new_original > 0) == (move > 0):
        return True
    return abs(move) > abs(new_original)


def _fmt(v: Decimal, metal: bool) -> str:
    side = "Cr" if v > 0 else "Dr" if v < 0 else ""
    text = f"{abs(v):,.3f} g" if metal else f"{abs(v):,.2f}"
    return f"{text} {side}".strip()


async def guard_purchase_amendment(session: AsyncSession, purchase, *, dealer_before, model_before,
                                   new_outstanding: tuple[Decimal, Decimal]) -> None:
    """Refuse an amendment of a purchase with active settlements that would change its
    dealer or Business Model, or leave less outstanding than is already settled. What active
    Purchase Returns took off the purchase counts as settled too (owner 2026-12-16)."""
    from app.modules.purchase_returns import queries as pr_queries   # no import cycle
    where = (A.target == PURCHASE, A.purchase_id == purchase.id, not_owned())
    mv = (await moves(session, *where)).get((PURCHASE, purchase.id), (_ZERO, _ZERO))
    returned = (await pr_queries.applied_to_purchases(session, [purchase.id])).get(purchase.id)
    if returned is not None:
        mv = (money(mv[0] - returned[0]), _w(mv[1] - returned[1]))
    if mv == (_ZERO, _ZERO):
        return
    txns = await _txn_nos(session, *where)
    names = [f"Dealer Transaction {', '.join(txns)}"] if txns else []
    if returned is not None and returned != (_ZERO, _ZERO):
        names.append(f"Purchase Return {', '.join(await pr_queries.return_nos_for_purchase(session, purchase.id))}")
    nos = " and ".join(names)
    detail = ", ".join(txns)
    ref = purchase.receipt_no or f"#{purchase.id}"
    if purchase.dealer_id != dealer_before:
        raise ConflictError(f"Purchase {ref} is settled by {nos}, so its dealer cannot change. "
                            "Cancel those settlements first.", details={"dealer_id": "settled", "transactions": detail})
    if purchase.business_model != model_before:
        raise ConflictError(f"Purchase {ref} is settled by {nos}, so its Business Model cannot "
                            "change. Cancel those settlements first.",
                            details={"business_model": "settled", "transactions": detail})
    errors = []
    for new, move, metal in ((new_outstanding[0], mv[0], False), (new_outstanding[1], mv[1], True)):
        if problem(new, move):
            errors.append(f"{'metal' if metal else 'value'} {_fmt(-move, metal)} is settled but the amendment "
                          f"would leave {_fmt(new, metal)}")
    if errors:
        raise ConflictError(f"Purchase {ref} is settled by {nos}: " + "; ".join(errors)
                            + ". Edit or cancel those settlements first.", details={"transactions": detail})


async def guard_purchase_cancel(session: AsyncSession, purchase) -> None:
    where = (A.target == PURCHASE, A.purchase_id == purchase.id, not_owned())
    nos = await _txn_nos(session, *where)
    if nos:
        raise ConflictError(
            f"Purchase {purchase.receipt_no or purchase.id} is settled by Dealer Transaction {', '.join(nos)}. "
            "Cancel those settlements before cancelling the purchase.", details={"transactions": ", ".join(nos)})


async def guard_opening_change(session: AsyncSession, dealer, new_value: Decimal, new_metal: Decimal) -> None:
    """Refuse a dealer edit that would leave its opening balance smaller than what is
    settled against it, or change its side (D-D). Increases are allowed."""
    where = (A.target == OPENING, T.dealer_id == dealer.id)
    mv = (await moves(session, *where)).get((OPENING, None))
    if mv is None:
        return
    errors = []
    for new, move, metal in ((money(new_value), mv[0], False), (_w(new_metal), mv[1], True)):
        if problem(new, move):
            errors.append(f"opening {'metal' if metal else 'value'} {_fmt(-move, metal)} is settled but would "
                          f"become {_fmt(new, metal)}")
    if errors:
        nos = ", ".join(await _txn_nos(session, *where))
        raise ConflictError(f"The opening balance of this dealer is settled by Dealer Transaction {nos}: "
                            + "; ".join(errors) + ". Edit or cancel those settlements first.",
                            details={"transactions": nos})


# ------------------------------------------------------------------ dealer sale bills (Stage 5)
async def sale_txn_nos(session: AsyncSession, sale_id: int) -> list[str]:
    """Active Dealer Transactions that settle this bill (current versions)."""
    return await _txn_nos(session, A.target == SALE, A.sale_id == sale_id)


async def credit_txn_nos(session: AsyncSession, sale_id: int) -> list[str]:
    """Active Dealer Transactions that pay out credit this bill left the dealer (owner 2026-12-19)."""
    return await _txn_nos(session, A.target == SALE_CREDIT, A.sale_id == sale_id)


async def sale_cancel_blocker(session: AsyncSession, sale) -> str | None:
    """A dealer bill settled by an active Dealer Transaction, or whose credit one pays out,
    cannot be cancelled: the settlement must be edited or cancelled first (owner 2026-12-12,
    2026-12-19)."""
    nos = await sale_txn_nos(session, sale.id)
    if nos:
        return (f"Bill {sale.bill_no} is settled by Dealer Transaction {', '.join(nos)}. Edit or cancel those "
                "settlements before cancelling the bill.")
    nos = await credit_txn_nos(session, sale.id)
    if nos:
        return (f"The credit bill {sale.bill_no} left the dealer is paid out by Dealer Transaction "
                f"{', '.join(nos)}. Edit or cancel those settlements before cancelling the bill.")
    return None


async def sale_edit_blocker(session: AsyncSession, sale, new_net_payable: Decimal,
                            new_exchange_excess: Decimal | None = None) -> str | None:
    """A bill edit may not leave the Net Payable below what Dealer Transactions settle, nor
    change the bill's money (Net Payable, exchange excess) while a Dealer Transaction pays out
    the credit the bill left the dealer."""
    if sale.party_type == "dealer" and (
            money(new_net_payable) != money(sale.net_payable)
            or (new_exchange_excess is not None and money(new_exchange_excess) != money(sale.exchange_excess))):
        nos = await credit_txn_nos(session, sale.id)
        if nos:
            return (f"The credit bill {sale.bill_no} left the dealer is paid out by Dealer Transaction "
                    f"{', '.join(nos)}; this edit would change the bill's amounts. Edit or cancel those "
                    "settlements first.")
    settled = money(sale.dealer_settled or 0)
    if settled <= 0 or money(new_net_payable) >= settled:
        return None
    nos = ", ".join(await sale_txn_nos(session, sale.id))
    return (f"{settled:,.2f} of bill {sale.bill_no} is settled by Dealer Transaction {nos}; the edit would leave a "
            f"Net Payable of {money(new_net_payable):,.2f}. Edit or cancel those settlements first.")


# ------------------------------------------------------------------ Purchase Return Notes
async def return_txn_nos(session: AsyncSession, return_id: int) -> list[str]:
    """Active Dealer Transactions that settle what this Purchase Return Note leaves owed."""
    return await _txn_nos(session, A.target == PURCHASE_RETURN, A.purchase_return_id == return_id)
