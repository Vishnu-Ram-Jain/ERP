"""One new GST rate from a date, for all silver goods or for repairs (owner 2026-12-27): the rate of every code and the tax rows
that calculate bills and purchases change together, in one step. A bill has one GST rate, so its goods share one.

A code with a rate, variant or treatment of its own is left alone: it is changed by itself under Codes and rates.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.core.exceptions import ConflictError, ValidationError
from app.modules.gst import service as gst
from app.modules.gst.models import GstRate
from app.modules.gst.reference import REPAIR_CODE
from app.modules.gst.schemas import RateIn
from app.modules.taxes import service as taxes
from app.modules.taxes.models import Tax

GOODS, REPAIR = "goods", "repair"
PURPOSES = {GOODS: ("Sale", "Sale_Others", "Purchase"), REPAIR: ("Repair", "Repair_Others")}


async def _rate_of(session: AsyncSession, purpose: str, day: dt.date) -> Decimal | None:
    """The total rate bills of ``day`` are charged with."""
    rows: list[Tax] = [t for t in await taxes.listing(session) if t.is_active and t.purpose == purpose
                       and (t.valid_from is None or t.valid_from <= day) and (t.valid_to is None or t.valid_to >= day)]
    return sum((Decimal(t.rate) for t in rows), Decimal("0")) if rows else None


async def codes_of(session: AsyncSession, group: str, day: dt.date) -> tuple[Decimal | None, list[GstRate]]:
    """The rate the group is billed with on ``day``, and the codes that have it."""
    old = await _rate_of(session, "Sale_Others" if group == GOODS else "Repair_Others", day)
    rows = [r for r in await gst.rates(session) if r.valid_to is None and not r.variant and r.treatment == "taxable"
            and (r.kind == "HSN" if group == GOODS else r.code == REPAIR_CODE) and Decimal(r.rate) == old]
    return old, rows


async def change(session: AsyncSession, group: str, rate: Decimal, valid_from: dt.date, reason: str, reference: str, actor: int
                 ) -> list[str]:
    """Returns the codes that changed."""
    if valid_from < business_today():
        raise ValidationError("A new rate starts today or later. Bills already saved keep their rate.",
                              details={"field_errors": {"valid_from": "cannot be in the past"}})
    await gst.lock_branch(session)
    old, rows = await codes_of(session, group, valid_from)
    if old is None or not rows:
        raise ConflictError("No GST rate is in force for this group. Check Settings → GST → Codes and rates.")
    if old == rate:
        raise ValidationError(f"The rate is {rate.normalize():f}% already.", details={"field_errors": {"rate": "not changed"}})
    for r in rows:
        await gst.put_rate(session, RateIn(
            code=r.code, kind=r.kind, description=r.description, unit_code=r.unit_code, treatment=r.treatment, rate=rate,
            valid_from=valid_from, reference=reference, reason=reason), actor)
    for purpose in PURPOSES[group]:
        await taxes.put_rate(session, purpose, rate, valid_from, reason, actor, instead_of=old if purpose == "Purchase" else None)
    await session.commit()
    return [r.code for r in rows]
