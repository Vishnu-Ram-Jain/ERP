"""The shop's GST registration, the statutory rate reference and the lists of missing GST details (GST Phase 1A).

Every change takes the branch lock, so a registration or a rate cannot change while a bill is being saved, and is
written to the audit log with the old and new values.
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.gst_states import STATES
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.gst.models import REVIEW, GstRate, GstRegistration, ImportRecord
from app.modules.gst.document_models import TURNOVER_BAND, GstOption
from app.modules.gst.reference import REPAIR_CODE
from app.modules.gst.schemas import (
    ComparisonRow,
    MissingList,
    MissingOut,
    MissingRow,
    RateEdit,
    RateIn,
    RegistrationIn,
    RegistrationOut,
)
from app.modules.hsn_codes.models import HsnCode
from app.modules.taxes.models import Tax
from app.rbac.models import User

_DAY = dt.timedelta(days=1)
_LISTED = 200                     # rows of one "missing details" list; its total counts them all


def values(row, *, skip=("created_at", "updated_at", "created_by", "updated_by")) -> dict:
    """The columns of a master row for the audit log."""
    out = {}
    for c in row.__table__.columns:
        if c.key not in skip:
            v = getattr(row, c.key)
            out[c.key] = v if v is None or isinstance(v, (bool, int, str)) else str(v)
    return out


async def lock_branch(session: AsyncSession, branch_id: int | None = None) -> None:
    """The lock a bill takes while it is saved (lock order: ... -> branch -> dealer). Without a branch, those of all of them:
    a GST setting applies to every branch, so no bill anywhere is being saved while it changes."""
    if branch_id is None:
        await branches.lock_all(session)
    else:
        await lock_row(session, Branch, branch_id, "code")


def within(model, day: dt.date):
    """The row applies on ``day``; an empty date means no limit."""
    return (or_(model.valid_from.is_(None), model.valid_from <= day),
            or_(model.valid_to.is_(None), model.valid_to >= day))


# ------------------------------------------------------------------ registration
async def _registrations(session: AsyncSession) -> list[GstRegistration]:
    return list((await session.execute(select(GstRegistration).order_by(GstRegistration.valid_from.desc())
                                       .execution_options(populate_existing=True))).scalars())


async def registrations(session: AsyncSession) -> list[RegistrationOut]:
    rows = await _registrations(session)
    ids = {r.updated_by for r in rows if r.updated_by}
    names = {u.id: u.full_name or u.username for u in (await session.execute(
        select(User).where(User.id.in_(ids)))).unique().scalars()} if ids else {}
    out = []
    for r in rows:
        o = RegistrationOut.model_validate(r)
        o.state, o.changed_by = STATES.get(r.state_code, ""), names.get(r.updated_by, "")
        out.append(o)
    return out


def _apply(row: GstRegistration, body: RegistrationIn, actor: int) -> None:
    for f in ("legal_name", "trade_name", "gstin", "address", "pincode", "registration_type", "registered_on",
              "filing_frequency", "status", "valid_from"):
        setattr(row, f, getattr(body, f))
    row.state_code, row.change_reason, row.updated_by = body.gstin[:2], body.reason, actor


def _reason_given(reason: str) -> None:
    if len(reason.strip()) < 5:
        raise ValidationError("Enter the reason for this change (at least 5 characters).",
                              details={"field_errors": {"reason": "required"}})


async def add_registration(session: AsyncSession, body: RegistrationIn, actor: int) -> None:
    """The first registration, or new details from a date: the row in force until then ends the day before."""
    await lock_branch(session)
    rows = await _registrations(session)
    current = next((r for r in rows if r.valid_to is None), None)
    if not rows and body.valid_from > business_today():
        raise ValidationError("The first registration cannot start in the future.",
                              details={"field_errors": {"valid_from": "cannot be in the future"}})
    before = None
    if rows:
        _reason_given(body.reason)
        if body.valid_from <= rows[0].valid_from:
            raise ConflictError(f"The registration already has details from {rows[0].valid_from:%d-%m-%Y}. New details "
                                "must start later; to correct a mistake, correct that entry instead.",
                                details={"field_errors": {"valid_from": "must be later than the current entry"}})
        if current is not None:
            before = values(current)
            current.valid_to, current.updated_by = body.valid_from - _DAY, actor
            await session.flush()                      # ended before the new row becomes the current one
    row = GstRegistration(created_by=actor)
    _apply(row, body, actor)
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create", entity_type="gst_registration", entity_id=row.id,
                       before=before, after=values(row))
    await session.commit()


async def correct_registration(session: AsyncSession, row_id: int, body: RegistrationIn, actor: int) -> None:
    """Correct a mistake in the current entry. Bills already saved keep their own copy."""
    _reason_given(body.reason)
    await lock_branch(session)
    rows = await _registrations(session)
    row = next((r for r in rows if r.id == row_id), None)
    if row is None:
        raise NotFoundError("Registration not found")
    if row.valid_to is not None:
        raise ConflictError("Only the current registration can be corrected; earlier entries are history.")
    if body.valid_from != row.valid_from and len(rows) > 1:
        raise ConflictError("The start date cannot change: earlier details end the day before it.",
                            details={"field_errors": {"valid_from": "cannot change"}})
    if body.valid_from > business_today() and len(rows) == 1:
        raise ValidationError("The first registration cannot start in the future.",
                              details={"field_errors": {"valid_from": "cannot be in the future"}})
    before = values(row)
    _apply(row, body, actor)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="gst_registration", entity_id=row.id,
                       before=before, after=values(row))
    await session.commit()


async def registration_on(session: AsyncSession, day: dt.date) -> GstRegistration | None:
    return (await session.execute(select(GstRegistration).where(*within(GstRegistration, day)))).scalar_one_or_none()


async def entered(session: AsyncSession) -> bool:
    """Whether the shop's registration was entered in Settings → GST. Until then everything works as before."""
    return (await session.execute(select(GstRegistration.id).limit(1))).first() is not None


