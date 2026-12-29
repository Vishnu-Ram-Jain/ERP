"""GST that can never be claimed becomes cost, once (GST Phase 2, section 7 of the design).

``engine.Register`` calls ``follow`` for every movement into or out of "blocked" and "permanently reversed", and ``undo`` when
a planned one is taken back. So for each document

    sum of its ``gst_cost_entries`` = its GST that is blocked or permanently reversed

and each entry says where that part lies. The Purchase Value never changes, and neither do saved bills or dealer balances.

* A piece in stock carries its part in ``products.gst_cost``; the bill or gift saves it with the piece. What becomes known
  after a piece was sold or given is a cost of that day ("GST not recoverable", "Gifts given").
* Goods lost on the way to another branch: a cost of the loss, like a gift.
* Goods not tagged yet: the part waits on the purchase line and passes to the pieces when they are tagged.
* An expense keeps its own category. Silver received is stock in grams without a value, so its part is "not recoverable".
* The parts follow the goods: by the taxed value of each purchase line, then by the same weight rule as the Purchase Value.
  Goods whose GST the dealer took back with a credit note carry none.
* GST that is claimable after all comes off the places that carry it now. A piece that comes back to stock brings back what
  its bill saved; what was already a cost of a month stays there.

Lock order: the purchase, or the pieces of a bill, are locked before the GST month and the credit record (``lock_goods``).
"""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.orm.util import identity_key

from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError
from app.modules.gst.dealer_models import DEBIT_NOTE, PurchaseReturnCreditNote
from app.modules.inventory import costing
from app.modules.inventory.models import Product
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    ACTIVE,
    AT_EXPENSE,
    AT_GIFT,
    AT_LINE,
    AT_LOST,
    AT_METAL,
    AT_OTHER,
    AT_PIECE,
    AT_SOLD,
    BLOCKED,
    PERMANENT,
    REDUCED,
    REMOVED,
    GstCostEntry,
    ItcDocument,
    ItcEntry,
    SupplierBill,
)
from app.modules.inventory import models as inv
from app.modules.purchase_returns.models import PurchaseReturnItem
from app.modules.purchase_returns.queries import LOSS
from app.modules.purchases import pricing
from app.modules.purchases.models import Purchase, PurchaseItem

_ZERO = Decimal("0")
LOST = (BLOCKED, PERMANENT)
C = GstCostEntry
IN_STOCK, SOLD, GIFTED, RETURNED = "in_stock", "sold", "gifted", "returned"


@dataclass(frozen=True)
class Key:
    """One thing that can carry GST: a piece, a purchase line's untagged goods, untagged goods that were lost (the id of the loss),
    an expense, or none of these."""
    place: str
    id: int = 0


@dataclass
class Unit:
    key: Key
    weight: Decimal                            # its taxed value


# ------------------------------------------------------------------ what a document's GST was paid for
async def _pieces(session: AsyncSession, *where) -> list:
    return list((await session.execute(select(
        Product.id, Product.status, Product.gross_wt, Product.transaction_type, Product.purchase_item_id, Product.purchase_value)
        .where(*where, Product.is_deleted.is_(False)).order_by(Product.id))).all())


