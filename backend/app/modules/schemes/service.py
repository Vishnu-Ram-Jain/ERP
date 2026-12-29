"""Savings Scheme service, Batch A (owner-approved 2026-12-23): scheme types, enrolment, collections,
versioned corrections, receipts, passbook, gifts, credibility and Update Due No.

* A chit's terms are copied at enrolment and never change; a scheme type with chits keeps its
  money terms (it can be stopped, or copied into a new type).
* Chit ID = Group Code + exactly 4 digits (max 9,999 per group, never reused or wrapped).
  Receipt No = branch code + FY + ``CPY`` + a shop-wide counter of at least 4 digits per FY.
* Collections are money held for the customer (a liability), never revenue; grams saved are an
  entitlement, never Shop Metal Stock. Nothing here touches the customer ledger.
* Grams of a Weight receipt: round3(amount / rate) once per receipt (P5).
* Every write needs an ``Idempotency-Key`` (kept on the chit's history row) except the master-data
  writes of scheme types, which are plain audited saves.

Locks: product order -> scheme type -> chit -> branch -> customer.
"""
import datetime as dt
import hashlib
import json
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.list_query import ListParams, apply_list_query, ilike, paginate
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref as RefCheck
from app.common.references import raise_field_errors, reference_errors
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.customers.models import Customer
from app.modules.employees import service as staff
from app.modules.employees.models import Employee
from app.modules.instance import numbers
from app.modules.inventory.models import Product
from app.modules.metal_rates.models import DailyRate, Purity
from app.modules.metal_rates.service import is_base_purity
from app.modules.print_settings import service as print_settings
from app.modules.sales import service as sales
from app.modules.sales.pricing import w3
from app.modules.sales.schemas import InvoiceSeller
from app.modules.schemes import rules
from app.modules.schemes.models import (
    ACTIVE, ADJUSTMENTS_OF, BONUS_FLAT, BONUS_INSTALMENTS, BONUS_NONE, BONUS_PERCENT, CHIT_ACTIVE, CHIT_CANCELLED,
    CURRENT, GIFT_CANCELLED, GIFT_ISSUED, IMPORTED, LATE, LATE_WITHIN, MONEY, PAY_ACTIVE, PAY_CANCELLED, SERIAL_MAX,
    STOPPED, WAIVER_TYPES, WEIGHT, SchemeChit, SchemeChitAdjustment, SchemeEvent, SchemeGiftIssue, SchemePayment,
    SchemePaymentVersion, SchemeType, SchemeTypeAdjustment,
)
from app.modules.schemes.schemas import (
    AdjustmentOut, ChitCreate, ChitDetail, ChitRow, ChitUpdate, CredibilityIn, DueOffsetIn, EventOut, GiftIn, GiftOut,
    Passbook, PassbookRow, PaymentCorrect, PaymentIn, PaymentOut, PaymentReceipt, PaymentVersionOut, RateOut, ReasonIn,
    SchemeTypeIn, SchemeTypeOut,
)
from app.rbac.models import User

ENTITY = "scheme_chit"
_ZERO = Decimal("0")
PCT_MAX = Decimal("100")
FLAT_MAX = Decimal("10000")       # ₹ per covered gram
# The terms a scheme type keeps once it has chits.
_MONEY_TERMS = ("group_code", "kind", "months", "min_due", "max_due", "bonus_type", "bonus_value", "late_rule",
                "late_days", "adjustment_type", "waive_purchase_wastage", "refund_allowed")


def has(user: User, code: str) -> bool:
    have = set(user.effective_permission_codes)
    return code in have or "*" in have


def needs(user: User, code: str, what: str) -> None:
    if not has(user, code):
        raise PermissionDeniedError(f"{what} needs the permission {code}.")


def _hash(kind: str, target: int | None, body) -> str:
    data = {"kind": kind, "target": target, "body": body.model_dump(mode="json") if body is not None else None}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


# ------------------------------------------------------------------ rates
async def base_rate(session: AsyncSession, day: dt.date) -> Decimal | None:
    """The 99.9 rate entered for the day, or None."""
    rows = (await session.execute(select(Purity.value, DailyRate.rate_per_gram).join(DailyRate, DailyRate.purity_id == Purity.id)
                                  .where(DailyRate.rate_date == day, Purity.is_deleted.is_(False)))).all()
    for value, rate in rows:
        if is_base_purity(value):
            return money(rate)
    return None


async def rate_for(session: AsyncSession, day: dt.date) -> RateOut:
    return RateOut(date=day, rate=await base_rate(session, day))


# ------------------------------------------------------------------ scheme types
async def _type_counts(session: AsyncSession, type_ids: list[int]) -> dict[int, tuple[int, int, int]]:
    if not type_ids:
        return {}
    rows = (await session.execute(select(
        SchemeChit.scheme_type_id, func.count(SchemeChit.id),
        func.coalesce(func.sum(case((SchemeChit.status == CHIT_ACTIVE, 1), else_=0)), 0),
        func.coalesce(func.max(SchemeChit.serial), 0))
        .where(SchemeChit.scheme_type_id.in_(type_ids)).group_by(SchemeChit.scheme_type_id))).all()
    return {r[0]: (int(r[1]), int(r[2]), int(r[3])) for r in rows}


async def _purities(session: AsyncSession, ids) -> dict[int, Purity]:
    ids = set(ids)
    if not ids:
        return {}
    return {p.id: p for p in (await session.execute(select(Purity).where(Purity.id.in_(ids)))).unique().scalars()}


def _adj_out(a, p: Purity | None = None, label: str | None = None, value=None) -> AdjustmentOut:
    return AdjustmentOut(purity_id=a.purity_id, purity_label=label if label is not None else (p.label if p else ""),
                         purity_value=w3(value if value is not None else (p.value if p else _ZERO)),
                         wastage_charge=w3(a.wastage_charge), wastage_charge_type=a.wastage_charge_type,
                         mc_charge=w3(a.mc_charge), mc_charge_type=a.mc_charge_type)


async def _type_out(session: AsyncSession, t: SchemeType, counts=None) -> SchemeTypeOut:
    if counts is None:
        counts = (await _type_counts(session, [t.id])).get(t.id, (0, 0, 0))
    n, active, top = counts
    ps = await _purities(session, (a.purity_id for a in t.adjustments))
    return SchemeTypeOut(
        id=t.id, name=t.name, group_code=t.group_code, kind=t.kind, months=t.months, min_due=money(t.min_due),
        max_due=money(t.max_due), bonus_type=t.bonus_type, bonus_value=w3(t.bonus_value), late_rule=t.late_rule,
        late_days=t.late_days, adjustment_type=t.adjustment_type, waive_purchase_wastage=t.waive_purchase_wastage,
        refund_allowed=t.refund_allowed, status=t.status, remark=t.remark or "",
        adjustments=[_adj_out(a, ps.get(a.purity_id)) for a in t.adjustments], chits=n, active_chits=active,
        capacity_left=SERIAL_MAX - top, terms_locked=n > 0, created_at=t.created_at)


