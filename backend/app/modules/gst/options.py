"""The settings of the GST register (GST Phase 1B; switches without dates, owner 2026-12-27): the register, silver as two
sales, reverse charge and its cases, the daily cash limit, the small amounts and the figures of the law. The table starts
empty, so nothing is on until somebody saves it. A change applies at once.

The register is the switch of the whole tax document layer. Before it is first switched on (``register_start``), every
screen works exactly as before and no tax document exists; none is ever made for an earlier bill. Only the Admin switches it
off again. Then new bills and silver get no document, but the months stay: what is missing is listed (``missed_invoices``),
the rules of months and dates still apply, and everything issued before is corrected as usual.
"""
import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.gst import service
from app.modules.gst.document_models import (
    CASH_LIMIT,
    LATE_FEE_CAP,
    LATE_FEE_CAP_MEDIUM,
    LATE_FEE_CAP_NIL,
    LATE_FEE_CAP_SMALL,
    LATE_FEE_DAY,
    LATE_FEE_KEYS,
    LATE_FEE_NIL_DAY,
    LATE_INTEREST,
    MATCH_TOLERANCE,
    METAL_TWO_SUPPLY,
    RCM_CASES,
    REGISTER,
    REVERSAL_INTEREST,
    REVERSE_CHARGE,
    TURNOVER_BAND,
    GstOption,
)
from app.rbac.models import User

ON, OFF = "on", "off"
STOPPED = "off@"                               # the register, switched off after it ran; the day it first started follows
# Settings of earlier versions that no longer exist (owner 2026-12-27). Saved rows stay in the table and mean nothing.
RETIRED = ("job_work", "metal_invoice_hsn", "interest_method", "note_table")
_DAY = dt.timedelta(days=1)
_LISTED = 200
# The law, used for a late GSTR-3B and for credit given back after 180 days until the shop saves another value (owner
# 2026-12-27). Fees are the central and an equal State fee together: section 47, Notifications 76/2018 (a day) and 19/2021 (highest fee, from June 2021). Interest: section 50.
# The turnover group has no such value: it is never assumed.
LEGAL = {LATE_FEE_DAY: Decimal(50), LATE_FEE_NIL_DAY: Decimal(20), LATE_FEE_CAP_NIL: Decimal(500), LATE_FEE_CAP_SMALL: Decimal(2000),
         LATE_FEE_CAP_MEDIUM: Decimal(5000), LATE_FEE_CAP: Decimal(10000), LATE_INTEREST: Decimal(18),
         REVERSAL_INTEREST: Decimal(18)}
BANDS = {"small": "up to ₹1.5 crore", "medium": "above ₹1.5 crore, up to ₹5 crore", "large": "above ₹5 crore"}


async def rows(session: AsyncSession) -> list[GstOption]:
    return list((await session.execute(select(GstOption).where(GstOption.option_key.not_in(RETIRED))
                                       .order_by(GstOption.option_key, GstOption.valid_from.desc())
                                       .execution_options(populate_existing=True))).scalars())


async def value_on(session: AsyncSession, key: str, day: dt.date) -> str | None:
    """The option's value on ``day``; None when none applies."""
    return (await session.execute(select(GstOption.value).where(
        GstOption.option_key == key, *service.within(GstOption, day)))).scalar_one_or_none()


async def late_value(session: AsyncSession, key: str, day: dt.date) -> Decimal:
    """A fee or rate of the law on ``day``: the saved one, otherwise the legal one."""
    saved = await value_on(session, key, day)
    return LEGAL[key] if saved is None else Decimal(saved)


async def turnover_band(session: AsyncSession, year: str, day: dt.date) -> str | None:
    """The turnover group of the financial year ``year`` ("2526") as it was known on ``day``; None when nobody entered it. The
    group of one year never stands in for another."""
    v = (await session.execute(select(GstOption.value).where(
        GstOption.option_key == TURNOVER_BAND, GstOption.valid_from <= day, GstOption.value.startswith(f"{year}@", autoescape=True))
        .order_by(GstOption.valid_from.desc()).limit(1))).scalar_one_or_none()
    return v and v.split("@")[1]


async def is_on(session: AsyncSession, key: str, day: dt.date) -> bool:
    return await value_on(session, key, day) == ON