async def _purchase_units(session: AsyncSession, purchase_id: int) -> list[Unit]:
    from app.modules.purchase_returns import credit_notes
    p = await session.get(Purchase, purchase_id)
    lines = list((await session.execute(select(PurchaseItem).where(
        PurchaseItem.purchase_id == purchase_id, PurchaseItem.is_deleted.is_(False)).order_by(PurchaseItem.id)
        .execution_options(populate_existing=True))).scalars())
    pieces = await _pieces(session, Product.purchase_item_id.in_([ln.id for ln in lines]))
    open_part = {r.return_id: (r.waiting.total / r.tax.total if r.tax.total else _ZERO)
                 for r in (await credit_notes.returned(session, [purchase_id])).get(purchase_id, [])}
    of_piece, of_item = {}, {}
    for i in (await session.execute(select(PurchaseReturnItem).where(
            PurchaseReturnItem.purchase_id == purchase_id, PurchaseReturnItem.is_current.is_(True)))).unique().scalars():
        of_piece[i.product_id] = of_item[i.id] = open_part.get(i.return_id, Decimal(1))
    out = []
    for ln in lines:
        value = pricing.line_charges(ln) if p.tax_basis == pricing.TAX_BASIS_CHARGES else money(ln.sub_total)
        if value <= 0:
            continue
        mine = [x for x in pieces if x.purchase_item_id == ln.id]
        seq = [((x.id, 1, 0), costing.weight_of(x), x) for x in mine]
        seq += [((after, 2, rid), basis, None) for after, rid, basis, *_ in await costing.untagged_returns(session, ln.id)]
        seq.sort(key=lambda s: s[0])
        values = costing.allocate(value, costing.basis_of(ln), [w for _, w, _ in seq])
        rest = value
        untagged = _ZERO
        for (order, _, x), v in zip(seq, values):
            v = v or _ZERO
            rest -= v
            if x is not None:
                out.append(Unit(Key(AT_PIECE, x.id), v * (of_piece.get(x.id, Decimal(1)) if x.status == RETURNED else 1)))
            elif order[2] >= LOSS:
                out.append(Unit(Key(AT_LOST, order[2] - LOSS), v))
            else:
                untagged += v * of_item.get(order[2], Decimal(1))
        if (untagged := untagged + max(rest, _ZERO)) > 0:
            out.append(Unit(Key(AT_LINE, ln.id), untagged))
    return out


async def units(session: AsyncSession, doc: ItcDocument) -> list[Unit]:
    if doc.dealer_transaction_id is not None:
        return [Unit(Key(AT_METAL), Decimal(1))]
    purchase_id = doc.purchase_id
    if doc.credit_note_id is not None:
        note = await session.get(PurchaseReturnCreditNote, doc.credit_note_id)
        purchase_id = note.purchase_id
    found: list[Unit] = []
    if purchase_id is not None:
        found = await _purchase_units(session, purchase_id)
    elif doc.supplier_bill_id is not None:
        bill = await session.get(SupplierBill, doc.supplier_bill_id)
        if bill.expense_id is not None:
            return [Unit(Key(AT_EXPENSE, bill.expense_id), Decimal(1))]
        found = [Unit(Key(AT_PIECE, p.id), Decimal(p.purchase_value or 0)) for p in await _pieces(session, _on_bill(bill))]
    if not found:
        return [Unit(Key(AT_OTHER), Decimal(1))]
    return found


def _on_bill(bill: SupplierBill):
    if bill.acquisition_id is None:
        return Product.supplier_bill_id == bill.id
    from app.modules.orders.models import ProductOrderPiece
    return Product.id.in_(select(ProductOrderPiece.product_id).where(ProductOrderPiece.acquisition_id == bill.acquisition_id))


async def documents_of(session: AsyncSession, product: Product) -> list[int]:
    """The credit records that hold the GST of a piece."""
    where = []
    if product.purchase_item_id is not None:
        where = [_of_purchase(select(PurchaseItem.purchase_id).where(PurchaseItem.id == product.purchase_item_id).scalar_subquery())]
    elif product.supplier_bill_id is not None:
        where = [ItcDocument.supplier_bill_id == product.supplier_bill_id]
    elif product.order_item_id is not None:
        from app.modules.orders.models import ProductOrderPiece
        where = [ItcDocument.supplier_bill_id.in_(select(SupplierBill.id).join(
            ProductOrderPiece, ProductOrderPiece.acquisition_id == SupplierBill.acquisition_id).where(
            ProductOrderPiece.product_id == product.id, SupplierBill.status == ACTIVE))]
    if not where:
        return []
    return list((await session.execute(select(ItcDocument.id).where(*where, ItcDocument.status == ACTIVE).order_by(ItcDocument.id)
                                       )).scalars())


async def documents_of_purchase(session: AsyncSession, purchase_id: int) -> list[int]:
    return list((await session.execute(select(ItcDocument.id).where(
        _of_purchase(purchase_id), ItcDocument.status == ACTIVE).order_by(ItcDocument.id))).scalars())


