"""Shop Metal Stock (ERP-DEV-087): one pure-equivalent balance for each branch, and its append-only movements.

Rules (owner-approved 2026-12-17):

* Metal belongs to the branch that holds it: a Dealer Transaction moves the metal of its own branch, a melting of its own.
* Every movement takes the ``shop_metal_stock`` row lock (the LAST lock: after the purchase,
  bill, note, branch, dealer and old silver entry locks) and the balance never goes negative.
  A refusal writes nothing (the caller's transaction is rolled back).
* Opening stock: once, Admin (``shop_metal:adjust``), reason required. Adjustments: additions
  or reductions, reason required, audited.
* Dealer Transactions move the metal physically paid (-) or received (+), pure equivalent with
  the actual gross weight and purity; never a cash conversion. Only transactions created on or
  after ``activated_at``: a historical transaction never moves metal, also when edited or
  cancelled. An edit whose metal rows are unchanged (remark, date or money only) moves nothing;
  otherwise its open movements are reversed and the new rows posted. A cancellation reverses
  them; refused when the stock would become negative (the metal received was already used).
* Melting: the confirmed recovered pure weight comes in when the entry is processed; a
  cancellation after that reverses it under the same non-negative rule.
"""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, ValidationError
from app.modules.branches import service as branches
from app.modules.metal_stock.models import (
    ADJUSTMENT,
    DEALER_TRANSACTION,
    MELTING,
    OPENING,
    TRANSFER_IN,
    TRANSFER_OUT,
    ShopMetalMovement as M,
    ShopMetalStock,
)

REASON_MIN = 5
_WT = Decimal("0.001")
_ZERO = Decimal("0.000")


def w3(v) -> Decimal:
    return Decimal(v or 0).quantize(_WT, rounding=ROUND_HALF_UP)


def _g(v) -> str:
    return f"{w3(v):,.3f} g"