async def list_types(session: AsyncSession, *, status: str | None = None) -> list[SchemeTypeOut]:
    stmt = select(SchemeType).order_by(case((SchemeType.status == ACTIVE, 0), else_=1), SchemeType.name)
    if status:
        stmt = stmt.where(SchemeType.status == status)
    types = list((await session.execute(stmt)).scalars())
    counts = await _type_counts(session, [t.id for t in types])
    return [await _type_out(session, t, counts.get(t.id, (0, 0, 0))) for t in types]


async def get_type(session: AsyncSession, type_id: int) -> SchemeType:
    t = await session.get(SchemeType, type_id)
    if t is None:
        raise NotFoundError("Scheme type not found.")
    return t


async def _check_type(session: AsyncSession, body: SchemeTypeIn, type_id: int | None) -> dict[str, str]:
    errors: dict[str, str] = {}
    code = body.group_code.upper()
    if (e := rules.group_code_error(code)):
        errors["group_code"] = e
    elif (await session.execute(select(SchemeType.id).where(func.upper(SchemeType.group_code) == code,
                                                            SchemeType.id != (type_id or 0)))).first():
        errors["group_code"] = f"Group Code {code} is already used by another scheme type."
    if (await session.execute(select(SchemeType.id).where(func.lower(SchemeType.name) == body.name.lower(),
                                                          SchemeType.id != (type_id or 0)))).first():
        errors["name"] = f"A scheme type named '{body.name}' already exists."
    if body.adjustment_type not in ADJUSTMENTS_OF[body.kind]:
        errors["adjustment_type"] = (f"A {body.kind.title()} scheme uses "
                                     f"{' or '.join(ADJUSTMENTS_OF[body.kind])}.")
    if body.max_due < body.min_due:
        errors["max_due"] = "The maximum instalment must not be below the minimum."
    if body.late_rule == LATE_WITHIN and body.late_days is None:
        errors["late_days"] = "Enter the number of days allowed after each due date."
    if body.bonus_type == BONUS_NONE and body.bonus_value != 0:
        errors["bonus_value"] = "No bonus: leave the bonus value at 0."
    elif body.bonus_type != BONUS_NONE and body.bonus_value <= 0:
        errors["bonus_value"] = "Enter the bonus value."
    elif body.bonus_type == BONUS_PERCENT and body.bonus_value > PCT_MAX:
        errors["bonus_value"] = "A percentage bonus cannot exceed 100 %."
    elif body.bonus_type == BONUS_INSTALMENTS and (body.bonus_value != body.bonus_value.to_integral_value()
                                                     or body.bonus_value > body.months):
        errors["bonus_value"] = "A bonus in instalments is a whole number, at most the number of months."
    elif body.bonus_type == BONUS_FLAT and body.kind == MONEY and body.bonus_value != money(body.bonus_value):
        errors["bonus_value"] = "A rupee bonus has at most 2 decimals."
    if body.waive_purchase_wastage and body.adjustment_type not in WAIVER_TYPES:
        errors["waive_purchase_wastage"] = "Only the NO_ adjustment types waive wastage."
    if body.adjustments and body.adjustment_type not in WAIVER_TYPES:
        errors["adjustments"] = "The purity table applies only to the NO_ adjustment types."
    seen: set[int] = set()
    for i, a in enumerate(body.adjustments):
        if a.purity_id in seen:
            errors[f"adjustments.{i}.purity_id"] = f"Row {i + 1}: that purity is already in the table."
        seen.add(a.purity_id)
        for field, kind in (("wastage_charge", a.wastage_charge_type), ("mc_charge", a.mc_charge_type)):
            v = getattr(a, field)
            if kind == "%" and v > PCT_MAX:
                errors[f"adjustments.{i}.{field}"] = f"Row {i + 1}: a percentage cannot exceed 100 %."
            elif kind == "flat" and (v > FLAT_MAX or v != money(v)):
                errors[f"adjustments.{i}.{field}"] = f"Row {i + 1}: ₹ per gram, 2 decimals, at most {FLAT_MAX}."
    errors.update(await reference_errors(session, [
        RefCheck(f"adjustments.{i}.purity_id", f"Row {i + 1}: Purity", Purity, a.purity_id)
        for i, a in enumerate(body.adjustments)]))
    return errors


def _type_terms(t) -> dict:
    return {f: (str(getattr(t, f)) if isinstance(getattr(t, f), Decimal) else getattr(t, f)) for f in _MONEY_TERMS}


async def save_type(session: AsyncSession, body: SchemeTypeIn, actor: User, type_id: int | None = None) -> int:
    """Create or change a scheme type. Once it has chits only the name, remark and status change
    (stopping it refuses new enrolments; its chits carry on under their own terms)."""
    t = await get_type(session, type_id) if type_id else None
    if t is not None:
        await lock_row(session, SchemeType, t.id)
        await session.refresh(t)
    errors = await _check_type(session, body, type_id)
    raise_field_errors(errors, "Cannot save this scheme type: ")
    body = body.model_copy(update={"group_code": body.group_code.upper()})
    before = None
    if t is not None:
        before = {**_type_terms(t), "name": t.name, "status": t.status,
                  "adjustments": [_adj_terms(a) for a in t.adjustments]}
        locked = bool((await _type_counts(session, [t.id])).get(t.id))
        if locked:
            changed = [f for f in _MONEY_TERMS if _cmp(getattr(t, f)) != _cmp(getattr(body, f))]
            if sorted(map(_adj_key, t.adjustments)) != sorted(map(_adj_key, body.adjustments)):
                changed.append("purity table")
            if changed:
                raise ConflictError(
                    f"Scheme type {t.name} has chits, so its terms cannot change ({', '.join(changed)}). "
                    "Stop it and create a new scheme type with the new terms.", details={"fields": changed})
    else:
        t = SchemeType(created_by=actor.id)
        session.add(t)
    for f in ("name", "remark", "status", *_MONEY_TERMS):
        setattr(t, f, getattr(body, f))
    if body.late_rule != LATE_WITHIN:
        t.late_days = None
    t.updated_by = actor.id
    if t.id is None or sorted(map(_adj_key, t.adjustments)) != sorted(map(_adj_key, body.adjustments)):
        t.adjustments = [SchemeTypeAdjustment(**a.model_dump()) for a in body.adjustments]
    await session.flush()
    await record_audit(session, actor_user_id=actor.id, action="scheme_type_saved" if before else "scheme_type_created",
                       entity_type="scheme_type", entity_id=t.id, before=before,
                       after={**_type_terms(t), "name": t.name, "status": t.status,
                              "adjustments": [a.model_dump(mode="json") for a in body.adjustments]})
    await session.commit()
    return t.id


def _cmp(v):
    return Decimal(v) if isinstance(v, (Decimal, int, float)) and not isinstance(v, bool) else v


def _adj_key(a) -> tuple:
    return (a.purity_id, Decimal(a.wastage_charge), a.wastage_charge_type, Decimal(a.mc_charge), a.mc_charge_type)


def _adj_terms(a) -> dict:
    return {"purity_id": a.purity_id, "wastage_charge": str(a.wastage_charge),
            "wastage_charge_type": a.wastage_charge_type, "mc_charge": str(a.mc_charge),
            "mc_charge_type": a.mc_charge_type}