def _of_purchase(purchase_id):
    N = PurchaseReturnCreditNote
    return or_(ItcDocument.purchase_id == purchase_id, ItcDocument.credit_note_id.in_(
        select(N.id).where(N.purchase_id == purchase_id, N.kind == DEBIT_NOTE)))


async def lock_goods(session: AsyncSession, doc: ItcDocument) -> None:
    """Before the GST month: the purchase (every sale, gift and return of its pieces locks it), or the pieces of a bill."""
    purchase_id = doc.purchase_id
    if doc.credit_note_id is not None:
        purchase_id = (await session.execute(select(PurchaseReturnCreditNote.purchase_id).where(
            PurchaseReturnCreditNote.id == doc.credit_note_id))).scalar_one()
    if purchase_id is not None:
        await lock_row(session, Purchase, purchase_id, "updated_at")
    elif doc.supplier_bill_id is not None:
        bill = await session.get(SupplierBill, doc.supplier_bill_id)
        for p in await _pieces(session, _on_bill(bill)) if bill.expense_id is None else ():
            await lock_row(session, Product, p.id)


# ------------------------------------------------------------------ where the cost lies now
Where = tuple[str, int | None]                     # (place, the gift or the loss)


def _key(row) -> Key:
    if row.product_id is not None:
        return Key(AT_PIECE, row.product_id)
    return Key(row.place, row.purchase_item_id or row.expense_id or row.transfer_event_id or 0)


async def standing(session: AsyncSession, document_id: int) -> dict[Key, dict[Where, Decimal]]:
    """{piece, line, ...: {place: amount}} without what adds up to nothing."""
    out: dict[Key, dict[Where, Decimal]] = {}
    for r in (await session.execute(select(
            C.place, C.product_id, C.purchase_item_id, C.expense_id, C.gift_id, C.transfer_event_id, func.sum(C.amount).label("amount"))
            .where(C.document_id == document_id)
            .group_by(C.place, C.product_id, C.purchase_item_id, C.expense_id, C.gift_id, C.transfer_event_id)
            .order_by(C.place, C.product_id, C.purchase_item_id))).all():
        if v := money(r.amount):
            out.setdefault(_key(r), {})[(r.place, r.gift_id or r.transfer_event_id)] = v
    return out


def _sum(places: dict[Where, Decimal]) -> Decimal:
    return sum(places.values(), _ZERO)


async def _now(session: AsyncSession, keys: Iterable[Key]) -> dict[Key, Where]:
    """The place that takes a cost of each of these today."""
    out: dict[Key, Where] = {k: (k.place, k.id if k.place == AT_LOST else None) for k in keys}
    ids = [k.id for k in out if k.place == AT_PIECE]
    given, lost = [], []
    for n in range(0, len(ids), 500):
        for pid, status in (await session.execute(select(Product.id, Product.status).where(Product.id.in_(ids[n:n + 500])))).all():
            if status == SOLD:
                out[Key(AT_PIECE, pid)] = (AT_SOLD, None)
            elif status == GIFTED:
                given.append(pid)
            elif status == inv.LOST:
                lost.append(pid)
    if given:
        from app.modules.schemes.models import GIFT_ISSUED, SchemeGiftIssue
        for pid, gift in (await session.execute(select(SchemeGiftIssue.product_id, SchemeGiftIssue.id).where(
                SchemeGiftIssue.product_id.in_(given), SchemeGiftIssue.status == GIFT_ISSUED))).all():
            out[Key(AT_PIECE, pid)] = (AT_GIFT, gift)
    if lost:
        from app.modules.transfers.models import WRITTEN_OFF, StockTransferEvent as E, StockTransferLine as L
        for pid, event in (await session.execute(select(L.product_id, func.max(E.id)).join(L, E.line_id == L.id).where(
                L.product_id.in_(lost), E.kind == WRITTEN_OFF).group_by(L.product_id))).all():
            out[Key(AT_PIECE, pid)] = (AT_LOST, event)
    return out


