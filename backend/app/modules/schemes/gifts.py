"""Gifts given with a sale bill or a Savings Scheme chit (GST Phase 1B, section 3.11): one record and one register.

A gift is not a sale: no bill, no invoice line, no customer balance. A tagged piece leaves stock in the same save
(in_stock -> gifted) and its Purchase Value is kept on the gift: that is the "Gifts given" cost of the Profit & Loss, once.
An article bought to be given away has no stock count; its cost is the expense it was bought with, so it is only shown.

Lock order as everywhere: the piece's purchase -> the bill (or chit) -> the piece (compare-and-set).
"""
import datetime as dt
import hashlib
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import Money, money
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.employees.models import Employee
from app.modules.gst import service as gst
from app.modules.gst.dealer_models import GiftItem
from app.modules.hsn_codes import service as hsn_codes
from app.modules.inventory import service as inventory
from app.modules.inventory.models import Product
from app.modules.itc import cost as gst_cost
from app.modules.itc import gifts as gift_gst
from app.modules.orders import reservations
from app.modules.purchases.models import Purchase
from app.modules.sales import service as sales
from app.modules.sales.models import ACTIVE, EV_EDIT, Sale, SaleEvent
from app.modules.branches import service as branches
from app.modules.schemes.models import GIFT_CANCELLED, GIFT_ISSUED, SchemeGiftIssue
from app.modules.schemes.schemas import GiftIn, ReasonIn
from app.rbac.models import User

_ZERO = Decimal("0")


# ------------------------------------------------------------------ the gift items the shop buys
class GiftItemIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    hsn_code: str = Field(pattern=r"^[0-9]{4}([0-9]{2}){0,2}$")
    gst_rate: Decimal = Field(ge=0, le=100, max_digits=6, decimal_places=3)
    usual_cost: Money | None = Field(default=None, ge=0)
    is_active: bool = True

    @field_validator("hsn_code", mode="before")
    @classmethod
    def _code(cls, v):
        return v.replace(" ", "") if isinstance(v, str) else v


class GiftItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    hsn_code: str
    gst_rate: Decimal
    usual_cost: Decimal | None = None                 # holders of the cost permission only
    is_active: bool


async def items(session: AsyncSession, user: User, *, active_only: bool = False) -> list[GiftItemOut]:
    stmt = select(GiftItem).order_by(func.lower(GiftItem.name))
    out = [GiftItemOut.model_validate(g) for g in (await session.execute(
        stmt.where(GiftItem.is_active.is_(True)) if active_only else stmt)).scalars()]
    if not sales.can_view_cost(user):
        for g in out:
            g.usual_cost = None
    return out


async def save_item(session: AsyncSession, body: GiftItemIn, actor: int, item_id: int | None = None) -> None:
    """Gifts already given keep the name, code, rate and cost they were recorded with."""
    row = GiftItem(created_by=actor) if item_id is None else await session.get(GiftItem, item_id)
    if row is None:
        raise NotFoundError("Gift item not found")
    before = gst.values(row) if item_id is not None else None
    for f, v in body.model_dump().items():
        setattr(row, f, v)
    row.updated_by = actor
    session.add(row)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise ConflictError(f"There is already a gift item called {body.name}.",
                            details={"field_errors": {"name": "already used"}}) from None
    await record_audit(session, actor_user_id=actor, action="create" if before is None else "update", entity_type="gift_item",
                       entity_id=row.id, before=before, after=gst.values(row))
    await session.commit()


# ------------------------------------------------------------------ what is given
async def lock_source_of(session: AsyncSession, tag: str) -> None:
    """The purchase of a tagged gift, before its bill or chit."""
    pid = (await session.execute(select(Product.id).where(func.upper(Product.tag_number) == tag.upper()))).scalar_one_or_none()
    for purchase_id in await sales._purchase_ids(session, [pid]) if pid else []:
        await lock_row(session, Purchase, purchase_id, "updated_at")