async def current_gstin(session: AsyncSession, configured: str) -> str:
    """The GSTIN printed on documents today: the active registration's, or ``configured`` before the first one."""
    if not await entered(session):
        return configured
    reg = await registration_on(session, business_today())
    return reg.gstin if reg is not None and reg.status == "active" else ""


async def seller(session: AsyncSession, general, day: dt.date, place: dict | None) -> dict:
    """The shop's details a bill of ``day`` keeps. ``name`` and ``address`` are always the brand of the Bill Print
    Configuration; once a registration is entered, its GSTIN, names, address and State are added, and a day without
    an active registration is refused. ``place``: the own address of the branch that issues the document
    (``print_settings.place``); it is printed beside the GSTIN in place of the registered one (owner 2026-12-29)."""
    brand = {"name": general.company_name, "address": general.address, "gstin": general.gstin}
    if not await entered(session):
        return brand
    reg = await registration_on(session, day)
    if reg is None or reg.status != "active":
        why = f"the registration is {reg.status}" if reg is not None else "none was entered for that date"
        raise ValidationError(f"The shop has no active GST registration on {day:%d-%m-%Y}: {why}. Check Settings → GST. "
                              "Nothing was saved.", details={"field_errors": {"bill_date": "no active GST registration"}})
    address = reg.address if reg.pincode in reg.address else f"{reg.address}, {STATES[reg.state_code]} - {reg.pincode}"
    return {**brand, "gstin": reg.gstin, "trade_name": reg.trade_name, "legal_name": reg.legal_name,
            "registered_address": address, "state_code": reg.state_code, **({"issued_from": place["address"]} if place else {})}


# ------------------------------------------------------------------ rates
async def rates(session: AsyncSession) -> list[GstRate]:
    return list((await session.execute(
        select(GstRate).order_by(GstRate.kind, GstRate.code, GstRate.variant, GstRate.valid_from.desc())
        .execution_options(populate_existing=True))).scalars())


