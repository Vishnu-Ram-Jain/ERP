"""Coupon lots: generating them, and reading lots and coupons (docs/COUPON_MODULE.md).

Counts, "Valid" and "Expired" are worked out from the coupons on every read; nothing derived is stored.
"""
import datetime as dt
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import and_, case, func, insert, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today, business_tz
from app.common.list_query import SortParams, ilike, order_for, user_name_of
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import raise_field_errors
from app.core.exceptions import NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.branches.models import Branch
from app.modules.coupons import codes
from app.modules.coupons.models import (
    IN_PRINT, PRINT, PRINTED, REPRINT, UNPRINTED, Coupon, CouponLot, CouponLotTerms, CouponPrintItem,
    CouponPrintRequest, CouponRedemption,
)
from app.modules.coupons.schemas import (
    CodeFormat, Counts, CouponList, CouponOut, HistoryEntry, LotDetail, LotIn, LotList, LotOut, PrintBrief, TermsGroup,
    TermsIn, TermsVersion,
)
from app.modules.instance import numbers
from app.modules.sales.models import Sale
from app.modules.sales.service import IdempotencyConflictError, check_key, request_hash, user_names

LOT, COUPON = "coupon_lot", "coupon"          # audit entity types
REFUSED = "coupon.refused"                    # audit action: a code typed on a bill that could not be used
MAX_KEY = 80
NOT_OPENED, WAITING, CLOSED = "not_opened", "waiting", "closed"       # what became of a print request


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def key_checked(key: str | None) -> str:
    key = check_key(key)
    if len(key) > MAX_KEY:
        raise ValidationError(f"Idempotency-Key must be at most {MAX_KEY} characters.")
    return key


async def replay(session: AsyncSession, model, key: str, req_hash: str, actor: int, by: str, **same) -> int | None:
    """The id of what this key saved before; refused when the key was used for something else."""
    row = (await session.execute(select(model).where(model.idempotency_key == key))).scalar_one_or_none()
    if row is None:
        return None
    if any(getattr(row, k) != v for k, v in {"request_hash": req_hash, by: actor, **same}.items()):
        raise IdempotencyConflictError("This Idempotency-Key was already used for a different request. Nothing was saved.")
    return row.id


# ================================================================= rules
def check_terms(body: TermsIn, today: dt.date, current: CouponLotTerms | None = None) -> None:
    errors: dict[str, str] = {}
    if body.amount <= 0:
        errors["amount"] = "The amount must be greater than 0."
    if body.min_bill is not None and body.min_bill <= 0:
        errors["min_bill"] = "The minimum bill must be greater than 0, or left empty."
    kept = current is not None and current.valid_from == body.valid_from
    if body.valid_from < today and not kept:
        errors["valid_from"] = "The start date cannot be before today."
    if body.valid_until < body.valid_from:
        errors["valid_until"] = "The expiry date cannot be before the start date."
    elif body.valid_until < today:
        errors["valid_until"] = "The expiry date cannot be before today."
    raise_field_errors(errors)


def snapshot(terms) -> dict:
    return {"amount": str(money(terms.amount)), "min_bill": None if terms.min_bill is None else str(money(terms.min_bill)),
            "valid_from": terms.valid_from.isoformat(), "valid_until": terms.valid_until.isoformat(),
            "description": terms.description}


def print_state(r) -> str:
    return CLOSED if r.outcome_at else WAITING if r.handed_over_at else NOT_OPENED