# ------------------------------------------------------------------ events / idempotency
async def _replay(session: AsyncSession, key: str, req_hash: str) -> SchemeEvent | None:
    ev = (await session.execute(select(SchemeEvent).where(SchemeEvent.idempotency_key == key)
                                .execution_options(populate_existing=True))).scalar_one_or_none()
    if ev is not None and ev.request_hash != req_hash:
        raise sales.IdempotencyConflictError(
            "This request key was already used for a different action. Nothing was done by this request.",
            details={"saved": False})
    return ev


async def _undo(session: AsyncSession, actor: User) -> None:
    await session.rollback()
    await session.refresh(actor)


async def _event(session: AsyncSession, chit: SchemeChit, kind: str, actor: int, *, details: dict | None = None,
                 reason: str = "", key: str | None = None, req_hash: str = "") -> SchemeEvent:
    no = int((await session.execute(select(func.coalesce(func.max(SchemeEvent.event_no), 0))
                                    .where(SchemeEvent.chit_id == chit.id))).scalar_one()) + 1
    ev = SchemeEvent(chit_id=chit.id, event_no=no, kind=kind, event_date=business_today(), idempotency_key=key,
                     request_hash=req_hash, reason=reason, details=details or {}, created_by=actor)
    session.add(ev)
    chit.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action=f"scheme_{kind}", entity_type=ENTITY, entity_id=chit.id,
                       after={"chit_no": chit.chit_no, "status": chit.status,
                              **({"reason": reason} if reason else {}), **(details or {})})
    return ev


async def _locked_chit(session: AsyncSession, chit_id: int) -> SchemeChit:
    if await session.get(SchemeChit, chit_id) is None:
        raise NotFoundError("Chit not found.")
    await lock_row(session, SchemeChit, chit_id)
    chit = (await session.execute(select(SchemeChit).where(SchemeChit.id == chit_id)
                                  .execution_options(populate_existing=True))).scalar_one()
    return chit


async def _write(session: AsyncSession, chit_id: int, kind: str, body, user: User, key: str | None, work) -> int:
    """Run ``work(chit, key, hash)`` once per key, under the chit's lock, and commit. Returns the
    id ``work`` returns (or, on a replay, the id the first request saved)."""
    key = sales.check_key(key)
    req_hash = _hash(kind, chit_id, body)
    if (ev := await _replay(session, key, req_hash)) is not None:
        return (ev.details or {}).get("id", chit_id)
    try:
        chit = await _locked_chit(session, chit_id)
        if (ev := await _replay(session, key, req_hash)) is not None:
            done = (ev.details or {}).get("id", chit_id)       # read before the rollback expires ``ev``
            await _undo(session, user)
            return done
        result = await work(chit, key, req_hash)
        await session.commit()
        return result
    except IntegrityError:
        await _undo(session, user)
        if (ev := await _replay(session, key, req_hash)) is not None:
            return (ev.details or {}).get("id", chit_id)
        raise


async def _employee(session: AsyncSession, employee_id: int | None, errors: dict[str, str],
                    branch_id: int | None = None, field: str = "employee_id") -> Employee | None:
    return None if employee_id is None else await staff.chosen(session, employee_id, errors, branch_id=branch_id, field=field)


# ------------------------------------------------------------------ enrolment
def _terms_snapshot(t: SchemeType, instalment: Decimal, adjustments: list[dict]) -> dict:
    return {**_type_terms(t), "scheme_type_id": t.id, "scheme_name": t.name, "instalment": str(money(instalment)),
            "adjustments": adjustments}


async def enrol(session: AsyncSession, body: ChitCreate, actor: User, *, idempotency_key: str | None) -> tuple[int, bool]:
    """Enrol a customer in a scheme, once per key. Returns (chit id, replayed)."""
    key = sales.check_key(idempotency_key)
    req_hash = _hash("enrolled", None, body)
    if (ev := await _replay(session, key, req_hash)) is not None:
        return ev.chit_id, True
    try:
        if await session.get(SchemeType, body.scheme_type_id) is None:
            raise ValidationError("Choose a scheme type.", details={"field_errors": {"scheme_type_id": "Choose a scheme type."}})
        await lock_row(session, SchemeType, body.scheme_type_id)
        if (ev := await _replay(session, key, req_hash)) is not None:
            done = ev.chit_id                                   # read before the rollback expires ``ev``
            await _undo(session, actor)
            return done, True
        t = (await session.execute(select(SchemeType).where(SchemeType.id == body.scheme_type_id)
                                   .execution_options(populate_existing=True))).scalar_one()
        bid = await branches.new_work_id(session)
        party = await sales.load_party(session, sales.CUSTOMER, body.customer_id, None)
        today = business_today()
        enrol_date = body.enrol_date or today
        errors: dict[str, str] = {}
        if t.status != ACTIVE:
            errors["scheme_type_id"] = f"Scheme type {t.name} is {t.status}: it takes no new enrolments."
        if not (t.min_due <= body.instalment <= t.max_due):
            errors["instalment"] = f"The instalment must be between ₹{money(t.min_due)} and ₹{money(t.max_due)}."
        if enrol_date > today:
            errors["enrol_date"] = "The enrolment date cannot be after today."
        elif enrol_date < today and not has(actor, "scheme:import"):
            errors["enrol_date"] = "An earlier enrolment date (an existing chit) needs the permission scheme:import."
        employee = await _employee(session, body.employee_id, errors)
        raise_field_errors(errors, "Cannot enrol: ")
        top = int((await session.execute(select(func.coalesce(func.max(SchemeChit.serial), 0))
                                         .where(SchemeChit.group_code == t.group_code))).scalar_one())
        if top >= SERIAL_MAX:
            raise ConflictError(f"Group {t.group_code} has used all {SERIAL_MAX:,} Chit IDs. Create a new scheme type "
                                "with another Group Code.")
        serial = top + 1
        ps = await _purities(session, (a.purity_id for a in t.adjustments))
        adj = [{**_adj_terms(a), "purity_label": ps[a.purity_id].label if a.purity_id in ps else "",
                "purity_value": str(ps[a.purity_id].value) if a.purity_id in ps else "0"} for a in t.adjustments]
        chit = SchemeChit(
            chit_no=(await numbers.letter(session)) + rules.chit_no(t.group_code, serial), group_code=t.group_code, serial=serial, scheme_type_id=t.id,
            scheme_name=t.name, branch_id=bid, customer_id=party.id, customer_name=party.name,
            customer_mobile=party.mobile, customer_address=party.address,
            employee_id=employee.id if employee else None, employee_name=employee.name if employee else "",
            enrol_date=enrol_date, maturity_date=rules.maturity_date(enrol_date, t.months),
            enrolment_type=body.enrolment_type or "New", collection_type=body.collection_type or "Direct",
            kind=t.kind, months=t.months, instalment=money(body.instalment), bonus_type=t.bonus_type,
            bonus_value=t.bonus_value, late_rule=t.late_rule, late_days=t.late_days,
            adjustment_type=t.adjustment_type, waive_purchase_wastage=t.waive_purchase_wastage,
            refund_allowed=t.refund_allowed, terms=_terms_snapshot(t, body.instalment, adj),
            credibility=body.credibility, status=CHIT_ACTIVE, source_ref=body.source_ref, remark=body.remark,
            created_by=actor.id, updated_by=actor.id)
        session.add(chit)
        await session.flush()
        for a, snap in zip(t.adjustments, adj):
            session.add(SchemeChitAdjustment(
                chit_id=chit.id, purity_id=a.purity_id, purity_label=snap["purity_label"],
                purity_value=Decimal(snap["purity_value"]), wastage_charge=a.wastage_charge,
                wastage_charge_type=a.wastage_charge_type, mc_charge=a.mc_charge, mc_charge_type=a.mc_charge_type))
        await _event(session, chit, "enrolled", actor.id, key=key, req_hash=req_hash, details={
            "id": chit.id, "customer": chit.customer_name, "scheme": t.name, "instalment": str(chit.instalment),
            "enrol_date": enrol_date.isoformat()})
        await session.commit()
        return chit.id, False
    except IntegrityError:
        await _undo(session, actor)
        if (ev := await _replay(session, key, req_hash)) is not None:
            return ev.chit_id, True
        raise