async def register_start(session: AsyncSession) -> dt.date | None:
    """The first day of the GST register, also when it is still to come or the register was switched off since."""
    days = [r.valid_from if r.value == ON else dt.date.fromisoformat(r.value.removeprefix(STOPPED)) for r in (await session.execute(
        select(GstOption.value, GstOption.valid_from).where(GstOption.option_key == REGISTER))).all()
        if r.value == ON or r.value.startswith(STOPPED)]
    return min(days, default=None)


async def register_months(session: AsyncSession, today: dt.date | None = None) -> list[str]:
    """Every month from the register's start to today, oldest first; none before the start."""
    today = today or business_today()
    start = await register_start(session)
    out = []
    while start is not None and start <= today:
        out.append(f"{start:%Y-%m}")
        start = (start.replace(day=1) + dt.timedelta(days=32)).replace(day=1)
    return out


async def check_month(session: AsyncSession, period: str) -> None:
    if period not in await register_months(session):
        raise NotFoundError("This month is not in the GST register.")


async def register_active(session: AsyncSession, day: dt.date) -> bool:
    """``day`` belongs to the register: its first day has come. Also true while it is switched off."""
    start = await register_start(session)
    return start is not None and start <= day


async def register_on(session: AsyncSession) -> bool:
    """New bills, silver and purchases get their documents at this moment."""
    return await is_on(session, REGISTER, business_today())


async def reverse_charge_on(session: AsyncSession, day: dt.date) -> bool:
    """A new purchase or bill under reverse charge may be entered: its Self-Invoice needs the register."""
    return await is_on(session, REVERSE_CHARGE, day) and await register_on(session)


async def cash_limit(session: AsyncSession, day: dt.date) -> Decimal | None:
    """The most cash paid out for old silver to one party in a day; None = no limit is set."""
    v = await value_on(session, CASH_LIMIT, day)
    return None if v in (None, OFF) else Decimal(v)


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


async def _check(session: AsyncSession, key: str, value: str, start: dt.date) -> str:
    """The value as it is stored, or a refusal."""
    if key == CASH_LIMIT:
        if value == OFF:
            return value
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("-1")
        if not amount.is_finite() or amount <= 0 or amount != amount.quantize(Decimal("0.01")):
            _refuse("value", "Enter an amount above 0, or switch the limit off.")
        return f"{amount:f}"
    if key == MATCH_TOLERANCE:
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("-1")
        if not amount.is_finite() or not 0 <= amount <= 100 or amount != amount.quantize(Decimal("0.01")):
            _refuse("value", "Enter an amount from 0 to 100 rupees.")
        return f"{amount:f}"
    if key == TURNOVER_BAND:
        found = re.fullmatch(r"([0-9]{2})([0-9]{2})@(small|medium|large)", value)
        if found is None or (int(found[1]) + 1) % 100 != int(found[2]):
            _refuse("value", "Choose the financial year and its turnover group.")
        if start <= dt.date(2000 + int(found[2]), 3, 31):
            _refuse("value", f"The turnover of 20{found[1]}-{found[2]} is known only after that year has ended.")
        return value
    if key in LATE_FEE_KEYS:
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("-1")
        if not amount.is_finite() or not 0 <= amount <= 100000 or amount != amount.quantize(Decimal("0.01")):
            _refuse("value", "Enter the amount in rupees, central and state fee together.")
        return f"{amount:f}"
    if key in (REVERSAL_INTEREST, LATE_INTEREST):
        try:
            percent = Decimal(value)
        except InvalidOperation:
            percent = Decimal("-1")
        if not percent.is_finite() or not 0 < percent <= 100 or percent != percent.quantize(Decimal("0.01")):
            _refuse("value", "Enter the yearly interest rate in percent, above 0.")
        return f"{percent:f}"
    if key in RCM_CASES and value != OFF:
        found = re.fullmatch(r"([0-9]{4,8})@([0-9]{1,3}(?:\.[0-9]{1,3})?)", value)
        if found is None or not 0 < Decimal(found[2]) <= 100:
            _refuse("value", "Enter the service code (4 to 8 digits) and the GST rate, or switch the case off.")
        return value
    if value not in (ON, OFF):
        _refuse("value", "Choose on or off.")
    if key == REGISTER and value == ON:
        reg = await service.registration_on(session, start)
        if reg is None or reg.status != "active":
            _refuse("value", "The shop has no active GST registration today. Enter it first (Settings → GST → Registration).")
    return value