# ================================================================= generating
async def generate(session: AsyncSession, body: LotIn, actor: int, key: str | None) -> tuple[int, bool]:
    """The lot, its terms and all its coupons, saved together or not at all. Returns (lot id, replayed)."""
    key, req_hash = key_checked(key), request_hash(body)
    bid = await branches.current_id(session)
    await lock_row(session, Branch, bid, "code")        # one numbering writer at a time
    try:
        done = await replay(session, CouponLot, key, req_hash, actor, "created_by")
        if done is not None:
            await session.rollback()
            return done, True
        check_terms(body, business_today())
        fmt = await codes.in_use(session, actor)
        shape = CodeFormat.model_validate(fmt, from_attributes=True)
        await codes.check_room(session, shape, body.quantity)
        lot = CouponLot(lot_no=(await numbers.issue_code(session, numbers.COUPON_LOT))[0], branch_id=bid, all_branches=body.all_branches, quantity=body.quantity,
                        format_version_id=fmt.id, note=body.note, idempotency_key=key, request_hash=req_hash, created_by=actor)
        session.add(lot)
        await session.flush()
        terms = CouponLotTerms(lot_id=lot.id, version=1, amount=body.amount, min_bill=body.min_bill,
                               valid_from=body.valid_from, valid_until=body.valid_until, description=body.description,
                               created_by=actor)
        session.add(terms)
        await session.flush()
        drawn = await codes.draw(session, shape, body.quantity)
        await session.execute(insert(Coupon), [
            {"lot_id": lot.id, "serial": n, "terms_id": terms.id, "code": c, "code_key": codes.key_of(c),
             "print_state": UNPRINTED} for n, c in enumerate(drawn, 1)])
        await record_audit(session, actor_user_id=actor, action="coupon_lot.generate", entity_type=LOT, entity_id=lot.id,
                           after={"lot_no": lot.lot_no, "quantity": body.quantity, "format_version": fmt.version,
                                  "note": body.note, **snapshot(terms),
                                  **({} if body.all_branches else {"only_branch": bid})})
        lot_id = lot.id
        await session.commit()
        return lot_id, False
    except IntegrityError:
        await session.rollback()            # e.g. the same key committed first elsewhere
        done = await replay(session, CouponLot, key, req_hash, actor, "created_by")
        if done is not None:
            return done, True
        raise
    except Exception:
        await session.rollback()
        raise


# ================================================================= reading
async def lot_row(session: AsyncSession, lot_id: int) -> CouponLot:
    lot = (await session.execute(select(CouponLot).where(CouponLot.id == lot_id)
                                 .execution_options(populate_existing=True))).scalar_one_or_none()
    if lot is None:
        raise NotFoundError("Coupon lot not found")
    return lot


async def locked_lot(session: AsyncSession, lot_id: int) -> CouponLot:
    """Print, edit and cancel all start here, so they can never overlap."""
    await lock_row(session, CouponLot, lot_id)
    return await lot_row(session, lot_id)


async def used_on(session: AsyncSession, coupon_ids: list[int]) -> dict[int, str]:
    """The bills these coupons are in use on: {coupon id: "bill 2627-…"}; of a branch that is not the person's only its name.
    A use a cancelled bill gave back does not count."""
    own = await branches.own(session)
    return {c: f"bill {no}" if b in own else f"a bill of {name}" for c, no, b, name in (await session.execute(
        select(CouponRedemption.coupon_id, Sale.bill_no, Sale.branch_id, Branch.name).join(Sale, Sale.id == CouponRedemption.sale_id)
        .join(Branch, Branch.id == Sale.branch_id)
        .where(CouponRedemption.coupon_id.in_(coupon_ids), CouponRedemption.reversed_at.is_(None)))).tuples().all()}


@dataclass
class _Facts:
    counts: Counts = field(default_factory=Counts)
    terms: list[TermsGroup] = field(default_factory=list)
    status: str = ""


async def facts(session: AsyncSession, lot_ids: list[int], today: dt.date) -> dict[int, _Facts]:
    """Counts, terms in use and status of these lots, from two queries whatever their number."""
    out = {i: _Facts() for i in lot_ids}
    if not lot_ids:
        return out
    terms = {t.id: t for t in (await session.execute(select(CouponLotTerms).where(CouponLotTerms.lot_id.in_(lot_ids))
                                                     .order_by(CouponLotTerms.version.desc()))).scalars()}
    gone, used = Coupon.cancelled_at.is_not(None), CouponRedemption.id.is_not(None)
    rows = (await session.execute(
        select(Coupon.lot_id, Coupon.terms_id, Coupon.print_state, gone.label("gone"), used.label("used"),
               func.count().label("n"))
        .outerjoin(CouponRedemption, and_(CouponRedemption.coupon_id == Coupon.id, CouponRedemption.reversed_at.is_(None)))
        .where(Coupon.lot_id.in_(lot_ids))
        .group_by(Coupon.lot_id, Coupon.terms_id, Coupon.print_state, gone, used))).all()
    per_terms: dict[int, int] = defaultdict(int)
    alive: dict[int, bool] = defaultdict(bool)              # lots with a coupon that is not cancelled
    in_date: dict[int, bool] = defaultdict(bool)
    for r in rows:
        c, t = out[r.lot_id].counts, terms[r.terms_id]
        per_terms[r.terms_id] += r.n
        if r.gone:
            if r.print_state == PRINTED:
                c.printed += r.n
                c.cancelled_printed += r.n
            else:
                c.cancelled_unprinted += r.n
            continue
        alive[r.lot_id] = True
        in_date[r.lot_id] |= t.valid_until >= today
        if r.print_state == PRINTED:
            c.printed += r.n
            if r.used:
                c.redeemed += r.n
            elif t.valid_from <= today <= t.valid_until:
                c.valid += r.n
        elif r.print_state == IN_PRINT:
            c.waiting += r.n
        else:
            c.remaining += r.n
    for t in terms.values():
        if per_terms[t.id]:
            out[t.lot_id].terms.append(TermsGroup(
                id=t.id, version=t.version, amount=money(t.amount), min_bill=t.min_bill, valid_from=t.valid_from,
                valid_until=t.valid_until, description=t.description, count=per_terms[t.id]))
    for i, f in out.items():
        c = f.counts
        f.status = ("cancelled" if not alive[i] else "waiting" if c.waiting else "expired" if not in_date[i] else
                    "printed" if not c.remaining else "partly_printed" if c.printed else "unprinted")
    return out