async def update_chit(session: AsyncSession, chit_id: int, body: ChitUpdate, actor: User, *, key: str | None) -> int:
    async def work(chit: SchemeChit, k, h):
        errors: dict[str, str] = {}
        kept = body.employee_id is not None and body.employee_id == chit.employee_id      # the saved one stays, also after they left
        employee = None if kept else await _employee(session, body.employee_id, errors, chit.branch_id)
        raise_field_errors(errors, "Cannot save: ")
        before = {f: getattr(chit, f) for f in ("employee_name", "enrolment_type", "collection_type", "source_ref", "remark")}
        if not kept:
            chit.employee_id = employee.id if employee else None
            chit.employee_name = employee.name if employee else ""
        for f in ("enrolment_type", "collection_type", "source_ref", "remark"):
            setattr(chit, f, getattr(body, f))
        after = {f: getattr(chit, f) for f in before}
        await _event(session, chit, "edited", actor.id, key=k, req_hash=h, details={
            "id": chit.id, "changes": {f: [before[f], after[f]] for f in before if before[f] != after[f]}})
        return chit.id
    return await _write(session, chit_id, "edited", body, actor, key, work)


async def set_credibility(session: AsyncSession, chit_id: int, body: CredibilityIn, actor: User, *, key: str | None) -> int:
    async def work(chit: SchemeChit, k, h):
        old = chit.credibility
        chit.credibility = body.credibility
        await _event(session, chit, "credibility", actor.id, key=k, req_hash=h, reason=body.reason,
                     details={"id": chit.id, "from": old, "to": body.credibility})
        return chit.id
    return await _write(session, chit_id, "credibility", body, actor, key, work)


async def set_due_offset(session: AsyncSession, chit_id: int, body: DueOffsetIn, actor: User, *, key: str | None) -> int:
    """Update Due No: the dues an existing chit had settled before its first payment recorded here."""
    async def work(chit: SchemeChit, k, h):
        _require_active(chit, "its due number cannot change")
        paid = await _dues_recorded(session, chit.id)
        if body.due_offset + paid > chit.months:
            raise ValidationError(f"{body.due_offset} earlier dues + {paid} recorded here would exceed the "
                                  f"{chit.months} months of the chit.", details={"field": "due_offset"})
        old = chit.due_offset
        chit.due_offset = body.due_offset
        await _event(session, chit, "due_updated", actor.id, key=k, req_hash=h, reason=body.reason,
                     details={"id": chit.id, "from": old, "to": body.due_offset})
        return chit.id
    return await _write(session, chit_id, "due_updated", body, actor, key, work)


async def cancel_chit(session: AsyncSession, chit_id: int, reason: str, actor: User, *, key: str | None) -> int:
    """Cancel an enrolment made by mistake: only while it has no active payment."""
    async def work(chit: SchemeChit, k, h):
        _require_active(chit, "it cannot be cancelled")
        if await _dues_recorded(session, chit.id):
            raise ConflictError(f"Chit {chit.chit_no} has payments. Void them first (if they were entered by "
                                "mistake); a chit with money is closed, never cancelled.")
        chit.status = CHIT_CANCELLED
        chit.cancel_reason = reason
        chit.cancelled_at = dt.datetime.now(dt.timezone.utc)
        chit.cancelled_by = actor.id
        await _event(session, chit, "cancelled", actor.id, key=k, req_hash=h, reason=reason, details={"id": chit.id})
        return chit.id
    return await _write(session, chit_id, "cancelled", ReasonIn(reason=reason), actor, key, work)


def _require_active(chit: SchemeChit, what: str) -> None:
    if chit.status != CHIT_ACTIVE:
        raise ConflictError(f"Chit {chit.chit_no} is {chit.status}; {what}.")


# ------------------------------------------------------------------ payments
async def _dues_recorded(session: AsyncSession, chit_id: int, *, without: int | None = None) -> int:
    stmt = select(func.coalesce(func.sum(SchemePayment.instalments), 0)).where(
        SchemePayment.chit_id == chit_id, SchemePayment.status == PAY_ACTIVE)
    if without is not None:
        stmt = stmt.where(SchemePayment.id != without)
    return int((await session.execute(stmt)).scalar_one())


async def _figures(session: AsyncSession, chit: SchemeChit, body, actor: User, entry_kind: str, today: dt.date,
                   errors: dict[str, str], *, old: SchemePayment | None = None) -> dict:
    """Check one version of a receipt; returns its figures."""
    day = body.payment_date or today
    if body.mode not in sales.MONEY_MODES:
        errors["mode"] = f"Choose a payment mode: {', '.join(sales.MONEY_MODES)}."
    if day > today:
        errors["payment_date"] = "The payment date cannot be after today."
    elif day < chit.enrol_date:
        errors["payment_date"] = f"The payment date cannot be before the enrolment ({chit.enrol_date:%d-%m-%Y})."
    elif entry_kind == CURRENT and day != today:
        errors["payment_date"] = "A current payment is dated today. Choose 'Late entry' for money received earlier."
    elif entry_kind == LATE and day >= today:
        errors["payment_date"] = "A late entry is for money received on an earlier date."
    if (e := rules.instalment_error(body.amount, chit.instalment, body.instalments)):
        errors["amount"] = e
    recorded = await _dues_recorded(session, chit.id, without=old.id if old else None)
    if chit.due_offset + recorded + body.instalments > chit.months:
        left = chit.months - chit.due_offset - recorded
        errors["instalments"] = (f"Only {left} of the {chit.months} instalments are still open." if left > 0
                                 else "Every instalment of this chit is already paid.")
    kept = old is not None and body.agent_id is not None and body.agent_id == old.agent_id        # a correction may keep who is on it
    agent = None if kept else await _employee(session, body.agent_id, errors, field="agent_id")
    rate = grams = None
    if chit.kind == WEIGHT:
        day_rate = await base_rate(session, day)
        rate = body.rate if body.rate is not None else day_rate
        if rate is None:
            errors["rate"] = f"No 99.9 silver rate is set for {day:%d-%m-%Y}: enter the rate."
        elif rate != day_rate and (old is None or rate != old.rate) and not has(actor, "scheme:rate_override"):
            errors["rate"] = (f"The rate of {day:%d-%m-%Y} is ₹{day_rate}; another rate needs the permission "
                              "scheme:rate_override." if day_rate is not None else
                              "Entering a rate on a day without a 99.9 rate needs the permission scheme:rate_override.")
        if body.grams is not None and entry_kind != IMPORTED:
            errors["grams"] = "Grams are calculated from the amount and the rate; only imported history keeps its own grams."
        if rate is not None:
            grams = body.grams if body.grams is not None else rules.grams_for(body.amount, rate)
    else:
        if body.rate is not None or body.grams is not None:
            errors["rate"] = "A Money scheme records no rate or grams."
    return {"payment_date": day, "instalments": body.instalments, "amount": money(body.amount),
            "rate": money(rate) if rate is not None else None, "grams": w3(grams) if grams is not None else None,
            "mode": body.mode, "reference": body.reference, "agent_id": old.agent_id if kept else agent.id if agent else None,
            "agent_name": old.agent_name if kept else agent.name if agent else "", "counter_no": body.counter_no,
            "collection_type": body.collection_type or "Direct", "remarks": body.remarks}