async def _write(session: AsyncSession, doc: ItcDocument, rows: list[tuple[Key, Where, Decimal]], actor: int, *,
                 entry: ItcEntry | None = None, day: dt.date | None = None) -> None:
    added: dict[tuple[Key, Where], Decimal] = {}
    for key, where, amount in rows:
        added[key, where] = added.get((key, where), _ZERO) + amount
    pieces: dict[int, Decimal] = {}
    for (key, (place, about)), amount in added.items():
        if not amount:
            continue
        piece = key.id if key.place == AT_PIECE else None
        session.add(C(document_id=doc.id, itc_entry_id=entry.id if entry is not None else None, place=place, product_id=piece,
                      purchase_item_id=key.id if place == AT_LINE else None, expense_id=key.id if place == AT_EXPENSE else None,
                      gift_id=about if place == AT_GIFT else None, transfer_event_id=about if place == AT_LOST else None, entry_date=day or (entry.entry_date if entry is not None else business_today()), amount=amount,
                      created_by=actor))
        if place == AT_PIECE:
            pieces[piece] = amount
    await session.flush()
    for pid in sorted(pieces):
        old = money((await session.execute(select(Product.gst_cost).where(Product.id == pid))).scalar_one())
        new = money(old + pieces[pid])
        # Compare and set: a piece sold in the same moment by a save that holds no lock of ours is refused, never missed.
        res = await session.execute(update(Product).where(Product.id == pid, Product.gst_cost == old, Product.status.not_in((SOLD, GIFTED)))
                                    .values(gst_cost=new, updated_by=actor).execution_options(synchronize_session=False))
        if res.rowcount != 1:
            raise ConflictError("A piece of this purchase was sold in the same moment. Nothing was saved: try again.")
        loaded = session.sync_session.identity_map.get(identity_key(Product, pid))
        if loaded is not None and "gst_cost" in loaded.__dict__:
            set_committed_value(loaded, "gst_cost", new)


# ------------------------------------------------------------------ following the register
def whole(balance) -> Tax:
    """The GST of a document that is still its own: not taken off by a credit note, an amendment or a cancellation."""
    out = NONE
    for state, tax in balance.now.items():
        if state not in (REDUCED, REMOVED):
            out = out.plus(tax)
    return out