def _lot_out(lot: CouponLot, f: _Facts, names: dict[int, str], places: dict[int, str]) -> dict:
    return {"only_branch": None if lot.all_branches else places[lot.branch_id],
            "id": lot.id, "lot_no": lot.lot_no, "quantity": lot.quantity, "counts": f.counts, "terms": f.terms,
            "status": f.status, "note": lot.note, "created_by_name": names.get(lot.created_by, ""),
            "created_at": lot.created_at}


async def _places(session: AsyncSession) -> dict[int, str]:
    return dict((await session.execute(select(Branch.id, Branch.name))).tuples().all())


def _count(*where):
    return select(func.count(Coupon.id)).where(Coupon.lot_id == CouponLot.id, *where).correlate(CouponLot).scalar_subquery()


def _newest(column):
    return (select(column).where(CouponLotTerms.lot_id == CouponLot.id).order_by(CouponLotTerms.version.desc()).limit(1)
            .correlate(CouponLot).scalar_subquery())


def lot_filters(search: str | None) -> list:
    """Lots whose number, note or offer contains the text."""
    if not search or not search.strip():
        return []
    return [or_(ilike(CouponLot.lot_no, search), ilike(CouponLot.note, search), CouponLot.id.in_(
        select(CouponLotTerms.lot_id).where(ilike(CouponLotTerms.description, search))))]


def on_days(column, date_from: dt.date | None, date_to: dt.date | None) -> list:
    """The timestamp falls on these days. Days are the shop's, timestamps UTC."""
    out = []
    if date_from:
        out.append(column >= dt.datetime.combine(date_from, dt.time.min, business_tz()))
    if date_to:
        out.append(column < dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time.min, business_tz()))
    return out


async def list_lots(session: AsyncSession, *, search: str | None, date_from: dt.date | None, date_to: dt.date | None,
                    page: int, page_size: int, sort: SortParams) -> LotList:
    where = [*lot_filters(search), *on_days(CouponLot.created_at, date_from, date_to)]
    total = (await session.execute(select(func.count(CouponLot.id)).where(*where))).scalar_one()
    alive = Coupon.cancelled_at.is_(None)
    order = order_for(sort, {
        "lot_no": CouponLot.id, "created_at": CouponLot.created_at, "quantity": CouponLot.quantity,
        "created_by_name": user_name_of(CouponLot.created_by), "amount": _newest(CouponLotTerms.amount),
        "valid_until": _newest(CouponLotTerms.valid_until), "description": _newest(CouponLotTerms.description),
        "printed": _count(Coupon.print_state == PRINTED), "remaining": _count(Coupon.print_state == UNPRINTED, alive),
        "cancelled": _count(~alive)}, [CouponLot.id.desc()], [CouponLot.id])
    lots = list((await session.execute(select(CouponLot).where(*where).order_by(*order)
                                       .limit(page_size).offset((page - 1) * page_size))).scalars())
    f = await facts(session, [x.id for x in lots], business_today())
    names, places = await user_names(session, {x.created_by for x in lots}), await _places(session)
    return LotList(items=[LotOut(**_lot_out(x, f[x.id], names, places)) for x in lots], total=total, page=page, page_size=page_size)