async def build(session: AsyncSession, body: GiftIn, *, day: dt.date, employee: Employee | None, actor: User,
                errors: dict[str, str], **source) -> SchemeGiftIssue:
    """A checked gift record, with what it is and cost on that day. Raises when something is wrong; a tagged piece
    leaves stock here."""
    g = SchemeGiftIssue(item=body.item, quantity=body.quantity, issue_date=day, status=GIFT_ISSUED,
                        employee_id=employee.id if employee else None, employee_name=employee.name if employee else "",
                        remarks=body.remarks, created_by=actor.id, **source)
    piece = None
    if body.tag_number:
        piece = (await session.execute(select(Product).where(func.upper(Product.tag_number) == body.tag_number.upper())
                                       .execution_options(populate_existing=True))).unique().scalar_one_or_none()
        if reason := await sales.not_sellable_reason(session, piece, body.tag_number):
            errors["tag_number"] = reason.replace("cannot be sold", "cannot be given")
        if body.quantity != 1:
            errors["quantity"] = "A tagged piece is given one at a time."
    elif body.gift_item_id is not None:
        item = await session.get(GiftItem, body.gift_item_id)
        if item is None or not item.is_active:
            errors["gift_item_id"] = "Choose a gift item that is in use."
        else:
            cost = body.unit_cost if body.unit_cost is not None and sales.can_view_cost(actor) else item.usual_cost
            g.gift_item_id, g.item, g.hsn_code, g.gst_rate = item.id, item.name, item.hsn_code, item.gst_rate
            if cost is not None:
                g.unit_cost = money(cost)
                g.gst_amount = money(g.unit_cost * body.quantity * item.gst_rate / 100)
    elif not body.item:
        errors["item"] = "Choose a gift item, scan a tag, or describe the gift."
    raise_field_errors(errors, "Cannot record this gift: ")
    if piece is not None:
        value = piece.purchase_value
        g.product_id, g.item = piece.id, f"{piece.name or 'Silver article'} ({piece.tag_number})"[:120]
        g.hsn_code = (await hsn_codes.for_pieces(session, [piece]))[piece.id]
        g.unit_cost = money(value) if value is not None and value > 0 else None        # unknown stays unknown
        g.gst_cost = piece.gst_cost
    session.add(g)
    await session.flush()
    if piece is not None:
        await _move(session, piece.id, piece.tag_number, inventory.STATUS_IN_STOCK, inventory.STATUS_GIFTED, actor.id, g.id)
        await gift_gst.given(session, g, piece, actor.id)
    return g


