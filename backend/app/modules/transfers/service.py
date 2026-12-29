"""Stock Transfer: from the request to the last piece (approved design, 2026-12-28; docs/INSTANCES_AND_BRANCHES.md).

* **Request** by the branch that wants goods, and **draft** at the branch that sends: no number, no stock change.
* **Dispatch**: the number and the challan. The goods leave the stock of the branch and are "in transit".
* **Receive**: only what is scanned or counted enters the stock of the other branch. The rest stays on the way.
* **Call back**: the goods are still on the way. Only what the sending branch then scans or weighs is its stock again.
* **Settle** what is missing: ``loss.py``.

A line's own columns say how much of it arrived, came back or was lost, and the database refuses more than was sent, so nothing is
received or lost twice. Every step writes ``StockTransferEvent`` rows with an ``Idempotency-Key``, so the same save sent twice is one.

Scales (S1): the limit is 0.1 % of the weight sent, at least 0.050 g and at most 1.000 g. Less than sent: what the scale shows is
stock, the rest stays on the way until Admin accepts it (within the limit) or writes it off. More than sent, within the limit: only
what was sent is stock, and the surplus is recorded. More than that is refused. What the scale showed is always kept.

Lock order: purchases, sale bills, product orders, the transfer, the branch, customers, metal stock, GST month, credit, numbers.
"""
import datetime as dt
import hashlib
import json
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import AppError, ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.gst import service as gst
from app.modules.instance import numbers
from app.modules.inventory import models as inv
from app.modules.inventory.models import Product
from app.modules.inventory.tagging import validate_idempotency_key
from app.modules.metal_stock import service as metal_stock
from app.modules.orders import reservations
from app.modules.orders.models import RESERVED, ProductOrder, ProductOrderPiece
from app.modules.print_settings import service as print_settings
from app.modules.purchases.models import Purchase, PurchaseItem
from app.modules.sales.models import OS_RECEIVED, OldSilverItem, Sale
from app.modules.sales.service import IdempotencyConflictError, today_rate
from app.modules.transfers import goods
from app.modules.transfers.balances import w3
from app.modules.transfers.models import (
    CALLED_BACK,
    CANCELLED,
    COMING_BACK,
    COMPLETED,
    DRAFT,
    E_CANCELLED,
    E_REQUESTED,
    IN_TRANSIT,
    METAL,
    OLD_SILVER,
    ON_THE_WAY,
    PIECE,
    RECEIVED,
    REPAIR,
    REQUESTED,
    RETURNED,
    SENT,
    SURPLUS,
    UNTAGGED,
    StockTransfer,
    StockTransferEvent,
    StockTransferLine,
)
from app.modules.transfers.schemas import ArrivedIn, ArrivedLine, DraftIn, RequestIn

ENTITY = "stock_transfer"
_ZERO = Decimal("0")
SHARE, LEAST, MOST = Decimal("0.001"), Decimal("0.050"), Decimal("1.000")
T, L, E = StockTransfer, StockTransferLine, StockTransferEvent


def allowed(sent: Decimal) -> Decimal:
    """What the scales of two branches may differ by, in grams (S1)."""
    return min(max(w3(Decimal(sent) * SHARE), LEAST), MOST)


def ref(t: T) -> str:
    return t.transfer_no or f"transfer #{t.id}"


def hash_of(what: str, transfer_id: int | None, body) -> str:
    data = {"what": what, "id": transfer_id, **(body.model_dump(mode="json") if body is not None else {})}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------ one save
STATUS_WORDS = {"in_transit": "on the way", "coming_back": "called back"}


@dataclass
class Step:
    """One save on a locked transfer: every event of it has the same number."""
    session: AsyncSession
    t: T
    actor: int
    here: int
    key: str | None
    req_hash: str
    settle: bool                                    # the person may settle differences
    event_no: int = 0
    part: int = 0

    async def event(self, kind: str, line: L | None = None, **values) -> E:
        self.part += 1
        e = E(transfer_id=self.t.id, event_no=self.event_no, part_no=self.part, line_id=None if line is None else line.id, kind=kind,
              event_date=business_today(), branch_id=self.here, idempotency_key=self.key if self.part == 1 else None,
              request_hash=self.req_hash if self.part == 1 else "", created_by=self.actor, **values)
        self.session.add(e)
        await self.session.flush()
        return e

    def line(self, line_id: int) -> L:
        ln = next((x for x in self.t.active_lines if x.id == line_id), None)
        if ln is None:
            raise ValidationError(f"Line #{line_id} is not on {ref(self.t)}.")
        return ln


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> int | None:
    row = (await session.execute(select(E.transfer_id, E.created_by, E.request_hash).where(E.idempotency_key == key))).first() or (
        await session.execute(select(T.id, T.created_by, T.request_hash).where(T.idempotency_key == key))).first()
    if row is None:
        return None
    if row[1] != actor or row[2] != req_hash:
        raise IdempotencyConflictError("This request key was already used for a different entry. Nothing was saved by this request.",
                                       details={"saved": False})
    return row[0]