async def print_counts(session: AsyncSession, lot_id: int) -> tuple[int, bool]:
    """(coupons Edit and Cancel remaining would touch, a print dialog was opened and nobody answered). A print whose
    dialog never opened does not stand in the way: it is closed first."""
    not_opened = (select(CouponPrintItem.coupon_id).join(CouponPrintRequest,
                                                         CouponPrintRequest.id == CouponPrintItem.request_id)
                  .where(CouponPrintRequest.lot_id == lot_id, CouponPrintItem.result.is_(None),
                         CouponPrintRequest.kind == PRINT, CouponPrintRequest.handed_over_at.is_(None)))
    free = case((Coupon.print_state == UNPRINTED, 1), (Coupon.id.in_(not_opened), 1), else_=0)
    opened = case((Coupon.print_state == IN_PRINT, 1), else_=0)
    n, waiting = (await session.execute(select(func.coalesce(func.sum(free), 0), func.coalesce(func.sum(opened), 0)).where(
        Coupon.lot_id == lot_id, Coupon.cancelled_at.is_(None)))).one()
    unopened = (await session.execute(select(func.count()).select_from(not_opened.subquery()))).scalar_one()
    return int(n), int(waiting) > unopened


async def detail(session: AsyncSession, lot_id: int) -> LotDetail:
    lot = await lot_row(session, lot_id)
    f = (await facts(session, [lot.id], business_today()))[lot.id]
    history = list((await session.execute(select(CouponLotTerms).where(CouponLotTerms.lot_id == lot.id)
                                          .order_by(CouponLotTerms.version.desc()))).scalars())
    prints = list((await session.execute(select(CouponPrintRequest).where(CouponPrintRequest.lot_id == lot.id)
                                         .order_by(CouponPrintRequest.id.desc()))).scalars())
    came_out = dict((await session.execute(
        select(CouponPrintItem.request_id, func.count()).join(CouponPrintRequest)
        .where(CouponPrintRequest.lot_id == lot.id, CouponPrintItem.result == PRINTED)
        .group_by(CouponPrintItem.request_id))).all())
    names = await user_names(session, {lot.created_by} | {t.created_by for t in history}
                             | {u for p in prints for u in (p.requested_by, p.outcome_by)})
    changeable, waiting = await print_counts(session, lot.id)
    first = (await session.execute(select(Coupon.code).where(Coupon.lot_id == lot.id, Coupon.serial == 1))).scalar_one()
    return LotDetail(
        **_lot_out(lot, f, names, await _places(session)), changeable=changeable, waiting_answer=waiting, code_example=codes.masked(first),
        terms_history=[TermsVersion(
            version=t.version, amount=money(t.amount), min_bill=t.min_bill, valid_from=t.valid_from,
            valid_until=t.valid_until, description=t.description, reason=t.reason,
            created_by_name=names.get(t.created_by, ""), created_at=t.created_at) for t in history],
        prints=[PrintBrief(
            id=p.id, kind=p.kind, quantity=p.quantity, state=print_state(p), printed=came_out.get(p.id, 0),
            reason=p.reason, note=p.outcome_note, requested_by_name=names.get(p.requested_by, ""),
            requested_at=p.requested_at, outcome_by_name=names.get(p.outcome_by, ""), outcome_at=p.outcome_at)
            for p in prints])


def coupon_status(c: Coupon, t: CouponLotTerms, today: dt.date, used: bool) -> str:
    return ("cancelled" if c.cancelled_at else "redeemed" if used else "waiting" if c.print_state == IN_PRINT else
            "expired" if t.valid_until < today else "unprinted" if c.print_state == UNPRINTED else
            "not_started" if t.valid_from > today else "valid")