async def stock(session: AsyncSession, branch_id: int, *, lock: bool = False) -> ShopMetalStock:
    """The stock row of the branch. It is made with the branch, so tracking starts on its first day; missing only in an old
    test database, where tracking then starts at that moment."""
    if lock:
        await lock_row(session, ShopMetalStock, branch_id, "balance", key="branch_id")
    row = (await session.execute(select(ShopMetalStock).where(ShopMetalStock.branch_id == branch_id)
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if row is None:
        # Whole seconds, like the database's CURRENT_TIMESTAMP used for created_at.
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        row = ShopMetalStock(branch_id=branch_id, activated_at=now, balance=_ZERO)
        session.add(row)
        await session.flush()
        if lock:
            await lock_row(session, ShopMetalStock, branch_id, "balance", key="branch_id")
    return row


def _aware(v: dt.datetime) -> dt.datetime:
    return v if v.tzinfo else v.replace(tzinfo=dt.timezone.utc)


def tracked(row: ShopMetalStock, created_at: dt.datetime | None) -> bool:
    """A source created before tracking started is historical: it never moves metal."""
    return created_at is not None and _aware(created_at) >= _aware(row.activated_at)


async def _post(session: AsyncSession, row: ShopMetalStock, entries: list[dict], *, actor: int | None,
                refusal: str) -> list[M]:
    """Write ``entries`` (dicts of movement fields with a signed ``pure_wt``) as one change.
    The final balance must not be negative (``refusal`` explains why it would be); the rows are
    written additions first, so no running balance is ever negative either."""
    entries = [e for e in entries if w3(e["pure_wt"]) != 0]
    if not entries:
        return []
    balance = w3(row.balance)
    final = balance + sum((w3(e["pure_wt"]) for e in entries), _ZERO)
    if final < 0:
        raise ConflictError(
            f"{refusal} The Shop Metal Stock is {_g(balance)}; this change needs "
            f"{_g(balance - final)} more than is in stock. Nothing was saved.",
            details={"balance": f"{balance:.3f}", "after": f"{final:.3f}"})
    out: list[M] = []
    for e in sorted(entries, key=lambda e: w3(e["pure_wt"]), reverse=True):
        balance += w3(e["pure_wt"])
        m = M(**{**e, "pure_wt": w3(e["pure_wt"])}, branch_id=row.branch_id, balance_after=balance, created_by=actor)
        session.add(m)
        out.append(m)
    row.balance = balance
    await session.flush()
    return out


async def _open(session: AsyncSession, source_type: str, source_id: int) -> list[M]:
    """The source's movements still in effect (not reversals, not yet reversed)."""
    reversed_ids = select(M.reverses_id).where(M.reverses_id.is_not(None))
    return list((await session.execute(
        select(M).where(M.source_type == source_type, M.source_id == source_id, M.reverses_id.is_(None),
                        M.id.not_in(reversed_ids)).order_by(M.id))).scalars())


def _reversal(m: M, day: dt.date, reason: str, version: int | None) -> dict:
    return dict(movement_date=day, source_type=m.source_type, source_id=m.source_id, source_version=version,
                reference=m.reference, pure_wt=-w3(m.pure_wt), gross_wt=m.gross_wt, purity_pct=m.purity_pct,
                reverses_id=m.id, reason=reason)


async def transfer(session: AsyncSession, branch_id: int, pure: Decimal, *, transfer_id: int, reference: str, actor: int) -> None:
    """Pure silver that left the branch on a Stock Transfer (-), or arrived or came back there (+)."""
    out = pure < 0
    await _post(session, await stock(session, branch_id, lock=True), [dict(
        movement_date=business_today(), source_type=TRANSFER_OUT if out else TRANSFER_IN, source_id=transfer_id, reference=reference,
        pure_wt=pure, gross_wt=abs(pure), purity_pct=Decimal("99.9"), reason="Sent to another branch" if out else "Stock Transfer")],
        actor=actor, refusal=f"{reference} cannot be sent.")


# ------------------------------------------------------------------ dealer transactions
def _metal_key(rows) -> list[tuple]:
    return sorted((w3(r["gross_wt"]), Decimal(r["purity_pct"]).normalize(), w3(r["pure_wt"])) for r in rows)


async def dealer_transaction(session: AsyncSession, txn, metals: list[dict], *, actor: int, created_at,
                             old: list[dict] | None = None, cancel: bool = False) -> list[int]:
    """Movements of one Dealer Transaction change (called after its ledger entries, under the
    dealer lock). ``metals``: the new version's physical metal rows {gross_wt, purity_pct,
    pure_wt}; ``old``: the previous version's (an edit); ``cancel``: reverse everything.
    Returns the ids of the movements written ([] for a historical transaction)."""
    row = await stock(session, txn.branch_id, lock=True)
    if not tracked(row, created_at):
        return []
    sign = Decimal(-1) if txn.direction == "pay" else Decimal(1)
    if old is not None and not cancel and _metal_key(old) == _metal_key(metals):
        return []          # remark, date or money only: the metal did not move again
    entries: list[dict] = []
    if old is not None or cancel:
        why = "cancelled" if cancel else f"edited (version {txn.version})"
        entries += [_reversal(m, txn.txn_date, f"{txn.txn_no} {why}", txn.version)
                    for m in await _open(session, DEALER_TRANSACTION, txn.id)]
    if not cancel:
        entries += [dict(movement_date=txn.txn_date, source_type=DEALER_TRANSACTION, source_id=txn.id,
                         source_version=txn.version, reference=txn.txn_no, pure_wt=sign * w3(m["pure_wt"]),
                         gross_wt=w3(m["gross_wt"]), purity_pct=Decimal(m["purity_pct"]),
                         reason=f"Metal {'paid to' if sign < 0 else 'received from'} dealer")
                    for m in metals]
    if cancel:
        refusal = (f"Dealer Transaction {txn.txn_no} cannot be cancelled: the metal received on it has already "
                   "left the Shop Metal Stock.")
    elif sign < 0:
        owned = (txn.idempotency_key or "").startswith("purchase:")      # silver given on a Cash and Carry purchase
        refusal = ("Not enough metal in the Shop Metal Stock to "
                   + ("give on this purchase." if owned else f"pay on {txn.txn_no or 'this transaction'}."))
    else:
        refusal = (f"Dealer Transaction {txn.txn_no} cannot be changed this way: the metal received on it has "
                   "already left the Shop Metal Stock.")
    return [m.id for m in await _post(session, row, entries, actor=actor, refusal=refusal)]


# ------------------------------------------------------------------ melting
async def melting_in(session: AsyncSession, batch, *, actor: int, day: dt.date) -> list[int]:
    row = await stock(session, batch.branch_id, lock=True)
    moved = await _post(session, row, [dict(
        movement_date=day, source_type=MELTING, source_id=batch.id, source_version=None, reference=batch.batch_no,
        pure_wt=w3(batch.recovered_pure_wt), gross_wt=w3(batch.gross_wt), purity_pct=None,
        reason=f"Melting {batch.batch_no} processed")], actor=actor, refusal="")
    return [m.id for m in moved]


async def melting_reverse(session: AsyncSession, batch, *, actor: int, reason: str) -> list[int]:
    row = await stock(session, batch.branch_id, lock=True)
    entries = [_reversal(m, business_today(), f"{batch.batch_no} cancelled: {reason}", None)
               for m in await _open(session, MELTING, batch.id)]
    moved = await _post(session, row, entries, actor=actor,
                        refusal=f"Melting {batch.batch_no} cannot be cancelled: its recovered metal has already "
                                "left the Shop Metal Stock.")
    return [m.id for m in moved]


# ------------------------------------------------------------------ opening and adjustments
def _reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < REASON_MIN:
        raise ValidationError(f"A reason (at least {REASON_MIN} characters) is required.",
                              details={"field_errors": {"reason": "Enter the reason (min 5 characters)."}})
    return reason


def _physical(pure, gross, purity) -> tuple[Decimal, Decimal | None, Decimal | None]:
    """Pure weight given directly, or from an actual gross weight and purity."""
    if gross is not None and purity is not None:
        if not (0 < Decimal(purity) <= 100) or Decimal(gross) <= 0:
            raise ValidationError("Gross weight must be greater than 0 and purity between 0 and 100 %.")
        calc = w3(Decimal(gross) * Decimal(purity) / Decimal(100))
        if pure is not None and w3(pure) != calc:
            raise ValidationError(f"Pure weight {_g(pure)} does not match {_g(gross)} at {Decimal(purity).normalize()} % "
                                  f"({_g(calc)}).")
        return calc, w3(gross), Decimal(purity)
    if pure is None or w3(pure) <= 0:
        raise ValidationError("Enter the pure weight (greater than 0), or a gross weight and purity.",
                              details={"field_errors": {"pure_wt": "Pure weight must be greater than 0."}})
    return w3(pure), None, None


async def set_opening(session: AsyncSession, *, pure, gross, purity, day: dt.date | None, reason: str,
                      actor: int) -> M:
    reason = _reason(reason)
    pure, gross, purity = _physical(pure, gross, purity)
    row = await stock(session, await branches.current_id(session), lock=True)
    exists = (await session.execute(select(func.count()).select_from(M).where(
        M.source_type == OPENING, M.branch_id == row.branch_id))).scalar()
    if exists:
        raise ConflictError("The opening Shop Metal Stock is already set. Record an adjustment instead.")
    day = day or business_today()
    [m] = await _post(session, row, [dict(movement_date=day, source_type=OPENING, source_id=None,
                                          source_version=None, reference="Opening", pure_wt=pure, gross_wt=gross,
                                          purity_pct=purity, reason=reason)], actor=actor, refusal="")
    await record_audit(session, actor_user_id=actor, action="opening", entity_type="shop_metal_stock",
                       entity_id=row.id, before={"balance": "0.000"},
                       after={"movement_id": m.id, "pure_wt": f"{pure:.3f}", "date": day.isoformat(), "reason": reason,
                              "balance": f"{m.balance_after:.3f}"})
    await session.commit()
    return m


async def adjust(session: AsyncSession, *, direction: str, pure, gross, purity, day: dt.date | None, reason: str,
                 actor: int) -> M:
    reason = _reason(reason)
    if direction not in ("add", "reduce"):
        raise ValidationError("Choose Add or Reduce.")
    pure, gross, purity = _physical(pure, gross, purity)
    row = await stock(session, await branches.current_id(session), lock=True)
    before = w3(row.balance)
    day = day or business_today()
    signed = pure if direction == "add" else -pure
    [m] = await _post(session, row, [dict(movement_date=day, source_type=ADJUSTMENT, source_id=None,
                                          source_version=None, reference="Adjustment", pure_wt=signed,
                                          gross_wt=gross, purity_pct=purity, reason=reason)],
                      actor=actor, refusal="The reduction is more than the Shop Metal Stock.")
    await record_audit(session, actor_user_id=actor, action="adjust", entity_type="shop_metal_stock",
                       entity_id=row.id, before={"balance": f"{before:.3f}"},
                       after={"movement_id": m.id, "pure_wt": f"{signed:.3f}", "date": day.isoformat(),
                              "reason": reason, "balance": f"{m.balance_after:.3f}"})
    await session.commit()
    return m


# ------------------------------------------------------------------ reading
async def balance(session: AsyncSession) -> Decimal:
    """Pure grams of the branches the person is looking at."""
    return sum([w3((await stock(session, b)).balance) for b in await branches.seen(session)], _ZERO)


async def summary(session: AsyncSession) -> dict:
    here = await branches.seen(session)
    rows = [await stock(session, b) for b in here]
    opening = (await session.execute(select(func.count(M.branch_id.distinct())).where(
        M.source_type == OPENING, M.branch_id.in_(here)))).scalar()
    total = (await session.execute(select(func.coalesce(func.sum(M.pure_wt), 0)).where(M.branch_id.in_(here)))).scalar()
    out = {"balance": sum((w3(r.balance) for r in rows), _ZERO), "movements_total": w3(total),
           "activated_at": min(r.activated_at for r in rows), "opening_set": opening == len(here)}
    await session.commit()         # a lazily created stock row is kept
    return out


async def movements(session: AsyncSession, *, date_from: dt.date | None, date_to: dt.date | None,
                    source_type: str | None, page: int, page_size: int, order: list | None = None
                    ) -> tuple[list[M], int]:
    """``order``: the ORDER BY (default newest first); the stored balance after each movement never changes."""
    where = [M.branch_id.in_(await branches.seen(session))]
    if date_from:
        where.append(M.movement_date >= date_from)
    if date_to:
        where.append(M.movement_date <= date_to)
    if source_type:
        where.append(M.source_type == source_type)
    total = (await session.execute(select(func.count()).select_from(M).where(*where))).scalar()
    rows = list((await session.execute(select(M).where(*where).order_by(*(order or [M.id.desc()]))
                                       .offset((page - 1) * page_size).limit(page_size))).scalars())
    return rows, int(total or 0)