async def load(session: AsyncSession, transfer_id: int) -> T:
    t = (await session.execute(select(T).where(T.id == transfer_id).execution_options(populate_existing=True))).scalar_one_or_none()
    if t is None:
        raise NotFoundError("Transfer not found")
    return t


async def _lock(session: AsyncSession, transfer_id: int) -> None:
    """The records its goods come from, then the transfer."""
    lines = (await session.execute(select(L.product_id, L.purchase_item_id, L.old_silver_item_id, L.order_id).where(
        L.transfer_id == transfer_id, L.status != CANCELLED))).all()
    items, silver, pieces = ({getattr(r, c) for r in lines} - {None} for c in ("purchase_item_id", "old_silver_item_id", "product_id"))
    purchases = (await session.execute(select(PurchaseItem.purchase_id).where(PurchaseItem.id.in_(items)).distinct())).scalars().all()
    sales = (await session.execute(select(OldSilverItem.sale_id).where(OldSilverItem.id.in_(silver)).distinct())).scalars().all()
    orders = {r.order_id for r in lines if r.order_id} | set((await session.execute(select(ProductOrderPiece.order_id).where(
        ProductOrderPiece.product_id.in_(pieces), ProductOrderPiece.status == RESERVED))).scalars())
    for model, ids in ((Purchase, purchases), (Sale, sales), (ProductOrder, orders)):
        for i in sorted(ids):
            await lock_row(session, model, i)
    await lock_row(session, T, transfer_id)


Work = Callable[[Step], Awaitable[None]]


async def step(session: AsyncSession, transfer_id: int, body, user, *, what: str, key: str | None, settle: bool, work: Work,
               states: Iterable[str], keyed: bool = True) -> int:
    """Lock, check the version and the state, do ``work``, close the transfer when nothing is left, save."""
    if keyed:
        key = validate_idempotency_key(key)
    req_hash = hash_of(what, transfer_id, body)
    try:
        if keyed and (done := await _replay(session, key, req_hash, user.id)) is not None:
            return done
        await _lock(session, transfer_id)
        if keyed and (done := await _replay(session, key, req_hash, user.id)) is not None:
            await session.rollback()
            return done
        t = await load(session, transfer_id)
        if t.version != body.version:
            raise ConflictError(f"{ref(t)} was changed by someone else meanwhile. Reload it and try again. Nothing was saved.")
        if t.status not in states:
            raise ConflictError(f"{ref(t)} is {STATUS_WORDS.get(t.status, t.status)}, so this cannot be done. Nothing was saved.")
        no = (await session.execute(select(func.coalesce(func.max(E.event_no), 0)).where(E.transfer_id == t.id))).scalar_one() + 1
        s = Step(session, t, user.id, await branches.current_id(session), key if keyed else None, req_hash, settle, no)
        before = t.status
        await work(s)
        await close(s)
        t.version += 1
        t.updated_by = user.id
        await session.flush()
        await record_audit(session, actor_user_id=user.id, action=what, entity_type=ENTITY, entity_id=t.id, before={"status": before},
                           after={"transfer": ref(t), "status": t.status, "version": t.version,
                                  **({"reason": body.reason} if getattr(body, "reason", "") else {})})
        await session.commit()
        return t.id
    except IntegrityError:
        await session.rollback()
        if keyed and (done := await _replay(session, key, req_hash, user.id)) is not None:
            return done
        raise ConflictError("These goods were changed by another save in the same moment. Reload the transfer and try again. "
                            "Nothing was saved.") from None
    except AppError:
        await session.rollback()
        raise