def _fig_text(f: dict) -> dict:
    return {k: (str(v) if isinstance(v, (Decimal, dt.date)) else v) for k, v in f.items()}


async def add_payment(session: AsyncSession, chit_id: int, body: PaymentIn, actor: User, *, key: str | None) -> int:
    """One receipt of one or more whole instalments. Returns the payment id."""
    if body.entry_kind == LATE:
        needs(actor, "scheme:backdate", "A late entry (money received on an earlier date)")
    if body.entry_kind == IMPORTED:
        needs(actor, "scheme:import", "Entering history from the old system")

    async def work(chit: SchemeChit, k, h):
        _require_active(chit, "it takes no payments")
        today = business_today()
        errors: dict[str, str] = {}
        f = await _figures(session, chit, body, actor, body.entry_kind, today, errors)
        raise_field_errors(errors, "Cannot save this payment: ")
        here = await branches.current_id(session)                      # any branch takes an instalment, with its own number
        await lock_row(session, Branch, here, "code")
        receipt_no = await numbers.issue(session, numbers.SCHEME_RECEIPT, today, here) if body.entry_kind != IMPORTED else None
        posting = {CURRENT: f["payment_date"], LATE: today, IMPORTED: None}[body.entry_kind]
        ev = await _event(session, chit, "payment", actor.id, key=k, req_hash=h, details={
            "receipt_no": receipt_no, "entry_kind": body.entry_kind, **_fig_text(f)})
        p = SchemePayment(receipt_no=receipt_no, chit_id=chit.id, event_id=ev.id, entry_kind=body.entry_kind,
                          entered_on=today, posting_date=posting, source_ref=body.source_ref, status=PAY_ACTIVE,
                          version=1, created_by=actor.id, **f)
        session.add(p)
        await session.flush()
        session.add(SchemePaymentVersion(payment_id=p.id, version=1, event_id=ev.id, reason="", created_by=actor.id, **f))
        ev.details = {**ev.details, "id": p.id}
        return p.id
    return await _write(session, chit_id, "payment", body, actor, key, work)


async def _payment(session: AsyncSession, payment_id: int) -> SchemePayment:
    p = await session.get(SchemePayment, payment_id)
    if p is None:
        raise NotFoundError("Payment not found.")
    return p


async def correct_payment(session: AsyncSession, payment_id: int, body: PaymentCorrect, actor: User, *,
                          key: str | None) -> int:
    """A new version of a receipt (the old one stays in its history). Not a cash movement: the
    Day Book shows the current version. The entry kind and the entry date never change."""
    p0 = await _payment(session, payment_id)

    async def work(chit: SchemeChit, k, h):
        p = (await session.execute(select(SchemePayment).where(SchemePayment.id == payment_id)
                                   .execution_options(populate_existing=True))).scalar_one()
        _require_active(chit, "its payments cannot change")
        if p.status != PAY_ACTIVE:
            raise ConflictError(f"Receipt {p.receipt_no or p.source_ref} is voided; it cannot change.")
        errors: dict[str, str] = {}
        if p.entry_kind == IMPORTED and body.payment_date > p.entered_on:
            errors["payment_date"] = "Imported history is dated before the day it was entered."
        f = await _figures(session, chit, body, actor, IMPORTED if p.entry_kind == IMPORTED else "corrected",
                           max(business_today(), p.entered_on), errors, old=p)
        if p.entry_kind == CURRENT and f["payment_date"] > p.entered_on:
            errors["payment_date"] = "A payment cannot be dated after the day it was entered."
        if p.entry_kind == LATE and f["payment_date"] >= p.entered_on:
            errors["payment_date"] = "A late entry is dated before the day it was entered."
        raise_field_errors(errors, "Cannot correct this payment: ")
        old = {k2: getattr(p, k2) for k2 in f}
        changes = {k2: [str(old[k2]) if old[k2] is not None else None, str(v) if v is not None else None]
                   for k2, v in f.items() if old[k2] != v}
        if not changes:
            raise ValidationError("Nothing was changed.")
        p.version += 1
        for k2, v in f.items():
            setattr(p, k2, v)
        if p.entry_kind == CURRENT:
            p.posting_date = p.payment_date
        ev = await _event(session, chit, "payment_corrected", actor.id, key=k, req_hash=h, reason=body.reason,
                          details={"id": p.id, "receipt_no": p.receipt_no, "version": p.version, "changes": changes})
        session.add(SchemePaymentVersion(payment_id=p.id, version=p.version, event_id=ev.id, reason=body.reason,
                                         created_by=actor.id, **f))
        return p.id
    return await _write(session, p0.chit_id, f"correct:{payment_id}", body, actor, key, work)


async def void_payment(session: AsyncSession, payment_id: int, reason: str, actor: User, *, key: str | None) -> int:
    """Void a receipt entered by mistake (never received). It stays visible as Cancelled and leaves
    the Day Book; money actually paid back is a refund (Batch B), never a void."""
    p0 = await _payment(session, payment_id)

    async def work(chit: SchemeChit, k, h):
        p = (await session.execute(select(SchemePayment).where(SchemePayment.id == payment_id)
                                   .execution_options(populate_existing=True))).scalar_one()
        _require_active(chit, "its payments cannot change")
        if p.status != PAY_ACTIVE:
            raise ConflictError(f"Receipt {p.receipt_no or p.source_ref} is already voided.")
        p.status = PAY_CANCELLED
        p.cancel_reason = reason
        p.cancelled_at = dt.datetime.now(dt.timezone.utc)
        p.cancelled_by = actor.id
        await _event(session, chit, "payment_voided", actor.id, key=k, req_hash=h, reason=reason,
                     details={"id": p.id, "receipt_no": p.receipt_no, "amount": str(p.amount),
                              "grams": str(p.grams) if p.grams is not None else None})
        return p.id
    return await _write(session, p0.chit_id, f"void:{payment_id}", ReasonIn(reason=reason), actor, key, work)