def _split(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Exact to the paisa, in the order given."""
    if not any(w > 0 for w in weights):
        weights = [Decimal(1)] * len(weights)
    return [v or _ZERO for v in costing.allocate(amount, sum(weights, _ZERO), weights)] if amount > 0 else [_ZERO] * len(weights)


async def follow(reg, e: ItcEntry) -> None:
    """One movement of the register. ``reg.about``: it is about goods given away or lost (``itc.gifts``)."""
    if (e.from_state in LOST) != (e.to_state in LOST):
        await (_add if e.to_state in LOST else _take)(reg, e, Tax.of(e).total)


async def undo(reg, e: ItcEntry) -> None:
    """A planned movement was taken back before its return was recorded."""
    if (e.from_state in LOST) != (e.to_state in LOST):
        await (_take if e.to_state in LOST else _add)(reg, e, Tax.of(e).total)


async def _add(reg, e: ItcEntry, amount: Decimal) -> None:
    s, doc = reg.session, reg.doc
    if reg.about is not None:
        rows = [(reg.about.key, reg.about.where, amount)]
    else:
        have = {k: _sum(v) for k, v in (await standing(s, doc.id)).items()}
        rows = await _spread(s, await units(s, doc), whole(reg.balance).total, have, amount)
    await _write(s, doc, rows, reg.actor, entry=e, day=reg.today)


async def _spread(session: AsyncSession, found: list[Unit], total: Decimal, have: dict[Key, Decimal], amount: Decimal) -> list:
    """``amount`` over the goods, first where less than their share of the whole GST lies."""
    shares = _split(total, [u.weight for u in found])
    left = [max(share - have.get(u.key, _ZERO), _ZERO) for u, share in zip(found, shares)]
    parts = _split(amount, left if any(left) else [u.weight for u in found])
    now = await _now(session, [u.key for u, part in zip(found, parts) if part])
    return [(u.key, now[u.key], part) for u, part in zip(found, parts) if part]


async def _take(reg, e: ItcEntry, amount: Decimal) -> None:
    """GST that was lost and is not any more, or that the dealer's credit note settles: off the places that carry it. First
    the goods it is about, then the rest in proportion."""
    s, doc = reg.session, reg.doc
    have = {k: v for k, v in (await standing(s, doc.id)).items() if _sum(v) > 0}
    first: dict[Key, Decimal] = {}
    for r in (await s.execute(select(C).where(C.itc_entry_id == e.id))).scalars():
        first[_key(r)] = first.get(_key(r), _ZERO) + r.amount                # an undone plan: where it was put
    if reg.about is not None:
        first = {reg.about.key: amount}
    elif e.credit_note_id is not None and e.to_state not in LOST:
        first = dict.fromkeys(await _returned_goods(s, doc, e.credit_note_id), amount)
    now, rows = await _now(s, have), []
    for most in ({k: min(v, _sum(have[k])) for k, v in first.items() if k in have}, None):
        limits = most if most is not None else {k: _sum(v) for k, v in have.items()}
        part = min(amount, sum(limits.values(), _ZERO))
        for k, off in zip(limits, _split(part, list(limits.values())) if part > 0 else ()):
            # First what is already a cost of a month, then what the piece itself carries.
            for where in sorted(have[k], key=lambda w: (w[0] == AT_PIECE, w[0], w[1] or 0)):
                here = min(off, max(have[k][where], _ZERO))
                have[k][where] -= here
                off -= here
                rows.append((k, now[k] if where[0] == AT_PIECE else where, -here))
        amount -= part
    if amount:                                 # never expected; kept visible instead of lost
        rows.append((Key(AT_OTHER), (AT_OTHER, None), -amount))
    await _write(s, doc, rows, reg.actor, entry=e, day=reg.today)


async def _returned_goods(session: AsyncSession, doc: ItcDocument, note_id: int) -> list[Key]:
    note = await session.get(PurchaseReturnCreditNote, note_id)
    if note.purchase_return_id is None:
        return []
    I = PurchaseReturnItem
    return [Key(AT_PIECE, pid) if pid is not None else Key(AT_LINE, line) for pid, line in (await session.execute(
        select(I.product_id, I.purchase_item_id).where(I.return_id == note.purchase_return_id, I.is_current.is_(True),
                                                       I.purchase_id == doc.purchase_id))).all()]


# ------------------------------------------------------------------ the goods change, the GST does not
async def _documents(session: AsyncSession, *where) -> list[ItcDocument]:
    return list((await session.execute(select(ItcDocument).where(ItcDocument.id.in_(select(C.document_id).where(*where)))
                                       .order_by(ItcDocument.id))).scalars())


async def tagged(session: AsyncSession, line_id: int, new_ids: Iterable[int], actor: int) -> None:
    """Pieces were tagged: they take their part of what waits on their purchase line."""
    await _off_line(session, line_id, {Key(AT_PIECE, i): (AT_PIECE, None) for i in new_ids}, actor)


async def lost_untagged(session: AsyncSession, line_id: int, event_id: int, actor: int) -> None:
    """Untagged goods were lost: they take their part of what waits on the line, as a cost of the loss."""
    await _off_line(session, line_id, {Key(AT_LOST, event_id): (AT_LOST, event_id)}, actor)


async def _off_line(session: AsyncSession, line_id: int, new: dict[Key, Where], actor: int) -> None:
    pool = Key(AT_LINE, line_id)
    for doc in await _documents(session, C.purchase_item_id == line_id):
        waiting = _sum((await standing(session, doc.id)).get(pool, {}))
        found = [u for u in await units(session, doc) if u.key in new or u.key == pool]
        if waiting <= 0 or not any(u.key in new and u.weight > 0 for u in found):
            continue
        parts = zip(found, _split(waiting, [u.weight for u in found]))
        rows = [(u.key, new[u.key], part) for u, part in parts if u.key != pool]
        await _write(session, doc, [*rows, (pool, (AT_LINE, None), -sum((r[2] for r in rows), _ZERO))], actor)


async def _relocate(session: AsyncSession, key: Key, frm: Where, to: tuple[Key, Where], actor: int) -> None:
    for doc in await _documents(session, C.product_id == key.id if key.place == AT_PIECE else C.transfer_event_id == key.id):
        if amount := (await standing(session, doc.id)).get(key, {}).get(frm, _ZERO):
            await _write(session, doc, [(key, frm, -amount), (*to, amount)], actor)


async def voided(session: AsyncSession, product: Product, actor: int) -> None:
    """A tag entered by mistake, still in stock: what the piece carries waits on its purchase line again."""
    if product.purchase_item_id is not None and product.gst_cost:
        await _relocate(session, Key(AT_PIECE, product.id), (AT_PIECE, None), (Key(AT_LINE, product.purchase_item_id), (AT_LINE, None)), actor)


async def gift_back(session: AsyncSession, gift, actor: int) -> None:
    """A gift came back, its piece is in stock again: what was a cost of the gift lies on the piece."""
    piece = Key(AT_PIECE, gift.product_id)
    await _relocate(session, piece, (AT_GIFT, gift.id), (piece, (AT_PIECE, None)), actor)


async def lost_piece(session: AsyncSession, product_id: int, event_id: int, actor: int) -> None:
    """A piece was lost on the way to another branch: what it carried is a cost of the loss."""
    piece = Key(AT_PIECE, product_id)
    await _relocate(session, piece, (AT_PIECE, None), (piece, (AT_LOST, event_id)), actor)


async def found_piece(session: AsyncSession, product_id: int, event_id: int, actor: int) -> None:
    piece = Key(AT_PIECE, product_id)
    await _relocate(session, piece, (AT_LOST, event_id), (piece, (AT_PIECE, None)), actor)


async def found_untagged(session: AsyncSession, line_id: int, event_id: int, actor: int) -> None:
    await _relocate(session, Key(AT_LOST, event_id), (AT_LOST, event_id), (Key(AT_LINE, line_id), (AT_LINE, None)), actor)


async def regroup(session: AsyncSession, doc: ItcDocument | None, actor: int) -> None:
    """The goods of a document changed. A purchase: what lies on a line that is gone, or on a returned piece the dealer has
    credited, is shared by the others. A bill of several pieces: what its pieces in stock carry is shared again. What a sale
    or gift already took stays."""
    if doc is None or not (have := await standing(session, doc.id)):
        return
    found = await units(session, doc)
    if not any(u.weight > 0 and u.key.place != AT_OTHER for u in found):
        return
    keep = {u.key for u in found if u.weight > 0} if doc.purchase_id is not None else set()
    now = await _now(session, have)
    moving = {k: v[now[k]] for k, v in have.items()
              if k not in keep and now[k][0] in (AT_PIECE, AT_LINE, AT_OTHER) and v.get(now[k], _ZERO) > 0}
    if not moving:
        return
    from app.modules.itc import engine
    total = whole(engine.balance((await engine.entries_of(session, [doc.id]))[doc.id])).total
    left = {k: _sum(v) - moving.get(k, _ZERO) for k, v in have.items()}
    rows = await _spread(session, [u for u in found if u.weight > 0], total, left, sum(moving.values(), _ZERO))
    await _write(session, doc, [*((k, now[k], -v) for k, v in moving.items()), *rows], actor)


# ------------------------------------------------------------------ goods given away or lost
async def share_of(reg, key: Key) -> Tax:
    """The GST of the document that belongs to these goods and is not a cost yet."""
    found = await units(reg.session, reg.doc)
    n = next((i for i, u in enumerate(found) if u.key == key), None)
    if n is None:
        return NONE
    tax = Tax(*(_split(head, [u.weight for u in found])[n] for head in whole(reg.balance)))
    left = tax.total - _sum((await standing(reg.session, reg.doc.id)).get(key, {}))
    if left <= 0:
        return NONE
    return (tax if left == tax.total else tax.share(left, tax.total)).lower(reg.balance.in_play)