async def rate_on(session: AsyncSession, code: str, day: dt.date, variant: str = "") -> GstRate | None:
    return (await session.execute(select(GstRate).where(
        GstRate.code == code, GstRate.variant == variant, *within(GstRate, day)))).scalar_one_or_none()


async def check_length(session: AsyncSession, code: str) -> None:
    """A new code has 4 digits. Above a turnover of 5 crore the law asks for 6 (Notification 78/2020-Central Tax)."""
    band = (await session.execute(select(GstOption.value).where(GstOption.option_key == TURNOVER_BAND)
                                  .order_by(GstOption.valid_from.desc()).limit(1))).scalar_one_or_none() or ""
    allowed = (4, 6) if band.endswith("@large") else (4,)
    if len(code) not in allowed:
        raise ValidationError(f"Enter the code with {' or '.join(map(str, allowed))} digits.",
                              details={"field_errors": {"code": f"use {' or '.join(map(str, allowed))} digits"}})


async def link(session: AsyncSession, code: str, name: str, actor: int, *, revive: bool = False) -> HsnCode:
    """The row categories and purchase lines point to, made with the first rate of a goods code. ``revive``: a code that was
    switched off is switched on again."""
    found = list((await session.execute(select(HsnCode).where(HsnCode.hsn_code == code, HsnCode.is_deleted.is_(False))
                                        .order_by(HsnCode.is_active.desc(), HsnCode.id))).scalars())
    row = found[0] if found else HsnCode(hsn_code=code, hsn_name=name[:150], created_by=actor)
    if found and (row.is_active or not revive):
        return row
    before = values(row) if found else None
    row.is_active, row.note, row.updated_by = True, "", actor
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update" if found else "create", entity_type="hsn_code",
                       entity_id=row.id, before=before, after=values(row))
    return row


async def add_rate(session: AsyncSession, body: RateIn, actor: int) -> GstRate:
    row = await put_rate(session, body, actor)
    await session.commit()
    return row


async def put_rate(session: AsyncSession, body: RateIn, actor: int) -> GstRate:
    """A new code, or a new rate of a code from a date, in the caller's transaction."""
    await lock_branch(session)
    if not await known_code(session, body.code):
        await check_length(session, body.code)
    same = [r for r in await rates(session) if (r.code, r.variant) == (body.code, body.variant)]      # newest first
    if same:
        last = same[0]
        if body.valid_from <= last.valid_from or (last.valid_to is not None and body.valid_from <= last.valid_to):
            until = f" to {last.valid_to:%d-%m-%Y}" if last.valid_to else ""
            raise ConflictError(f"{body.code} already has a rate from {last.valid_from:%d-%m-%Y}{until}. A new rate must "
                                "start after it.", details={"field_errors": {"valid_from": "overlaps an existing rate"}})
        if last.valid_to is None:
            before = values(last)
            last.valid_to, last.updated_by = body.valid_from - _DAY, actor
            await session.flush()
            await record_audit(session, actor_user_id=actor, action="update", entity_type="gst_rate", entity_id=last.id,
                               before=before, after={**values(last), "reason": body.reason})
    row = GstRate(**body.model_dump(exclude={"reason"}), created_by=actor, updated_by=actor)
    session.add(row)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="create", entity_type="gst_rate", entity_id=row.id,
                       after={**values(row), "reason": body.reason})
    if row.kind == "HSN":
        await link(session, row.code, row.description, actor)
    return row


