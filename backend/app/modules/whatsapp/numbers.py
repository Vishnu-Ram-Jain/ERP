"""Customers' WhatsApp numbers (owner decisions D6, D12, D14, D16; corrections 4 and 5).

Kept in ``customer_whatsapp_numbers`` as a history, never in the customer master. A change ends the current row and
adds a new one; nothing is overwritten or deleted (the database refuses it). The registered mobile is only ever a
labelled *suggestion*: it is not stored as a WhatsApp number until someone saves it, and it is never treated as
proof of opt-in.

Concurrency without locking the customer row (which would touch the customer master's timestamp): the screen sends
the id of the current row it showed (``expected_current_id``). Ending it is a conditional UPDATE that must hit exactly
that current row; adding a first row relies on the partial unique index (one current row per customer). Either way a
stale screen gets a 409 and nothing is saved.
"""
import datetime as dt
from typing import Literal

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.customers.models import Customer
from app.modules.whatsapp import phone
from app.modules.whatsapp.models import CustomerWhatsAppNumber as Row
from app.rbac.models import User

ENTITY = "customer_whatsapp_number"
STALE = ("The customer's WhatsApp number was changed by someone else since you opened this screen. "
         "Reload and try again. Nothing was saved.")
Action = Literal["set", "no_whatsapp", "remove"]
END_REASON = {"set": "corrected", "no_whatsapp": "no_whatsapp", "remove": "removed"}


def _can(codes: set[str], code: str) -> bool:
    return "*" in codes or code in codes


async def _customer(session: AsyncSession, customer_id: int) -> Customer:
    c = (await session.execute(select(Customer).where(Customer.id == customer_id,
                                                      Customer.is_deleted.is_(False)))).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Customer not found.")
    return c


async def current(session: AsyncSession, customer_id: int) -> Row | None:
    return (await session.execute(select(Row).where(Row.customer_id == customer_id,
                                                    Row.is_current.is_(True)))).scalar_one_or_none()


def _row_out(r: Row, set_by: str, ended_by: str, show: bool) -> dict:
    number = r.number_e164
    return {
        "id": r.id, "number": number if show else None,
        "display": (phone.display(number) if show else phone.mask(number)) if number else "",
        "no_whatsapp": r.no_whatsapp, "source": r.source, "is_current": r.is_current,
        "set_by_name": set_by, "set_at": r.set_at, "source_sale_id": r.source_sale_id,
        "ended_by_name": ended_by, "ended_at": r.ended_at, "end_reason": r.end_reason,
    }


async def read(session: AsyncSession, customer_id: int, codes: set[str]) -> dict:
    """The current number, the suggestion from the registered mobile (only when nothing is on record) and the
    history, newest first. Readers without ``customer:update`` see the numbers masked."""
    c = await _customer(session, customer_id)
    show = _can(codes, "customer:update")
    setter, ender = aliased(User), aliased(User)
    rows = (await session.execute(
        select(Row, setter.full_name, ender.full_name)
        .join(setter, setter.id == Row.set_by)
        .outerjoin(ender, ender.id == Row.ended_by)
        .where(Row.customer_id == customer_id)
        .order_by(Row.set_at.desc(), Row.id.desc()))).all()
    history = [_row_out(r, s or "", e or "", show) for r, s, e in rows]
    now = next((h for h in history if h["is_current"]), None)
    suggestion = None
    if now is None:
        number = phone.from_registered_mobile(c.mobile)
        if number:
            suggestion = {"number": number if show else None,
                          "display": phone.display(number) if show else phone.mask(number),
                          "source": "registered_mobile"}
    return {"customer_id": c.id, "customer_name": c.name, "current": now, "suggestion": suggestion,
            "history": history, "can_change": show,
            "can_record_first": not rows and _can(codes, "customer:create")}


async def change(session: AsyncSession, customer_id: int, *, action: Action, number: str | None,
                 source: str, expected_current_id: int | None, actor: int, codes: set[str],
                 source_sale_id: int | None = None, commit: bool = True) -> dict | None:
    """Set, correct, remove or mark "No WhatsApp". Holders of ``customer:update`` may always; holders of only
    ``customer:create`` may record the first entry of a customer (the creation flows), nothing after.
    ``commit=False``: part of the caller's transaction (a send that also saves the number); returns None."""
    await _customer(session, customer_id)
    if action == "set":
        number = phone.require(number, field="number")
    elif number:
        raise ValidationError("A number is given only to save a number.", details={"field": "number"})
    now = await current(session, customer_id)
    if not _can(codes, "customer:update"):
        any_row = (await session.execute(select(Row.id).where(Row.customer_id == customer_id).limit(1))).first()
        if any_row is not None:
            raise PermissionDeniedError("Changing a customer's saved WhatsApp number needs the right to edit "
                                        "customers.")
    if (now.id if now else None) != expected_current_id:
        raise ConflictError(STALE)
    if now is None and action == "remove":
        raise ConflictError("There is no WhatsApp number on record to remove.")
    if now is not None and action == "set" and not now.no_whatsapp and now.number_e164 == number:
        return await read(session, customer_id, codes) if commit else None  # the same number again: nothing to do
    if now is not None and action == "no_whatsapp" and now.no_whatsapp:
        return await read(session, customer_id, codes) if commit else None
    at = dt.datetime.now(dt.timezone.utc)
    before = None
    try:
        if now is not None:
            before = {"number": phone.mask(now.number_e164), "no_whatsapp": now.no_whatsapp, "row": now.id}
            ended = await session.execute(
                update(Row).where(Row.id == now.id, Row.is_current.is_(True))
                .values(is_current=False, ended_by=actor, ended_at=at, end_reason=END_REASON[action])
                .execution_options(synchronize_session=False))
            if ended.rowcount != 1:
                raise ConflictError(STALE)
        new = None
        if action != "remove":
            new = Row(customer_id=customer_id, number_e164=number if action == "set" else None,
                      no_whatsapp=action == "no_whatsapp", source=source, is_current=True, set_by=actor, set_at=at,
                      source_sale_id=source_sale_id, end_reason="")
            session.add(new)
        await session.flush()
        await record_audit(session, actor_user_id=actor, action=f"whatsapp_number.{action}", entity_type=ENTITY,
                           entity_id=customer_id, before=before,
                           after=None if new is None else {"number": phone.mask(new.number_e164),
                                                           "no_whatsapp": new.no_whatsapp, "source": source,
                                                           "row": new.id})
        if not commit:
            return None
        await session.commit()
    except IntegrityError:                         # a first number saved by someone else at the same moment
        await session.rollback()
        raise ConflictError(STALE) from None
    except ConflictError:
        await session.rollback()
        raise
    session.expire_all()
    return await read(session, customer_id, codes)
