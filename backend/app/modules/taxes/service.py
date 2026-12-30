"""The rules of the Tax Master (GST Phase 1A).

The Tax Master calculates the GST of bills and purchases. A row that a document used keeps its type, rate, purpose and
start date and is never deleted: a new rate is a new dated row, and the old one ends the day before. Every change takes
the branch lock (a bill takes it too) and is audited with the old and new values.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import String, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.crud import soft_delete_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst.service import lock_branch, values
from app.modules.taxes.models import Tax

_DAY = dt.timedelta(days=1)
# A bill needs exactly one row of each type for its purpose; a purchase may choose between several.
PARTS = {"Sale": ("CGST", "SGST"), "Sale_Others": ("IGST",), "Repair": ("CGST", "SGST"), "Repair_Others": ("IGST",),
         "Purchase": ("CGST", "SGST", "IGST")}
BILL_PURPOSES = ("Sale", "Sale_Others", "Repair", "Repair_Others")
_FIXED = {"tax_type": "type", "rate": "rate", "purpose": "purpose", "valid_from": "start date"}


async def get(session: AsyncSession, tax_id: int) -> Tax:
    row = (await session.execute(select(Tax).where(Tax.id == tax_id, Tax.is_deleted.is_(False))
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if row is None:
        raise NotFoundError("Tax not found")
    return row


async def listing(session: AsyncSession) -> list[Tax]:
    return list((await session.execute(select(Tax).where(Tax.is_deleted.is_(False)).order_by(Tax.label, Tax.id))).scalars())


async def used_by(session: AsyncSession, tax_id: int) -> str:
    """What uses the row: "a purchase", "a sales bill", or "" when nothing does."""
    from app.modules.purchases.models import Purchase, PurchaseItem
    from app.modules.sales.models import Sale

    for what, where in (
            ("a purchase", select(Purchase.id).where(or_(Purchase.tax_detail_id == tax_id, Purchase.tax_detail_sgst_id == tax_id))),
            ("a purchase", select(PurchaseItem.id).where(PurchaseItem.tax_id == tax_id)),
            # Sale.taxes is the bill's own copy: [{"id": 9, "label": ...}, ...]
            ("a sales bill", select(Sale.id).where(cast(Sale.taxes, String).like(f'%"id": {tax_id},%')))):
        if (await session.execute(where.limit(1))).first():
            return what
    return ""


def _overlap(a_from, a_to, b_from, b_to) -> bool:
    return (a_from or dt.date.min) <= (b_to or dt.date.max) and (b_from or dt.date.min) <= (a_to or dt.date.max)


async def _check(session: AsyncSession, row: Tax) -> None:
    if row.valid_from and row.valid_to and row.valid_to < row.valid_from:
        raise ValidationError("The end date cannot be before the start date.",
                              details={"field_errors": {"valid_to": "before the start date"}})
    with session.no_autoflush:
        others = [t for t in await listing(session) if t.id != row.id]
        taken = (await session.execute(select(Tax.id).where(Tax.label == row.label, Tax.id != (row.id or 0)))).first()
    if taken:
        raise ConflictError(f"The Tax Master already has a row called {row.label}.",
                            details={"field_errors": {"label": "already used"}})
    if row.is_active and row.purpose in BILL_PURPOSES:
        clash = next((t for t in others if t.is_active and (t.tax_type, t.purpose) == (row.tax_type, row.purpose)
                      and _overlap(t.valid_from, t.valid_to, row.valid_from, row.valid_to)), None)
        if clash:
            raise ConflictError(f"{clash.label} already applies to those dates, and a bill needs exactly one {row.tax_type} "
                                f"rate for {row.purpose}. Use New rate from a date.",
                                details={"field_errors": {"valid_from": "overlaps an active row"}})


async def create(session: AsyncSession, data: dict, actor: int) -> Tax:
    await lock_branch(session)
    row = Tax(**data, created_by=actor, updated_by=actor)
    await _check(session, row)
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create", entity_type="tax", entity_id=row.id, after=values(row))
    await session.commit()
    return row


async def update(session: AsyncSession, tax_id: int, data: dict, actor: int) -> Tax:
    await lock_branch(session)
    row = await get(session, tax_id)
    changed = [f for f in _FIXED if f in data and data[f] != getattr(row, f)]
    if changed and (user := await used_by(session, tax_id)):
        raise ConflictError(f"{row.label} is used by {user}, so its {_FIXED[changed[0]]} cannot change. Add a new rate from "
                            "a date, or switch this row off.", details={"field_errors": {changed[0]: "in use"}})
    before = values(row)
    for k, v in data.items():
        setattr(row, k, v)
    row.updated_by = actor
    await _check(session, row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="tax", entity_id=row.id,
                       before=before, after=values(row))
    await session.commit()
    return row


async def delete(session: AsyncSession, tax_id: int, actor: int) -> None:
    await lock_branch(session)
    row = await get(session, tax_id)
    if user := await used_by(session, tax_id):
        raise ConflictError(f"{row.label} is used by {user} and cannot be deleted. Switch it off instead.")
    await record_audit(session, actor_user_id=actor, action="delete", entity_type="tax", entity_id=row.id, before=values(row))
    await soft_delete_row(session, Tax, tax_id)


async def new_rate(session: AsyncSession, purpose: str, total: Decimal, valid_from: dt.date, reason: str, actor: int) -> list[Tax]:
    out = await put_rate(session, purpose, total, valid_from, reason, actor)
    await session.commit()
    return out


async def put_rate(session: AsyncSession, purpose: str, total: Decimal, valid_from: dt.date, reason: str, actor: int, *,
                   instead_of: Decimal | None = None) -> list[Tax]:
    """A new GST rate of one purpose from a date, in the caller's transaction: CGST, SGST and IGST change together.
    ``instead_of``: only rows of this total rate end; a purchase may offer other rates beside it."""
    half = total / 2
    if half != half.quantize(Decimal("0.001")):
        raise ValidationError("This rate cannot be split into equal CGST and SGST.", details={"field_errors": {"rate": "cannot be split"}})
    await lock_branch(session)
    rows = [t for t in await listing(session) if t.is_active and t.purpose == purpose]
    out = []
    for part in PARTS[purpose]:
        rate = (total if part == "IGST" else half).normalize()
        for old in (t for t in rows if t.tax_type == part and (
                instead_of is None or Decimal(t.rate) == (instead_of if part == "IGST" else instead_of / 2))):
            if old.valid_from and old.valid_from >= valid_from:
                raise ConflictError(f"{old.label} already starts on {old.valid_from:%d-%m-%Y}; the new rate must start later.",
                                    details={"field_errors": {"valid_from": "must be later"}})
            if old.valid_to is None or old.valid_to >= valid_from:
                before = values(old)
                old.valid_to, old.updated_by = valid_from - _DAY, actor
                await session.flush()
                await record_audit(session, actor_user_id=actor, action="update", entity_type="tax", entity_id=old.id,
                                   before=before, after={**values(old), "reason": reason})
        row = Tax(label=f"{part} - {rate:f} ({purpose}) from {valid_from:%d-%m-%Y}", tax_type=part, rate=rate,
                  purpose=purpose, valid_from=valid_from, note=reason[:200], created_by=actor, updated_by=actor)
        await _check(session, row)
        session.add(row)
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="create", entity_type="tax", entity_id=row.id, after=values(row))
        out.append(row)
    return out
