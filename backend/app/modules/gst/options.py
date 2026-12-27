"""GST options with a start date (GST Phase 1B): the register, silver as two sales, reverse charge, job work, the daily
cash limit and the code of Metal Invoices. The table starts empty, so nothing is on until the Admin saves an option.

The register start date is the switch of the whole tax document layer. Before it, every screen works exactly as before
and no tax document exists; none is ever made for an earlier bill. Once it has started it cannot be moved or stopped.
"""
import datetime as dt
import re
from decimal import Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import service
from app.modules.gst.document_models import (
    CASH_LIMIT,
    INTEREST_METHOD,
    JOB_WORK,
    LATE_FEE_CAP,
    LATE_FEE_CAP_MEDIUM,
    LATE_FEE_CAP_NIL,
    LATE_FEE_CAP_SMALL,
    LATE_FEE_DAY,
    LATE_FEE_KEYS,
    LATE_FEE_NIL_DAY,
    LATE_INTEREST,
    METAL_INVOICE_HSN,
    MATCH_TOLERANCE,
    METAL_TWO_SUPPLY,
    NOTE_TABLE,
    RCM_CASES,
    REGISTER,
    REVERSAL_INTEREST,
    REVERSE_CHARGE,
    TURNOVER_BAND,
    GstOption,
)

ON, OFF = "on", "off"
_FROM_MONTH_START = (REGISTER, METAL_TWO_SUPPLY)
_DAY = dt.timedelta(days=1)
# The law, used for a late GSTR-3B until the shop saves another value (owner 2026-12-27). Fees are the central and an equal
# State fee together: section 47, Notifications 76/2018 (a day) and 19/2021 (highest fee, from June 2021). Interest: section 50(1).
# The turnover group has no such value: it is never assumed.
LEGAL = {LATE_FEE_DAY: Decimal(50), LATE_FEE_NIL_DAY: Decimal(20), LATE_FEE_CAP_NIL: Decimal(500), LATE_FEE_CAP_SMALL: Decimal(2000),
         LATE_FEE_CAP_MEDIUM: Decimal(5000), LATE_FEE_CAP: Decimal(10000), LATE_INTEREST: Decimal(18)}
BANDS = {"small": "up to ₹1.5 crore", "medium": "above ₹1.5 crore, up to ₹5 crore", "large": "above ₹5 crore"}


async def rows(session: AsyncSession) -> list[GstOption]:
    return list((await session.execute(select(GstOption).order_by(GstOption.option_key, GstOption.valid_from.desc())
                                       .execution_options(populate_existing=True))).scalars())


async def value_on(session: AsyncSession, key: str, day: dt.date) -> str | None:
    """The option's value on ``day``; None when none applies."""
    return (await session.execute(select(GstOption.value).where(
        GstOption.option_key == key, *service.within(GstOption, day)))).scalar_one_or_none()


async def late_value(session: AsyncSession, key: str, day: dt.date) -> Decimal:
    """A fee or rate of a late return on ``day``: the saved one, otherwise the legal one."""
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
    """The approved first day of the GST register, also when it is still to come."""
    return (await session.execute(select(GstOption.valid_from).where(
        GstOption.option_key == REGISTER, GstOption.value == ON).order_by(GstOption.valid_from).limit(1))).scalar_one_or_none()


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
    return await is_on(session, REGISTER, day)


async def cash_limit(session: AsyncSession, day: dt.date) -> Decimal | None:
    """The most cash paid out for old silver to one party in a day; None = no limit is set."""
    v = await value_on(session, CASH_LIMIT, day)
    return None if v in (None, OFF) else Decimal(v)


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