async def edit_rate(session: AsyncSession, row_id: int, body: RateEdit, actor: int) -> GstRate:
    await lock_branch(session)
    every = await rates(session)
    row = next((r for r in every if r.id == row_id), None)
    if row is None:
        raise NotFoundError("GST rate not found")
    if body.valid_to is not None and body.valid_to < row.valid_from:
        raise ValidationError("The end date cannot be before the start date.",
                              details={"field_errors": {"valid_to": "before the start date"}})
    later = [r for r in every if (r.code, r.variant) == (row.code, row.variant) and r.valid_from > row.valid_from]
    if later and body.valid_to != row.valid_to:
        raise ConflictError(f"{row.code} has a later rate from {later[-1].valid_from:%d-%m-%Y}, so this one ends the day before it.",
                            details={"field_errors": {"valid_to": "cannot change"}})
    before = values(row)
    for f in ("description", "unit_code", "statutory_from", "reference", "valid_to"):
        setattr(row, f, getattr(body, f))
    row.updated_by = actor
    if row.kind == "HSN" and row.valid_to is None:          # the name shown with the categories follows the description
        (await link(session, row.code, row.description, actor)).hsn_name = row.description[:150]
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="gst_rate", entity_id=row.id,
                       before=before, after={**values(row), "reason": body.reason})
    await session.commit()
    return row


async def known_code(session: AsyncSession, code: str) -> bool:
    return (await session.execute(select(GstRate.id).where(GstRate.code == code).limit(1))).first() is not None


# The Tax Master rows each use reads: (label, purpose, components).
_USES = (("Sale, same State", "Sale", ("CGST", "SGST")), ("Sale, other State", "Sale_Others", ("IGST",)),
         ("Purchase, same State", "Purchase", ("CGST", "SGST")), ("Purchase, other State", "Purchase", ("IGST",)))
_REPAIR_USES = (("Repair, same State", "Repair", ("CGST", "SGST")), ("Repair, other State", "Repair_Others", ("IGST",)))


async def comparison(session: AsyncSession, day: dt.date) -> list[ComparisonRow]:
    """The Tax Master (which calculates) against the statutory reference, for every code in use. Differences are
    listed only, never corrected; Phase 1B keeps an affected return from being marked ready."""
    taxes = list((await session.execute(select(Tax).where(
        Tax.is_deleted.is_(False), Tax.is_active.is_(True), *within(Tax, day)))).scalars())
    codes = sorted(set((await session.execute(select(HsnCode.hsn_code).where(
        HsnCode.is_deleted.is_(False), HsnCode.is_active.is_(True)))).scalars()))
    out: list[ComparisonRow] = []
    for code, uses in [(c, _USES) for c in codes] + [(REPAIR_CODE, _REPAIR_USES)]:
        ref = await rate_on(session, code, day)
        for use, purpose, parts in uses:
            found = [[Decimal(t.rate) for t in taxes if t.purpose == purpose and t.tax_type == p] for p in parts]
            # A purpose may offer more than one rate (purchases): every choice is listed.
            totals = sorted({x * len(parts) for x in set(found[0]).intersection(*found[1:])}) or [None]
            for total in totals:
                result = ("no_reference" if ref is None else "no_tax_row" if total is None else
                          "same" if Decimal(ref.rate) == total else "different")
                out.append(ComparisonRow(code=code, description=ref.description if ref else "", use=use,
                                         reference_rate=ref.rate if ref else None, tax_master_rate=total, result=result))
    return out


# ------------------------------------------------------------------ missing details
async def missing(session: AsyncSession) -> MissingOut:
    from app.modules.dealers import gst as dealer_gst
    from app.modules.purchases import gst_snapshot

    def listed(rows: list[MissingRow]) -> MissingList:
        return MissingList(total=len(rows), items=rows[:_LISTED])

    first = (await session.execute(select(GstRegistration.registered_on).order_by(GstRegistration.valid_from)
                                   .limit(1))).scalar_one_or_none()
    imports = []
    for r in (await session.execute(select(ImportRecord).order_by(ImportRecord.id))).scalars():
        why = []
        if r.gst_status == REVIEW:
            why.append("Decide whether it was already reported")
        if first and r.source_doc_date and r.source_doc_date < first:
            why.append("Dated before the GST registration")
        if why:
            imports.append(MissingRow(id=r.id, name=f"{r.entity_type.replace('_', ' ')} {r.source_doc_no or r.source_ref}", missing=why))
    return MissingOut(dealers=listed(await dealer_gst.incomplete(session)),
                      purchases=listed(await gst_snapshot.incomplete(session)), imports=listed(imports))