async def _move(session: AsyncSession, product_id: int, tag: str, frm: str, to: str, actor: int, gift_id: int) -> None:
    res = await session.execute(
        update(Product).where(Product.id == product_id, Product.status == frm, Product.is_deleted.is_(False),
                              Product.gst_cost == select(SchemeGiftIssue.gst_cost).where(SchemeGiftIssue.id == gift_id).scalar_subquery())
        .values(status=to, updated_by=actor).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        raise ConflictError(f"{tag} changed while the gift was being saved. Nothing was saved: reload and try again.")
    if to == inventory.STATUS_GIFTED:
        await reservations.refuse_reserved(session, [product_id])
    await record_audit(session, actor_user_id=actor, action="gifted" if to == inventory.STATUS_GIFTED else "gift_returned",
                       entity_type="product", entity_id=product_id, before={"status": frm},
                       after={"status": to, "tag": tag, "gift_id": gift_id})


async def withdraw(session: AsyncSession, g: SchemeGiftIssue, reason: str, actor: int) -> None:
    """The gift was not given, or came back: the record stays as cancelled, a tagged piece is in stock again."""
    if g.status != GIFT_ISSUED:
        raise ConflictError("This gift issue is already cancelled.")
    if g.product_id is not None:
        await gift_gst.back(session, g, reason, actor)
    g.status, g.cancel_reason, g.cancelled_by = GIFT_CANCELLED, reason, actor
    g.cancelled_at = dt.datetime.now(dt.timezone.utc)
    await session.flush()
    if g.product_id is not None:
        tag = (await session.execute(select(Product.tag_number).where(Product.id == g.product_id))).scalar_one()
        await _move(session, g.product_id, tag, inventory.STATUS_GIFTED, inventory.STATUS_IN_STOCK, actor, g.id)
        await gst_cost.gift_back(session, g, actor)


def summary(g: SchemeGiftIssue) -> dict:
    """For the history of the bill or chit. No cost: everyone who sees the bill sees its history."""
    return {"id": g.id, "item": g.item, "quantity": g.quantity, "issue_date": g.issue_date.isoformat()}


# ------------------------------------------------------------------ gifts with a sale bill
def _hash(what: str, body) -> str:
    return hashlib.sha256(f"{what}:{sales.request_hash(body)}".encode()).hexdigest()


async def _replay(session: AsyncSession, key: str, req_hash: str, actor: int) -> bool:
    ev = (await session.execute(select(SaleEvent).where(SaleEvent.idempotency_key == key))).scalar_one_or_none()
    if ev is None:
        return False
    if ev.created_by != actor or ev.request_hash != req_hash or not (ev.details or {}).get("gift"):
        raise sales.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return True


async def _event(session: AsyncSession, sale: Sale, g: SchemeGiftIssue, action: str, actor: int, key: str, req_hash: str,
                 reason: str = "") -> None:
    """The bill's history carries the request key, so a repeated request records nothing twice. It is not a revision of
    the invoice (``sales.models.is_revision``)."""
    no = int((await session.execute(select(func.coalesce(func.max(SaleEvent.event_no), 0))
                                    .where(SaleEvent.sale_id == sale.id))).scalar_one()) + 1
    session.add(SaleEvent(sale_id=sale.id, event_no=no, kind=EV_EDIT, event_date=business_today(), idempotency_key=key,
                          request_hash=req_hash, reason=reason, details={"gift": {"action": action, **summary(g)}},
                          created_by=actor))
    await session.flush()
    await record_audit(session, actor_user_id=actor, action=f"gift_{action}", entity_type=sales.ENTITY, entity_id=sale.id,
                       after={"bill_no": sale.bill_no, **summary(g), **({"reason": reason} if reason else {})})


async def give(session: AsyncSession, sale_id: int, body: GiftIn, actor: User, *, key: str | None) -> None:
    key, req_hash = sales.check_key(key), _hash(f"gift:{sale_id}", body)
    if await _replay(session, key, req_hash, actor.id):
        return
    await sales.load(session, sale_id)
    if body.tag_number:
        await lock_source_of(session, body.tag_number)
    await lock_row(session, Sale, sale_id)
    if await _replay(session, key, req_hash, actor.id):
        await session.rollback()
        await session.refresh(actor)
        return
    sale = await sales.load(session, sale_id)
    if sale.status != ACTIVE:
        raise ConflictError(f"Bill {sale.bill_no} is cancelled; no gift can be recorded with it.")
    today = business_today()
    day, errors = body.issue_date or today, {}
    if day > today:
        errors["issue_date"] = "The gift date cannot be after today."
    elif day < sale.bill_date:
        errors["issue_date"] = "The gift date cannot be before the bill."
    employee = None
    if body.employee_id is not None:
        employee = await session.get(Employee, body.employee_id)
        if employee is None or employee.is_deleted or not employee.is_active:
            errors["employee_id"] = "Choose an active employee."
    g = await build(session, body, day=day, employee=employee, actor=actor, errors=errors, sale_id=sale.id,
                    recipient_name=(sale.party_name or "")[:200])
    await _event(session, sale, g, "issued", actor.id, key, req_hash)
    await session.commit()


async def take_back(session: AsyncSession, sale_id: int, gift_id: int, reason: str, actor: User, *, key: str | None) -> None:
    key, req_hash = sales.check_key(key), _hash(f"gift_cancel:{gift_id}", ReasonIn(reason=reason))
    if await _replay(session, key, req_hash, actor.id):
        return
    g = await session.get(SchemeGiftIssue, gift_id)
    if g is None or g.sale_id != sale_id:
        raise NotFoundError("Gift not found on this bill")
    if g.product_id is not None:
        for purchase_id in await sales._purchase_ids(session, [g.product_id]):
            await lock_row(session, Purchase, purchase_id, "updated_at")
    await lock_row(session, Sale, sale_id)
    if await _replay(session, key, req_hash, actor.id):
        await session.rollback()
        await session.refresh(actor)
        return
    await session.refresh(g)
    await withdraw(session, g, reason, actor.id)                     # also on a cancelled bill: the article came back
    await _event(session, await sales.load(session, sale_id), g, "cancelled", actor.id, key, req_hash, reason)
    await session.commit()


class SaleGiftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    item: str
    quantity: int
    issue_date: dt.date
    hsn_code: str
    recipient_name: str
    employee_name: str
    remarks: str
    status: str
    cancel_reason: str
    tagged: bool = False
    unit_cost: Decimal | None = None                  # holders of the cost permission only, like the GST in it
    gst_cost: Decimal | None = None


async def of_sale(session: AsyncSession, sale_id: int, user: User) -> list[SaleGiftOut]:
    await sales.load(session, sale_id)
    cost, out = sales.can_view_cost(user), []
    for g in (await session.execute(select(SchemeGiftIssue).where(SchemeGiftIssue.sale_id == sale_id)
                                    .order_by(SchemeGiftIssue.id))).scalars():
        o = SaleGiftOut.model_validate(g)
        o.tagged = g.product_id is not None
        o.unit_cost, o.gst_cost = (g.unit_cost, g.gst_cost) if cost else (None, None)
        out.append(o)
    return out


# ------------------------------------------------------------------ Profit & Loss
async def pl_lines(session: AsyncSession, date_from: dt.date, date_to: dt.date) -> tuple[Decimal, dict[str, Decimal], list[str]]:
    """(cost with the GST that was in it, cost by month, gifts whose cost is not known) of the tagged pieces given away in
    the period. The GST of the gift itself follows from ``itc.cost``."""
    G = SchemeGiftIssue
    total, by_month, unknown = _ZERO, {}, []
    for day, item, cost in (await session.execute(
            select(G.issue_date, G.item, G.unit_cost + G.gst_cost).where(await branches.shown(session, G.branch_id), G.product_id.is_not(None), G.status == GIFT_ISSUED,
                                                            G.issue_date >= date_from, G.issue_date <= date_to)
            .order_by(G.issue_date, G.id))).all():
        if cost is None:
            unknown.append(item)
            continue
        total += cost
        month = day.strftime("%Y-%m")
        by_month[month] = by_month.get(month, _ZERO) + cost
    return money(total), by_month, unknown