# ------------------------------------------------------------------ gifts
async def issue_gift(session: AsyncSession, chit_id: int, body: GiftIn, actor: User, *, key: str | None) -> int:
    from app.modules.schemes import gifts                               # it uses the sales service, which uses schemes

    async def work(chit: SchemeChit, k, h):
        if chit.status == CHIT_CANCELLED:
            raise ConflictError(f"Chit {chit.chit_no} is cancelled.")
        today = business_today()
        day = body.issue_date or today
        errors: dict[str, str] = {}
        if day > today:
            errors["issue_date"] = "The issue date cannot be after today."
        elif day < chit.enrol_date:
            errors["issue_date"] = "The issue date cannot be before the enrolment."
        employee = await _employee(session, body.employee_id, errors)
        g = await gifts.build(session, body, day=day, employee=employee, actor=actor, errors=errors, chit_id=chit.id,
                              recipient_name=(chit.customer_name or "")[:200])
        await _event(session, chit, "gift_issued", actor.id, key=k, req_hash=h, details=gifts.summary(g))
        return g.id
    if body.tag_number:
        await gifts.lock_source_of(session, body.tag_number)            # purchase -> chit -> piece
    return await _write(session, chit_id, "gift", body, actor, key, work)


async def cancel_gift(session: AsyncSession, gift_id: int, reason: str, actor: User, *, key: str | None) -> int:
    from app.modules.schemes import gifts                               # it uses the sales service, which uses schemes
    g0 = await session.get(SchemeGiftIssue, gift_id)
    if g0 is None or g0.chit_id is None:
        raise NotFoundError("Gift issue not found.")
    if g0.product_id is not None:
        await gifts.lock_source_of(session, (await session.execute(
            select(Product.tag_number).where(Product.id == g0.product_id))).scalar_one())

    async def work(chit: SchemeChit, k, h):
        g = (await session.execute(select(SchemeGiftIssue).where(SchemeGiftIssue.id == gift_id)
                                   .execution_options(populate_existing=True))).scalar_one()
        await gifts.withdraw(session, g, reason, actor.id)
        await _event(session, chit, "gift_cancelled", actor.id, key=k, req_hash=h, reason=reason,
                     details={"id": g.id, "item": g.item, "quantity": g.quantity})
        return g.id
    return await _write(session, g0.chit_id, f"gift_cancel:{gift_id}", ReasonIn(reason=reason), actor, key, work)


# ------------------------------------------------------------------ reading
def _paid_sq(col):
    return (select(func.coalesce(func.sum(col), 0)).where(SchemePayment.chit_id == SchemeChit.id,
                                                          SchemePayment.status == PAY_ACTIVE)
            .correlate(SchemeChit).scalar_subquery())


def _overdue(chit: SchemeChit, dues_paid: int, today: dt.date) -> int:
    n = 0
    for k in range(dues_paid + 1, chit.months + 1):
        if rules.due_date(chit.enrol_date, k) < today:
            n += 1
        else:
            break
    return n


def _progress(chit: SchemeChit, dues_paid: int, overdue: int, today: dt.date, closed: tuple[str, str] | None = None) -> str:
    if chit.status != CHIT_ACTIVE:
        return closed[1] if closed else chit.status.title()
    complete, matured = dues_paid >= chit.months, today >= chit.maturity_date
    if complete and matured:
        return "Matured – ready to close"
    if complete:
        return "Fully paid – awaiting maturity"
    open_ = chit.months - dues_paid
    if matured:
        return f"Maturity reached – {open_} due{'s' if open_ > 1 else ''} open"
    return f"Overdue {overdue}" if overdue else "On schedule"


async def _sums(session: AsyncSession, chit_ids: list[int]) -> dict[int, tuple[int, Decimal, Decimal]]:
    """(dues, principal, grams) of each chit's active payments."""
    if not chit_ids:
        return {}
    P = SchemePayment
    rows = (await session.execute(select(P.chit_id, func.sum(P.instalments), func.sum(P.amount),
                                         func.coalesce(func.sum(P.grams), 0))
                                  .where(P.chit_id.in_(chit_ids), P.status == PAY_ACTIVE).group_by(P.chit_id))).all()
    return {r[0]: (int(r[1]), Decimal(r[2]), Decimal(r[3])) for r in rows}


async def _gift_ids(session: AsyncSession, chit_ids: list[int]) -> set[int]:
    if not chit_ids:
        return set()
    return set((await session.execute(select(SchemeGiftIssue.chit_id).where(
        SchemeGiftIssue.chit_id.in_(chit_ids), SchemeGiftIssue.status == GIFT_ISSUED))).scalars())


def _row(chit: SchemeChit, dues: int, principal, grams, gifted: bool, today: dt.date,
         closed: tuple[str, str] | None = None) -> dict:
    paid = chit.due_offset + dues
    overdue = _overdue(chit, paid, today)
    return dict(
        id=chit.id, chit_no=chit.chit_no, group_code=chit.group_code, scheme_type_id=chit.scheme_type_id,
        scheme_name=chit.scheme_name, kind=chit.kind, adjustment_type=chit.adjustment_type,
        customer_id=chit.customer_id, customer_name=chit.customer_name, customer_mobile=chit.customer_mobile,
        employee_name=chit.employee_name, enrol_date=chit.enrol_date, maturity_date=chit.maturity_date,
        months=chit.months, instalment=money(chit.instalment), dues_paid=paid, dues_overdue=overdue,
        overdue_amount=money(chit.instalment * overdue),
        principal=money(principal), grams=w3(grams) if chit.kind == WEIGHT else None,
        credibility=chit.credibility, collection_type=chit.collection_type, status=chit.status,
        progress=_progress(chit, paid, overdue, today, closed), gift_status="Issued" if gifted else "Not issued",
        disb_no=closed[0] if closed else "",
        source_ref=chit.source_ref or "", created_at=chit.created_at)