async def _delete(session: AsyncSession, row: GstOption, reason: str, actor: int) -> None:
    """A value that never applied, replaced before its day."""
    await record_audit(session, actor_user_id=actor, action="delete", entity_type="gst_option", entity_id=row.id,
                       before=service.values(row), after={"reason": reason})
    await session.delete(row)
    await session.flush()


async def set_option(session: AsyncSession, key: str, value: str, reason: str, user: User, start: dt.date | None = None) -> None:
    """A new value, from this moment. Only an amount or rate of the law may start on a later day (``start``). The value in
    force until then ends the day before; one of the same day is replaced, and the audit log keeps every step with its
    user and time. A value whose day has not come yet is replaced too."""
    if start is not None and key not in LEGAL:
        _refuse("valid_from", "This setting changes at once. It has no date.")
    await service.lock_branch(session)
    today, actor = business_today(), user.id
    day = start or today
    if day < today:
        _refuse("valid_from", "A new amount cannot start in the past.")
    if key == REGISTER and not user.is_superuser:
        raise PermissionDeniedError("Only the Admin switches the GST register on or off.")
    every = [r for r in await rows(session) if r.option_key == key]                      # newest first
    coming = every.pop(0) if every and every[0].valid_from > today else None
    now = every[0] if every else None
    value = await _check(session, key, value.strip().lower(), day)
    if key == REGISTER and value == OFF:
        if now is not None and now.value == ON:
            value = f"{STOPPED}{await register_start(session)}"                         # the months it has run stay in it
        elif coming is None:
            raise ConflictError("The GST register is off already.")
    if now is not None and now.value == value and coming is None:
        raise ConflictError("This is the value already. Nothing was changed.")
    if now is not None and key == TURNOVER_BAND and now.valid_from == day and now.value[:4] != value[:4]:
        raise ConflictError("The turnover group of another year was entered today. Enter this one tomorrow.")
    if now is not None and now.valid_from == day:
        row, before = now, service.values(now)
        if coming is not None:
            await _delete(session, coming, reason, actor)
    else:
        if now is not None:
            ended_before = service.values(now)
            now.valid_to, now.updated_by = day - _DAY, actor
            await session.flush()
            if ended_before["valid_to"] != str(now.valid_to):
                await record_audit(session, actor_user_id=actor, action="update", entity_type="gst_option", entity_id=now.id,
                                   before=ended_before, after=service.values(now))
        row, before = (coming, service.values(coming)) if coming is not None else (GstOption(option_key=key, created_by=actor), None)
    row.value, row.valid_from, row.valid_to, row.reason, row.updated_by = value, day, None, reason, actor
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create" if before is None else "update",
                       entity_type="gst_option", entity_id=row.id, before=before, after=service.values(row))
    await session.commit()


class OptionChange(BaseModel):
    option_key: str
    before: str | None
    value: str | None                          # None: a value that never applied was removed
    valid_from: dt.date | None
    reason: str
    by: str
    at: dt.datetime


async def history(session: AsyncSession) -> list[OptionChange]:
    """Who changed which setting, and when; newest first."""
    L = AuditLog
    out = []
    for a, name in (await session.execute(
            select(L, func.coalesce(func.nullif(User.full_name, ""), User.username)).outerjoin(User, User.id == L.actor_user_id)
            .where(L.entity_type == "gst_option").order_by(L.id.desc()).limit(_LISTED))).all():
        old, new = a.before or {}, a.after or {}
        if a.action == "update" and (old.get("value"), old.get("valid_from")) == (new.get("value"), new.get("valid_from")):
            continue                               # only the end of the value before
        key = new.get("option_key") or old.get("option_key") or ""
        if key in RETIRED:
            continue
        out.append(OptionChange(option_key=key, before=old.get("value"), value=new.get("value"), valid_from=new.get("valid_from"),
                                reason=new.get("reason") or "", by=name or "", at=a.created_at))
    return out