async def _check(session: AsyncSession, key: str, value: str, start: dt.date) -> str:
    """The value as it is stored, or a refusal."""
    if key in _FROM_MONTH_START and start.day != 1:
        _refuse("valid_from", "Choose the first day of a month.")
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
    if key == METAL_INVOICE_HSN:
        if await service.rate_on(session, value, start) is None:
            _refuse("value", f"{value} has no GST rate on {start:%d-%m-%Y}. Add it under GST codes and rates first.")
        return value
    if key == MATCH_TOLERANCE:
        try:
            amount = Decimal(value)
        except InvalidOperation:
            amount = Decimal("-1")
        if not amount.is_finite() or not 0 <= amount <= 100 or amount != amount.quantize(Decimal("0.01")):
            _refuse("value", "Enter an amount from 0 to 100 rupees.")
        return f"{amount:f}"
    if key == INTEREST_METHOD:
        if value not in ("a", "b"):
            _refuse("value", "Choose method A or B, as the GST consultant confirmed.")
        return value
    if key == NOTE_TABLE:
        if value not in ("4a5", "4b1", "4b2"):
            _refuse("value", "Choose table 4(A)(5), 4(B)(1) or 4(B)(2), as the accountant confirmed.")
        return value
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
        begins = await register_start(session)
        if begins is None or begins > start:
            _refuse("valid_from", "This can start only on or after the GST register start date.")
        return value
    if value not in (ON, OFF):
        _refuse("value", "Choose on or off.")
    if key == JOB_WORK and value == ON:
        _refuse("value", "Job work is not built yet, so it stays off.")
    if key == REGISTER and value == ON:
        reg = await service.registration_on(session, start)
        if reg is None or reg.status != "active":
            _refuse("valid_from", f"The shop has no active GST registration on {start:%d-%m-%Y}. Enter it first.")
    if key in (METAL_TWO_SUPPLY, REVERSE_CHARGE) and value == ON:
        begins = await register_start(session)
        if begins is None or begins > start:
            _refuse("valid_from", "This can start only on or after the GST register start date.")
        if key == METAL_TWO_SUPPLY and await value_on(session, METAL_INVOICE_HSN, start) is None:
            _refuse("value", "Choose the GST code of silver given to dealers first (Metal Invoice code).")
    return value


# Settings that only follow the confirmation of a professional: the ERP never chooses them.
CONFIRMED = {INTEREST_METHOD: "GST consultant", NOTE_TABLE: "accountant"}


async def set_option(session: AsyncSession, key: str, value: str, start: dt.date, reason: str, actor: int, *, confirmed_by: str = "",
                     confirmed_on: dt.date | None = None) -> None:
    """A new value from a date. A value that has not started yet is replaced; one in force ends the day before."""
    if key in CONFIRMED:
        if len(confirmed_by.strip()) < 3:
            _refuse("confirmed_by", f"Enter the name of the {CONFIRMED[key]} who confirmed this.")
        if confirmed_on is None or confirmed_on > business_today():
            _refuse("confirmed_on", "Enter the day it was confirmed.")
        reason = f"Confirmed by {confirmed_by.strip()} on {confirmed_on:%d-%m-%Y}. {reason.strip()}"
    await service.lock_branch(session)
    today = business_today()
    every = [r for r in await rows(session) if r.option_key == key]
    last = every[0] if every else None
    if key == REGISTER:
        if any(r.value == ON and r.valid_from <= today for r in every):
            raise ConflictError("The GST register has started. Its start date can no longer be changed.")
        if start <= today:
            _refuse("valid_from", "The register starts on the first day of a coming month.")
    elif start < today:
        _refuse("valid_from", "An option cannot start in the past.")
    value = await _check(session, key, value.strip().lower() if key != METAL_INVOICE_HSN else value.strip(), start)
    before = None
    if last is not None and last.valid_from > today:
        row, before = last, service.values(last)
        last = every[1] if len(every) > 1 else None
    else:
        row = GstOption(option_key=key, created_by=actor)
    if last is not None:
        if start <= last.valid_from:
            raise ConflictError(f"This option already has a value from {last.valid_from:%d-%m-%Y}; choose a later date.")
        ended_before = service.values(last)
        last.valid_to, last.updated_by = start - _DAY, actor
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="update", entity_type="gst_option", entity_id=last.id,
                           before=ended_before, after=service.values(last))
    row.value, row.valid_from, row.valid_to, row.reason, row.updated_by = value, start, None, reason, actor
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create" if before is None else "update",
                       entity_type="gst_option", entity_id=row.id, before=before, after=service.values(row))
    await session.commit()