async def list_chits(session: AsyncSession, params: ListParams, *, status: str | None = None,
                     scheme_type_id: int | None = None, customer_id: int | None = None, kind: str | None = None,
                     employee_id: int | None = None, progress: str | None = None,
                     date_from: dt.date | None = None, date_to: dt.date | None = None,
                     maturity_from: dt.date | None = None, maturity_to: dt.date | None = None,
                     gift: str | None = None, here: tuple[int, ...] | None = None):
    """``here``: chits enrolled at these branches (the reports); None: of the whole shop, as on the Chits screen.
    ``progress``: overdue / awaiting (fully paid, not matured) / matured (ready to close) / maturity_passed
    (the maturity date is reached, whatever is still due). ``gift``: issued / pending (no gift issued)."""
    if date_from and date_to and date_from > date_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "date_from"})
    if maturity_from and maturity_to and maturity_from > maturity_to:
        raise ValidationError("From date must be on or before To date.", details={"field": "maturity_from"})
    C = SchemeChit
    today = business_today()
    dues = _paid_sq(SchemePayment.instalments)
    principal = _paid_sq(SchemePayment.amount)
    grams = _paid_sq(SchemePayment.grams)
    stmt = select(C)
    if here is not None:
        stmt = stmt.where(C.branch_id.in_(here))
    if status:
        stmt = stmt.where(C.status == status)
    for col, v in ((C.scheme_type_id, scheme_type_id), (C.customer_id, customer_id), (C.kind, kind),
                   (C.employee_id, employee_id)):
        if v:
            stmt = stmt.where(col == v)
    if date_from:
        stmt = stmt.where(C.enrol_date >= date_from)
    if date_to:
        stmt = stmt.where(C.enrol_date <= date_to)
    if maturity_from:
        stmt = stmt.where(C.maturity_date >= maturity_from)
    if maturity_to:
        stmt = stmt.where(C.maturity_date <= maturity_to)
    if gift:
        issued = select(SchemeGiftIssue.id).where(SchemeGiftIssue.chit_id == C.id, SchemeGiftIssue.status == GIFT_ISSUED).exists()
        stmt = stmt.where(issued if gift == "issued" else ~issued)
    paid = C.due_offset + dues
    if progress == "awaiting":
        stmt = stmt.where(C.status == CHIT_ACTIVE, paid >= C.months, C.maturity_date > today)
    elif progress == "matured":
        stmt = stmt.where(C.status == CHIT_ACTIVE, paid >= C.months, C.maturity_date <= today)
    elif progress == "maturity_passed":
        stmt = stmt.where(C.status == CHIT_ACTIVE, C.maturity_date <= today)
    elif progress == "overdue":
        # Due k falls on enrol + (k - 1) months: the next due is overdue when it is before today.
        ids = [r.id for r in (await session.execute(select(C.id, C.enrol_date, C.months, C.due_offset, dues.label("d"))
                                                    .where(C.status == CHIT_ACTIVE))).all()
               if r.due_offset + r.d < r.months and rules.due_date(r.enrol_date, r.due_offset + r.d + 1) < today]
        stmt = stmt.where(C.id.in_(ids or [0]))
    if params.search and params.search.strip():
        q = params.search
        stmt = stmt.where(or_(ilike(C.chit_no, q), ilike(C.customer_name, q), ilike(C.customer_mobile, q),
                              ilike(C.scheme_name, q), ilike(C.source_ref, q)))
        params = params.model_copy(update={"search": None})
    stmt = apply_list_query(
        stmt, {"chit_no": C.chit_no, "enrol_date": C.enrol_date, "maturity_date": C.maturity_date,
               "customer_name": C.customer_name, "scheme_name": C.scheme_name, "instalment": C.instalment,
               "employee_name": C.employee_name, "status": C.status, "credibility": C.credibility,
               "created_at": C.created_at, "customer_mobile": C.customer_mobile},
        params, tiebreak=C.id, sorts={"dues_paid": paid, "principal": principal, "grams": grams})
    if not params.sort_by:
        stmt = stmt.order_by(None).order_by(case((C.status == CHIT_ACTIVE, 0), else_=1), C.id.desc())
    page = await paginate(session, stmt, params.page, params.page_size)
    chits = list(page.items)
    sums = await _sums(session, [c.id for c in chits])
    gifted = await _gift_ids(session, [c.id for c in chits])
    from app.modules.schemes import closure
    closed = await closure.statuses(session, [c.id for c in chits if c.status != CHIT_ACTIVE])
    matching = stmt.with_only_columns(C.id).order_by(None)
    n, pr = (await session.execute(select(func.count(), func.coalesce(func.sum(principal), 0))
                                   .select_from(C).where(C.id.in_(matching)))).one()
    gr = (await session.execute(select(func.coalesce(func.sum(grams), 0)).select_from(C)
                                .where(C.id.in_(matching), C.kind == WEIGHT))).scalar_one()
    items = [ChitRow(**_row(c, *sums.get(c.id, (0, _ZERO, _ZERO)), c.id in gifted, today, closed.get(c.id)))
             for c in chits]
    return items, page.total, {"count": int(n), "principal": str(money(pr)), "grams": str(w3(gr))}


async def _chit(session: AsyncSession, chit_id: int) -> SchemeChit:
    c = await session.get(SchemeChit, chit_id)
    if c is None:
        raise NotFoundError("Chit not found.")
    return c


async def _payments(session: AsyncSession, chit_id: int) -> list[SchemePayment]:
    return list((await session.execute(select(SchemePayment).where(SchemePayment.chit_id == chit_id)
                                       .order_by(SchemePayment.payment_date, SchemePayment.id))).scalars())


def _dues_map(chit: SchemeChit, pays: list[SchemePayment]) -> dict[int, tuple[int, int]]:
    """Dues settled by each active payment, in payment order (the k-th instalment settles due k)."""
    out, n = {}, chit.due_offset
    for p in pays:
        if p.status == PAY_ACTIVE:
            out[p.id] = (n + 1, n + p.instalments)
            n += p.instalments
    return out


def _pay_out(p: SchemePayment, dues: dict, names: dict) -> PaymentOut:
    d = dues.get(p.id)
    return PaymentOut(
        id=p.id, receipt_no=p.receipt_no, chit_id=p.chit_id, payment_date=p.payment_date, entered_on=p.entered_on,
        posting_date=p.posting_date, entry_kind=p.entry_kind, instalments=p.instalments,
        due_from=d[0] if d else None, due_to=d[1] if d else None, amount=money(p.amount), rate=p.rate, grams=p.grams,
        mode=p.mode, reference=p.reference or "", agent_id=p.agent_id, agent_name=p.agent_name or "",
        counter_no=p.counter_no or "", collection_type=p.collection_type or "", remarks=p.remarks or "",
        source_ref=p.source_ref or "", status=p.status, version=p.version, cancel_reason=p.cancel_reason or "",
        created_by_name=names.get(p.created_by, ""), created_at=p.created_at)