async def close(s: Step) -> None:
    """The state of the transfer, from its lines."""
    if s.t.status not in (*ON_THE_WAY, COMPLETED):
        return
    if all(ln.status == COMPLETED for ln in s.t.active_lines):
        s.t.status = COMPLETED
    elif s.t.status == COMPLETED:                                    # a loss was taken back: on the way again
        called = (await s.session.execute(select(E.id).where(E.transfer_id == s.t.id, E.kind == CALLED_BACK).limit(1))).first()
        s.t.status = COMING_BACK if called else IN_TRANSIT


async def other_branch(session: AsyncSession, branch_id: int, here: int, *, receives: bool) -> Branch:
    b = await session.get(Branch, branch_id)
    if b is None or b.is_deleted or branches.status(b) in (branches.PREPARED, branches.CLOSED):
        raise ValidationError("Choose a branch that is open.")
    if b.id == here:
        raise ValidationError("Choose another branch, not the one you are working in.")
    if receives and branches.status(b) == branches.PAUSED:
        raise ConflictError(f"{b.name} is paused: it takes nothing new. Nothing was saved.")
    return b


# ------------------------------------------------------------------ before the dispatch
async def _create(session: AsyncSession, body, user, key: str | None, what: str, make: Callable[[int], Awaitable[T]]) -> tuple[int, bool]:
    key = validate_idempotency_key(key)
    req_hash = hash_of(what, None, body)
    try:
        if (done := await _replay(session, key, req_hash, user.id)) is not None:
            return done, True
        here = await branches.current_id(session)
        t = await make(here)
        t.idempotency_key, t.request_hash, t.created_by, t.updated_by = key, req_hash, user.id, user.id
        t.version = 1
        session.add(t)
        await session.flush()
        if what == "request":
            await Step(session, t, user.id, here, None, "", False, 1).event(E_REQUESTED, reason=t.request_note)
        await record_audit(session, actor_user_id=user.id, action=what, entity_type=ENTITY, entity_id=t.id,
                           after={"from": t.from_branch_id, "to": t.to_branch_id, "status": t.status, "lines": len(t.lines)})
        await session.commit()
        return t.id, False
    except IntegrityError:
        await session.rollback()
        if (done := await _replay(session, key, req_hash, user.id)) is not None:
            return done, True
        raise
    except AppError:
        await session.rollback()
        raise


async def request(session: AsyncSession, body: RequestIn, user, *, key: str | None) -> tuple[int, bool]:
    async def make(here: int) -> T:
        b = await other_branch(session, body.from_branch_id, here, receives=False)
        return T(from_branch_id=b.id, to_branch_id=here, status=REQUESTED, request_note=body.note, lines=[])
    return await _create(session, body, user, key, "request", make)


async def create(session: AsyncSession, body: DraftIn, user, *, key: str | None) -> tuple[int, bool]:
    async def make(here: int) -> T:
        b = await other_branch(session, body.to_branch_id, here, receives=True)
        return T(from_branch_id=here, to_branch_id=b.id, status=DRAFT, remark=body.remark, carried_by=body.carried_by,
                 vehicle_no=body.vehicle_no, lines=await _draft_lines(session, body, here, 1))
    return await _create(session, body, user, key, "create", make)


async def _draft_lines(session: AsyncSession, body: DraftIn, here: int, first: int) -> list[L]:
    rows = await goods.describe(session, body.lines, here, await today_rate(session, business_today()))
    return [L(line_no=n, status=DRAFT, **r) for n, r in enumerate(rows, start=first)]


def _at(s: Step, branch_id: int, what: str) -> None:
    if s.here != branch_id:
        raise ConflictError(f"Only the {what} branch does this. Choose it at the top of the page. Nothing was saved.")


async def update_draft(session: AsyncSession, transfer_id: int, body, user) -> int:
    """New contents of a draft, or the answer to a request. Nothing was sent yet, so the old lines are only put aside."""
    async def work(s: Step) -> None:
        _at(s, s.t.from_branch_id, "sending")
        if s.t.request_note and body.to_branch_id != s.t.to_branch_id:
            raise ValidationError("A request is answered by sending to the branch that asked.")
        s.t.to_branch_id = (await other_branch(session, body.to_branch_id, s.here, receives=True)).id
        for ln in s.t.active_lines:
            ln.status = CANCELLED
        await session.flush()
        s.t.lines.extend(await _draft_lines(session, body, s.here, max((ln.line_no for ln in s.t.lines), default=0) + 1))
        s.t.status, s.t.remark, s.t.carried_by, s.t.vehicle_no = DRAFT, body.remark, body.carried_by, body.vehicle_no
    return await step(session, transfer_id, body, user, what="update", key=None, settle=False, work=work, states=(REQUESTED, DRAFT),
                      keyed=False)