async def list_coupons(session: AsyncSession, lot_id: int, *, state: str | None, full_codes: bool, page: int,
                       page_size: int, sort: SortParams) -> CouponList:
    await lot_row(session, lot_id)
    where = [Coupon.lot_id == lot_id]
    if state == "cancelled":
        where.append(Coupon.cancelled_at.is_not(None))
    elif state:
        where += [Coupon.cancelled_at.is_(None), Coupon.print_state == state]
    total = (await session.execute(select(func.count(Coupon.id)).where(*where))).scalar_one()
    unanswered = select(CouponPrintItem.id).where(CouponPrintItem.coupon_id == Coupon.id,
                                                  CouponPrintItem.result.is_(None)).correlate(Coupon).exists()
    in_use = select(CouponRedemption.id).where(CouponRedemption.coupon_id == Coupon.id,
                                               CouponRedemption.reversed_at.is_(None)).correlate(Coupon).exists()
    order = order_for(sort, {
        # Sorting by code would give away the order of hidden codes.
        "serial": Coupon.serial, "code": Coupon.code if full_codes else None, "amount": CouponLotTerms.amount,
        "valid_until": CouponLotTerms.valid_until, "printed_at": Coupon.printed_at, "cancelled_at": Coupon.cancelled_at,
        "cancel_reason": Coupon.cancel_reason}, [], [Coupon.serial])
    rows = (await session.execute(
        select(Coupon, CouponLotTerms, unanswered, in_use).join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
        .where(*where).order_by(*order).limit(page_size).offset((page - 1) * page_size))).all()
    today = business_today()
    return CouponList(total=total, page=page, page_size=page_size, items=[CouponOut(
        id=c.id, serial=c.serial, code=c.code if full_codes else codes.masked(c.code), amount=money(t.amount),
        valid_from=t.valid_from, valid_until=t.valid_until, status=coupon_status(c, t, today, used), print_state=c.print_state,
        waiting=waiting, printed_at=c.printed_at, cancelled_at=c.cancelled_at, cancel_reason=c.cancel_reason)
        for c, t, waiting, used in rows])


async def coupon_row(session: AsyncSession, coupon_id: int) -> Coupon:
    c = (await session.execute(select(Coupon).where(Coupon.id == coupon_id)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if c is None:
        raise NotFoundError("Coupon not found")
    return c


async def history(session: AsyncSession, coupon_id: int) -> list[HistoryEntry]:
    """A coupon's life, oldest first. Every edit moves all unprinted coupons of the lot, so a coupon went through every
    terms version up to its own."""
    c = await coupon_row(session, coupon_id)
    lot = await lot_row(session, c.lot_id)
    versions = list((await session.execute(select(CouponLotTerms).where(CouponLotTerms.lot_id == lot.id)
                                           .order_by(CouponLotTerms.version))).scalars())
    own = next(t.version for t in versions if t.id == c.terms_id)
    prints = (await session.execute(select(CouponPrintRequest, CouponPrintItem.result)
                                    .join(CouponPrintItem, CouponPrintItem.request_id == CouponPrintRequest.id)
                                    .where(CouponPrintItem.coupon_id == c.id))).all()
    seen = [(lot.created_at, f"Generated in lot {lot.lot_no}", lot.created_by, "")]
    seen += [(t.created_at, f"Terms changed: ₹{money(t.amount):,}, valid {t.valid_from:%d-%m-%Y} to {t.valid_until:%d-%m-%Y}",
              t.created_by, t.reason) for t in versions if 1 < t.version <= own]
    for r, result in prints:
        seen.append((r.requested_at, "Reprint requested" if r.kind == REPRINT else "Print requested", r.requested_by, r.reason))
        if r.outcome_at:
            seen.append((r.outcome_at, "Printed: confirmed" if result == PRINTED else "Did not print", r.outcome_by,
                         "" if result == PRINTED else r.outcome_note))
    for u, bill_no, customer, employee in (await session.execute(
            select(CouponRedemption, Sale.bill_no, Sale.party_name, Sale.employee_name).join(Sale, Sale.id == CouponRedemption.sale_id)
            .where(CouponRedemption.coupon_id == c.id))).all():
        seen.append((u.redeemed_at, f"Used on bill {bill_no}: ₹{money(u.amount):,} off ₹{money(u.eligible_amount):,}",
                     u.redeemed_by, f"{customer} · sold by {employee}" if employee else customer))
        if u.reversed_at:
            seen.append((u.reversed_at, f"Bill {bill_no} cancelled: the use was reversed", u.reversed_by, u.reversal_reason))
    if c.cancelled_at:
        seen.append((c.cancelled_at, "Cancelled", c.cancelled_by, c.cancel_reason))
    seen += [(a.created_at, "Refused on a bill", a.actor_user_id, a.after["reason"]) for a in (await session.execute(
        select(AuditLog).where(AuditLog.action == REFUSED, AuditLog.entity_type == COUPON, AuditLog.entity_id == c.id)
        .order_by(AuditLog.id))).scalars()]
    names = await user_names(session, {s[2] for s in seen})
    return [HistoryEntry(at=at, what=what, by=names.get(by, ""), note=note)
            for at, what, by, note in sorted(seen, key=lambda s: s[0])]