async def detail(session: AsyncSession, chit_id: int) -> ChitDetail:
    chit = await _chit(session, chit_id)
    today = business_today()
    pays = await _payments(session, chit.id)
    active = [p for p in pays if p.status == PAY_ACTIVE]
    dues = _dues_map(chit, pays)
    principal = sum((p.amount for p in active), _ZERO)
    grams = sum((p.grams or _ZERO for p in active), _ZERO)
    gifts = list((await session.execute(select(SchemeGiftIssue).where(SchemeGiftIssue.chit_id == chit.id)
                                        .order_by(SchemeGiftIssue.id))).scalars())
    events = list((await session.execute(select(SchemeEvent).where(SchemeEvent.chit_id == chit.id)
                                         .order_by(SchemeEvent.event_no))).scalars())
    names = await sales.user_names(session, {*(p.created_by for p in pays), *(e.created_by for e in events)})
    from app.modules.schemes import closure
    disb, past = await closure.for_chit(session, chit)
    row = _row(chit, sum(p.instalments for p in active), principal, grams,
               any(g.status == GIFT_ISSUED for g in gifts), today,
               (disb.disb_no, disb.use_status) if disb else None)
    paid = row["dues_paid"]
    nxt = paid + 1 if paid < chit.months else None
    return ChitDetail(
        **row, customer_address=chit.customer_address, employee_id=chit.employee_id,
        enrolment_type=chit.enrolment_type, bonus_type=chit.bonus_type, bonus_value=w3(chit.bonus_value),
        late_rule=chit.late_rule, late_days=chit.late_days, waive_purchase_wastage=chit.waive_purchase_wastage,
        refund_allowed=chit.refund_allowed, due_offset=chit.due_offset, remark=chit.remark or "",
        receipts=len(active), rounding_bound=rules.rounding_bound(len(active)) if chit.kind == WEIGHT else None,
        next_due_no=nxt, next_due_date=rules.due_date(chit.enrol_date, nxt) if nxt else None,
        instalments_complete=paid >= chit.months, maturity_reached=today >= chit.maturity_date,
        adjustments=[_adj_out(a, label=a.purity_label, value=a.purity_value) for a in chit.adjustments],
        payments=[_pay_out(p, dues, names) for p in pays],
        gifts=[GiftOut(id=g.id, item=g.item, quantity=g.quantity, issue_date=g.issue_date,
                       employee_name=g.employee_name or "", remarks=g.remarks or "", status=g.status,
                       cancel_reason=g.cancel_reason or "", tagged=g.product_id is not None) for g in gifts],
        events=[EventOut(event_no=e.event_no, kind=e.kind, date=e.event_date, reason=e.reason or "",
                         details=e.details, actor_name=names.get(e.created_by, ""), created_at=e.created_at)
                for e in events],
        cancel_reason=chit.cancel_reason or "", disbursement=disb, past_disbursements=past)


async def payment_versions(session: AsyncSession, payment_id: int) -> list[PaymentVersionOut]:
    await _payment(session, payment_id)
    vs = list((await session.execute(select(SchemePaymentVersion).where(SchemePaymentVersion.payment_id == payment_id)
                                     .order_by(SchemePaymentVersion.version))).scalars())
    names = await sales.user_names(session, {v.created_by for v in vs})
    return [PaymentVersionOut(version=v.version, payment_date=v.payment_date, instalments=v.instalments,
                              amount=money(v.amount), rate=v.rate, grams=v.grams, mode=v.mode,
                              reference=v.reference or "", agent_name=v.agent_name or "", counter_no=v.counter_no or "",
                              collection_type=v.collection_type or "", remarks=v.remarks or "", reason=v.reason or "",
                              created_by_name=names.get(v.created_by, ""), created_at=v.created_at) for v in vs]


async def _seller(session: AsyncSession, branch_id: int) -> InvoiceSeller:
    g = (await print_settings.current(session, branch_id=branch_id))[0].general
    return InvoiceSeller(name=g.company_name, address=g.address, gstin=g.gstin)


async def show_rate(session: AsyncSession) -> bool:
    """Whether scheme prints show the silver rate (Bill Print Configuration, owner 2026-12-24). Print only."""
    return (await print_settings.current(session))[0].sections["scheme_silver_rate"]


async def receipt(session: AsyncSession, payment_id: int) -> PaymentReceipt:
    p = await _payment(session, payment_id)
    chit = await _chit(session, p.chit_id)
    pays = await _payments(session, chit.id)
    dues = _dues_map(chit, pays)
    # Totals up to and including this receipt (in payment order), as printed on the day.
    upto, principal, grams = [], _ZERO, _ZERO
    for q in pays:
        if q.status == PAY_ACTIVE:
            principal += q.amount
            grams += q.grams or _ZERO
        if q.id == p.id:
            break
    d = dues.get(p.id)
    return PaymentReceipt(
        seller=await _seller(session, p.branch_id), show_rate=await show_rate(session), receipt_no=p.receipt_no or p.source_ref or "", payment_id=p.id,
        status=p.status, chit_no=chit.chit_no, scheme_name=chit.scheme_name, kind=chit.kind,
        customer_name=chit.customer_name, customer_mobile=chit.customer_mobile,
        customer_address=chit.customer_address, payment_date=p.payment_date, entered_on=p.entered_on,
        entry_kind=p.entry_kind, instalments=p.instalments, due_from=d[0] if d else None, due_to=d[1] if d else None,
        months=chit.months, amount=money(p.amount), rate=p.rate, grams=p.grams, mode=p.mode,
        reference=p.reference or "", agent_name=p.agent_name or "", principal=money(principal),
        total_grams=w3(grams) if chit.kind == WEIGHT else None, dues_paid=(d[1] if d else chit.due_offset),
        maturity_date=chit.maturity_date, version=p.version, cancel_reason=p.cancel_reason or "")


def bonus_text(chit: SchemeChit) -> str:
    v = Decimal(chit.bonus_value)
    unit = "g" if chit.kind == WEIGHT else "₹"
    if chit.bonus_type == BONUS_NONE or v <= 0:
        return "No bonus"
    if chit.bonus_type == BONUS_FLAT:
        return f"{w3(v)} g" if chit.kind == WEIGHT else f"₹{money(v)}"
    if chit.bonus_type == BONUS_PERCENT:
        return f"{v.normalize():f} % of the {'grams' if unit == 'g' else 'principal'}"
    return f"{int(v)} instalment{'s' if v > 1 else ''}"


async def passbook(session: AsyncSession, chit_id: int) -> Passbook:
    chit = await _chit(session, chit_id)
    pays = await _payments(session, chit.id)
    dues = _dues_map(chit, pays)
    rows, amt, gr = [], _ZERO, _ZERO
    for p in pays:
        if p.status == PAY_ACTIVE:
            amt += p.amount
            gr += p.grams or _ZERO
        d = dues.get(p.id)
        rows.append(PassbookRow(receipt_no=p.receipt_no or p.source_ref or "—", payment_date=p.payment_date,
                                due_from=d[0] if d else None, due_to=d[1] if d else None, amount=money(p.amount),
                                rate=p.rate, grams=p.grams, mode=p.mode, status=p.status,
                                cumulative_amount=money(amt), cumulative_grams=w3(gr) if chit.kind == WEIGHT else None))
    paid = chit.due_offset + sum(p.instalments for p in pays if p.status == PAY_ACTIVE)
    return Passbook(seller=await _seller(session, chit.branch_id), show_rate=await show_rate(session), chit_no=chit.chit_no,
                    scheme_name=chit.scheme_name, kind=chit.kind,
                    adjustment_type=chit.adjustment_type, customer_name=chit.customer_name,
                    customer_mobile=chit.customer_mobile, customer_address=chit.customer_address,
                    enrol_date=chit.enrol_date, maturity_date=chit.maturity_date, months=chit.months,
                    instalment=money(chit.instalment), bonus_text=bonus_text(chit), status=chit.status, rows=rows,
                    principal=money(amt), grams=w3(gr) if chit.kind == WEIGHT else None, dues_paid=paid,
                    printed_on=business_today())


async def chits_of_customer(session: AsyncSession, customer_id: int) -> list[ChitRow]:
    rows, _, _ = await list_chits(session, ListParams(page=1, page_size=200), customer_id=customer_id)
    return rows