async def cancel(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(s: Step) -> None:
        if s.t.status == DRAFT:
            _at(s, s.t.from_branch_id, "sending")
        for ln in s.t.active_lines:
            ln.status = CANCELLED
        s.t.status, s.t.cancel_reason = CANCELLED, body.reason
        await s.event(E_CANCELLED, reason=body.reason)
    return await step(session, transfer_id, body, user, what="cancel", key=key, settle=False, work=work, states=(REQUESTED, DRAFT))


# ------------------------------------------------------------------ dispatch
async def dispatch(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(s: Step) -> None:
        t, day = s.t, business_today()
        _at(s, t.from_branch_id, "sending")
        await other_branch(session, t.to_branch_id, s.here, receives=True)
        await lock_row(session, Branch, s.here, "code")
        rate = await today_rate(session, day)
        lines = t.active_lines
        rows = await goods.describe(session, [goods.of(ln) for ln in lines], s.here, rate, sending=True)
        for ln, r in zip(lines, rows):
            for column, value in r.items():
                setattr(ln, column, value)
        await session.flush()
        no = await numbers.issue(session, numbers.STOCK_TRANSFER, day, s.here)
        paper = await _challan(session, t, lines, no, day, rate)
        t.transfer_no, t.transfer_date, t.challan = no, day, paper
        t.challan_sha256 = checksum(paper)
        t.status = IN_TRANSIT
        for ln in lines:
            ln.status = IN_TRANSIT
        await session.flush()
        for ln in lines:
            await _leave(s, ln)
            await s.event(SENT, ln, pieces=ln.sent_pcs, weight=ln.sent_wt)
    return await step(session, transfer_id, body, user, what="dispatch", key=key, settle=False, work=work, states=(DRAFT,))


def checksum(paper: dict) -> str:
    return hashlib.sha256(json.dumps(paper, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


async def _challan(session: AsyncSession, t: T, lines: list[L], no: str, day: dt.date, rate: Decimal | None) -> dict:
    """The printed paper, as it will always be printed. It has no cost and no dealer."""
    reg = await gst.registration_on(session, day)

    async def side(branch_id: int) -> dict:
        b = await session.get(Branch, branch_id)
        general = (await print_settings.current(session, branch_id=branch_id))[0].general
        return {"branch": b.name, "address": general.address, "phone": b.phone, "gstin": general.gstin, "shop": general.company_name}

    owners = dict((await session.execute(select(ProductOrder.id, ProductOrder.customer_name).where(
        ProductOrder.id.in_({ln.order_id for ln in lines if ln.order_id})))).all())
    rows = [{"no": n, "kind": ln.kind, "tag": ln.tag_number, "item": ln.item_name, "ref": ln.purchase_ref, "hsn": ln.hsn_code,
             "pieces": ln.sent_pcs, "gross": f"{w3(ln.gross_wt):.3f}", "net": f"{w3(ln.net_wt):.3f}",
             "purity": None if ln.purity_pct is None else f"{ln.purity_pct.normalize():f}", "value": f"{ln.challan_value:.2f}",
             **({"owner": owners[ln.order_id]} if ln.order_id else {})} for n, ln in enumerate(lines, start=1)]
    # ``value_rule``: 2 since 2026-12-29 (goods.py); a paper without it was net weight x rate.
    return {"title": "Delivery Challan", "value_rule": 2, "number": no, "date": day.isoformat(), "from": await side(t.from_branch_id),
            "to": await side(t.to_branch_id), "registered_name": reg.legal_name if reg is not None else "",
            "rate": None if rate is None else f"{rate:.2f}", "lines": rows, "carried_by": t.carried_by, "vehicle_no": t.vehicle_no,
            "remark": t.remark,
            "totals": {"pieces": sum(ln.sent_pcs for ln in lines), "gross": f"{sum((w3(ln.gross_wt) for ln in lines), _ZERO):.3f}",
                       "net": f"{sum((w3(ln.net_wt) for ln in lines), _ZERO):.3f}",
                       "value": f"{sum((ln.challan_value for ln in lines), _ZERO):.2f}"},
            "notes": ["Goods sent to a branch of the same business. This is not a sale: no tax is charged.",
                      "The value is only declared for the transport.",
                      "Value: tagged pieces at their sale value" + (f"; other silver at ₹{rate:.2f} per gram of pure silver, plus its making charge" if rate else "")
                      + "; goods without a weight at the stated value.",
                      *(["Goods marked with a customer's name are the property of that customer, sent for repair."] if owners else [])]}


# ------------------------------------------------------------------ the goods themselves
async def _change(s: Step, model, row_id: int, what: str, old: dict, new: dict) -> None:
    """Compare and set: the goods must still be as this step expects them."""
    done = await s.session.execute(update(model).where(model.id == row_id, *(getattr(model, c) == v for c, v in old.items())).values(**new)
                                   .execution_options(synchronize_session="fetch"))
    if done.rowcount != 1:
        raise ConflictError(f"{what} was changed by another save in the same moment. Reload the transfer and try again. "
                            "Nothing was saved.")


async def move_piece(s: Step, ln: L, frm: str, to: str, *, branch_id: int | None = None) -> None:
    t = s.t
    await _change(s, Product, ln.product_id, ln.tag_number, {"status": frm, "is_deleted": False},
                  {"status": to, "updated_by": s.actor, **({"branch_id": branch_id} if branch_id else {})})
    await record_audit(s.session, actor_user_id=s.actor, action="transfer", entity_type="product", entity_id=ln.product_id,
                       before={"status": frm}, after={"status": to, "transfer": ref(t), **({"branch_id": branch_id} if branch_id else {})})


async def move_silver(s: Step, ln: L, frm: str, to: str, *, branch_id: int | None = None) -> None:
    await _change(s, OldSilverItem, ln.old_silver_item_id, f"{ln.item_name} of {ln.purchase_ref}", {"status": frm},
                  {"status": to, **({"branch_id": branch_id} if branch_id else {})})


async def move_repair(s: Step, ln: L, frm: int | None, to: int | None, kind: str) -> None:
    """Who holds the customer's item. Its order says so in its history."""
    order = await reservations.load(s.session, ln.order_id)
    if order.item_branch_id != frm:
        raise ConflictError(f"The item of {order.order_no} is not where this transfer expects it. Nothing was saved.")
    order.item_branch_id = to
    names = await branches.names(s.session)
    await reservations.add_event(s.session, order, kind, s.actor, details={
        "transfer": ref(s.t), **({"branch": names.get(to, "")} if to else {"to": names.get(s.t.to_branch_id, "")})})


async def _leave(s: Step, ln: L) -> None:
    if ln.kind == PIECE:
        await move_piece(s, ln, inv.IN_STOCK, inv.IN_TRANSIT)
    elif ln.kind == OLD_SILVER:
        await move_silver(s, ln, OS_RECEIVED, inv.IN_TRANSIT)
    elif ln.kind == REPAIR:
        await move_repair(s, ln, s.here, None, "item_sent")
    elif ln.kind == METAL:
        await metal_stock.transfer(s.session, s.here, -ln.sent_wt, transfer_id=s.t.id, reference=ref(s.t), actor=s.actor)


async def _arrive(s: Step, ln: L, weight: Decimal) -> None:
    """Into the stock of the branch this step is done in."""
    if ln.kind == PIECE:
        await move_piece(s, ln, inv.IN_TRANSIT, inv.IN_STOCK, branch_id=s.here)
    elif ln.kind == OLD_SILVER:
        await move_silver(s, ln, inv.IN_TRANSIT, OS_RECEIVED, branch_id=s.here)
    elif ln.kind == REPAIR:
        await move_repair(s, ln, None, s.here, "item_arrived")
    elif ln.kind == METAL and weight > 0:
        await metal_stock.transfer(s.session, s.here, weight, transfer_id=s.t.id, reference=ref(s.t), actor=s.actor)


# ------------------------------------------------------------------ arrival
def counted(ln: L, x: ArrivedLine) -> tuple[int, Decimal, Decimal]:
    """(pieces, grams that become stock, surplus) of one line, or the reason why not."""
    name = f"{ln.item_name}{' ' + ln.tag_number if ln.tag_number else ''}"
    left_pcs, left_wt, limit = ln.left_pcs, ln.left_wt, allowed(ln.sent_wt)
    if not left_pcs and not left_wt:
        raise ConflictError(f"{name}: nothing of it is on the way any more. Nothing was saved.")
    if ln.kind not in (UNTAGGED, METAL):                              # whole or not at all
        if x.weight is not None and ln.sent_wt and abs(x.weight - ln.sent_wt) > limit:
            raise ConflictError(f"{name} weighs {x.weight:.3f} g, but {ln.sent_wt:.3f} g was sent. That is more than the scales may differ "
                                f"({limit:.3f} g). Leave it on the way and ask the other branch. Nothing was saved.")
        return left_pcs, left_wt, _ZERO
    if x.pieces > left_pcs:
        raise ConflictError(f"{name}: {x.pieces} pieces were counted, but only {left_pcs} are on the way. The sending branch must call the "
                            "goods back and send them again with the right number. Nothing was saved.")
    if not ln.sent_wt:                                                # bought by the piece: no weight in the ERP
        if x.weight:
            raise ValidationError(f"{name} has no weight in the ERP: enter only the pieces.")
        if not x.pieces:
            raise ValidationError(f"{name}: enter how many pieces were counted.")
        return x.pieces, _ZERO, _ZERO
    if not x.weight:
        raise ValidationError(f"{name}: enter what the scale shows.")
    if ln.kind == UNTAGGED and left_pcs and not x.pieces:
        raise ValidationError(f"{name}: enter how many pieces were counted.")
    more = x.weight - left_wt
    if more > limit:
        raise ConflictError(f"{name}: the scale shows {x.weight:.3f} g, but only {left_wt:.3f} g is on the way. That is more than the scales "
                            f"may differ ({limit:.3f} g). The sending branch must call the goods back and send them again. Nothing was saved.")
    if ln.kind == UNTAGGED and x.pieces < left_pcs and more >= 0:
        raise ValidationError(f"{name}: {left_pcs - x.pieces} pieces would stay on the way without any weight. Weigh again.")
    return x.pieces, min(x.weight, left_wt), max(more, _ZERO)


async def arrive(session: AsyncSession, transfer_id: int, body: ArrivedIn, user, *, key: str | None, settle: bool, back: bool) -> int:
    """``back``: at the sending branch, normally after it called the goods back. Otherwise at the receiving branch."""
    async def work(s: Step) -> None:
        t = s.t
        _at(s, t.from_branch_id if back else t.to_branch_id, "sending" if back else "receiving")
        if back != (t.status == COMING_BACK) and not s.settle:
            raise PermissionDeniedError(
                "Call the goods back first. Goods that are found without it are taken in by a person who may settle differences." if back
                else f"{ref(t)} was called back. A person who may settle differences can still receive it. Nothing was saved.")
        if len({x.line_id for x in body.lines}) != len(body.lines):
            raise ValidationError("A line was entered twice.")
        for x in body.lines:
            ln = s.line(x.line_id)
            pieces, grams, surplus = counted(ln, x)
            await _arrive(s, ln, grams)
            ln.add("returned" if back else "received", pieces, grams)
            await session.flush()
            await s.event(RETURNED if back else RECEIVED, ln, pieces=pieces, weight=grams, measured_wt=x.weight)
            if surplus:
                await s.event(SURPLUS, ln, weight=surplus, measured_wt=x.weight,
                              reason=f"The scale showed {surplus:.3f} g more than was on the way; it is not stock.")
    return await step(session, transfer_id, body, user, what="return" if back else "receive", key=key, settle=settle, work=work,
                      states=ON_THE_WAY)


async def call_back(session: AsyncSession, transfer_id: int, body, user, *, key: str | None) -> int:
    async def work(s: Step) -> None:
        _at(s, s.t.from_branch_id, "sending")
        s.t.status = COMING_BACK
        await s.event(CALLED_BACK, reason=body.reason)
    return await step(session, transfer_id, body, user, what="call_back", key=key, settle=False, work=work, states=(IN_TRANSIT,))


def of_branches(ids: Iterable[int]):
    """The transfers from or to one of the branches."""
    ids = list(ids)
    return or_(T.from_branch_id.in_(ids), T.to_branch_id.in_(ids))
