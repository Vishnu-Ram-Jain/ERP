"""Printing coupons (docs/COUPON_MODULE.md section 4), by the method of Tag Printing.

The server records a print request, then that the page is about to open the print dialog (once, ever), then what a
person says came out of the printer. A browser cannot know that, so nothing counts as printed before the answer, and
until then the same coupons cannot be printed again, cancelled or edited, on any computer.
"""
import datetime as dt

from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today, business_tz
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.coupons.lots import LOT, NOT_OPENED, key_checked, locked_lot, lot_row, now, print_state, replay, used_on
from app.modules.coupons.models import (
    IN_PRINT, NOT_PRINTED, PRINT, PRINTED, REPRINT, UNPRINTED, Coupon, CouponLot, CouponLotTerms, CouponPrintItem,
    CouponPrintRequest,
)
from app.modules.coupons.schemas import (
    CouponDesign, DesignOut, OutcomeIn, PrintedValues, PrintIn, PrintItemOut, PrintPreview, PrintRequestOut,
)
from app.modules.print_settings import service as print_settings
from app.modules.print_settings.models import SALE_INVOICE, PrintSetting
from app.modules.sales.service import request_hash, user_names

DESIGN = "coupon"                                   # print_settings.document_type
NEVER_OPENED = "The print dialog was never opened."


# ================================================================= the design
async def _design_row(session: AsyncSession) -> PrintSetting | None:
    return (await session.execute(select(PrintSetting).where(PrintSetting.document_type == DESIGN, PrintSetting.scope == 0)
                                  .execution_options(populate_existing=True))).scalar_one_or_none()


async def design(session: AsyncSession) -> DesignOut:
    """The coupon design, with the shop name and logo of the Bill Print Configuration."""
    row = await _design_row(session)
    invoice, _, has_logo = await print_settings.current(session, SALE_INVOICE)
    return DesignOut(version=row.version if row else 0, defaults=CouponDesign(), shop_name=invoice.general.company_name,
                     has_logo=has_logo, design=CouponDesign.model_validate(row.settings) if row else CouponDesign())


async def save_design(session: AsyncSession, base_version: int, body: CouponDesign, actor: int) -> DesignOut:
    """A ``coupon`` row beside the invoice's in ``print_settings``; the invoice's row is not touched."""
    stale = ConflictError("The coupon design was changed by someone else since you opened it. Reload the page and make "
                          "your change again. Nothing was saved.")
    try:
        row = await _design_row(session)
        if row is not None:
            await lock_row(session, PrintSetting, row.id)
            row = await _design_row(session)
        version = row.version if row else 0
        if base_version != version:
            raise stale
        after, before = body.model_dump(mode="json"), row.settings if row else None
        if row is None:
            row = PrintSetting(document_type=DESIGN, settings=after, version=1, created_by=actor, updated_by=actor)
            session.add(row)
        else:
            row.settings, row.version, row.updated_by = after, version + 1, actor
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="coupon_design.update", entity_type="print_settings",
                           entity_id=row.id, before=before and {"settings": before, "version": version},
                           after={"settings": after, "version": version + 1, "document_type": DESIGN})
        await session.commit()
    except IntegrityError:                          # two first saves at once
        await session.rollback()
        raise stale from None
    except Exception:
        await session.rollback()
        raise
    return await design(session)


async def logo_path(session: AsyncSession) -> str:
    row = await print_settings.row(session, SALE_INVOICE)
    if row is None or not row.logo_path:
        raise NotFoundError("No logo has been uploaded.")
    return row.logo_path


# ================================================================= requests
def _values(lot: CouponLot, c: Coupon, t: CouponLotTerms) -> PrintedValues:
    return PrintedValues(code=c.code, lot_no=lot.lot_no, serial=c.serial, amount=money(t.amount), min_bill=t.min_bill,
                         issued_on=lot.created_at.astimezone(business_tz()).date(), valid_from=t.valid_from,
                         valid_until=t.valid_until, description=t.description)


async def _chosen(session: AsyncSession, lot: CouponLot, body: PrintIn) -> tuple[str, list[tuple[int, PrintedValues]]]:
    """Which coupons this print is for: the next unprinted ones, or the printed ones named for a reprint."""
    stmt = (select(Coupon, CouponLotTerms).join(CouponLotTerms, CouponLotTerms.id == Coupon.terms_id)
            .where(Coupon.lot_id == lot.id, Coupon.cancelled_at.is_(None)).order_by(Coupon.serial))
    if body.quantity is not None:
        kind = PRINT
        rows = (await session.execute(stmt.where(Coupon.print_state == UNPRINTED).limit(body.quantity))).all()
        if len(rows) < body.quantity:
            msg = f"Only {len(rows)} coupon{'' if len(rows) == 1 else 's'} of {lot.lot_no} can be printed now."
            raise ValidationError(msg, details={"field_errors": {"quantity": msg}})
    else:
        kind = REPRINT
        rows = (await session.execute(stmt.where(Coupon.print_state == PRINTED, Coupon.id.in_(body.coupon_ids)))).all()
        if len(rows) < len(body.coupon_ids):
            raise ConflictError("Only printed coupons of this lot that are not cancelled can be reprinted. "
                                "Reload the page.")
        if (await session.execute(select(CouponPrintItem.id).where(
                CouponPrintItem.coupon_id.in_(body.coupon_ids), CouponPrintItem.result.is_(None)).limit(1))).first():
            raise ConflictError("One of these coupons is in a print nobody has answered yet. Say what came out first.")
        if await used_on(session, body.coupon_ids):
            raise ConflictError("One of these coupons was already used on a bill, so it cannot be reprinted.")
    if any(t.valid_until < business_today() for _, t in rows):
        raise ValidationError("These coupons have expired. " + (
            "Change the expiry date first." if kind == PRINT else "An expired coupon cannot be reprinted."))
    return kind, [(c.id, _values(lot, c, t)) for c, t in rows]


async def preview(session: AsyncSession, lot_id: int, body: PrintIn) -> PrintPreview:
    """What Print would send now. Reads only: nothing is reserved until Print."""
    lot = await lot_row(session, lot_id)
    kind, items = await _chosen(session, lot, body)
    d = await design(session)
    return PrintPreview(lot_id=lot.id, lot_no=lot.lot_no, kind=kind, design=d.design, shop_name=d.shop_name,
                        items=[PrintItemOut(position=n, coupon_id=i, values=v) for n, (i, v) in enumerate(items, 1)])


async def create(session: AsyncSession, lot_id: int, body: PrintIn, actor: int, key: str | None) -> tuple[int, bool]:
    """Records the request and reserves its coupons. Returns (request id, replayed)."""
    key, req_hash = key_checked(key), request_hash(body)
    try:
        lot = await locked_lot(session, lot_id)
        done = await replay(session, CouponPrintRequest, key, req_hash, actor, "requested_by", lot_id=lot_id)
        if done is not None:
            await session.rollback()
            return done, True
        kind, items = await _chosen(session, lot, body)
        d = await design(session)
        r = CouponPrintRequest(
            lot_id=lot.id, kind=kind, quantity=len(items), design={**d.design.model_dump(), "shop_name": d.shop_name},
            design_version=d.version, reason=body.reason, idempotency_key=key, request_hash=req_hash,
            requested_by=actor, requested_at=now())
        session.add(r)
        await session.flush()
        await session.execute(insert(CouponPrintItem), [
            {"request_id": r.id, "position": n, "coupon_id": i, "printed_values": v.model_dump(mode="json")}
            for n, (i, v) in enumerate(items, 1)])
        if kind == PRINT:
            await _move(session, r.id, IN_PRINT, actor)
        await record_audit(session, actor_user_id=actor, action="coupon_print.request", entity_type=LOT,
                           entity_id=lot.id, after={"lot_no": lot.lot_no, "request_id": r.id, "kind": kind,
                                                    "reason": body.reason, "serials": [v.serial for _, v in items]})
        request_id = r.id
        await session.commit()
        return request_id, False
    except IntegrityError:
        await session.rollback()
        done = await replay(session, CouponPrintRequest, key, req_hash, actor, "requested_by", lot_id=lot_id)
        if done is not None:
            return done, True
        raise
    except Exception:
        await session.rollback()
        raise


async def _move(session: AsyncSession, request_id: int, state: str, actor: int, result: str | None = None) -> None:
    """Moves the request's coupons (those with ``result``) to a print state."""
    ids = select(CouponPrintItem.coupon_id).where(CouponPrintItem.request_id == request_id)
    if result:
        ids = ids.where(CouponPrintItem.result == result)
    at = now()
    await session.execute(update(Coupon).where(Coupon.id.in_(ids)).values(
        print_state=state, printed_at=at if state == PRINTED else None, updated_by=actor, updated_at=at)
        .execution_options(synchronize_session=False))


async def _row(session: AsyncSession, request_id: int) -> CouponPrintRequest:
    r = (await session.execute(select(CouponPrintRequest).where(CouponPrintRequest.id == request_id)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if r is None:
        raise NotFoundError("Print request not found")
    return r


async def _locked(session: AsyncSession, request_id: int) -> tuple[CouponPrintRequest, CouponLot]:
    lot = await locked_lot(session, (await _row(session, request_id)).lot_id)
    r = await _row(session, request_id)
    if r.outcome_at is not None:
        raise ConflictError("What came out of the printer is already recorded for this print. Nothing was changed.")
    return r, lot


async def get(session: AsyncSession, request_id: int) -> PrintRequestOut:
    r = await _row(session, request_id)
    lot = await lot_row(session, r.lot_id)
    items = (await session.execute(select(CouponPrintItem).where(CouponPrintItem.request_id == r.id)
                                   .order_by(CouponPrintItem.position)
                                   .execution_options(populate_existing=True))).scalars()
    names = await user_names(session, {r.requested_by, r.outcome_by})
    saved = dict(r.design)
    shop_name = saved.pop("shop_name", "")
    return PrintRequestOut(
        id=r.id, lot_id=lot.id, lot_no=lot.lot_no, kind=r.kind, design=CouponDesign.model_validate(saved),
        shop_name=shop_name, state=print_state(r), reason=r.reason, note=r.outcome_note,
        requested_by_name=names.get(r.requested_by, ""), requested_at=r.requested_at, handed_over_at=r.handed_over_at,
        outcome_by_name=names.get(r.outcome_by, ""), outcome_at=r.outcome_at,
        items=[PrintItemOut(position=i.position, coupon_id=i.coupon_id, values=PrintedValues(**i.printed_values),
                            result=i.result) for i in items])


async def handover(session: AsyncSession, request_id: int, page_token: str, actor: int) -> None:
    """Recorded BEFORE the page opens the print dialog, once per request. The page that recorded it may ask again, in
    case the answer was lost; any other page is refused."""
    try:
        r, lot = await _locked(session, request_id)
        if r.handed_over_at is not None and r.page_token != page_token:
            raise ConflictError("The print dialog was already opened for these coupons. Say what came out of the printer.")
        if r.handed_over_at is None:
            printed = (await session.execute(select(CouponPrintItem.printed_values).where(
                CouponPrintItem.request_id == r.id))).scalars().all()
            if any(dt.date.fromisoformat(v["valid_until"]) < business_today() for v in printed):
                raise ConflictError("These coupons have expired since this print was prepared. Close it without printing.")
            r.page_token, r.handed_over_by, r.handed_over_at = page_token, actor, now()
            await record_audit(session, actor_user_id=actor, action="coupon_print.handover", entity_type=LOT,
                               entity_id=lot.id, after={"lot_no": lot.lot_no, "request_id": r.id, "quantity": r.quantity})
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def _close(session: AsyncSession, r: CouponPrintRequest, lot: CouponLot, failed: set[int], note: str,
                 actor: int) -> None:
    """The final answer. ``failed``: the positions that did not print. The caller holds the lot lock and commits."""
    items = (update(CouponPrintItem).where(CouponPrintItem.request_id == r.id)
             .execution_options(synchronize_session=False))
    if failed:
        await session.execute(items.where(CouponPrintItem.position.in_(failed)).values(result=NOT_PRINTED))
    if len(failed) < r.quantity:
        await session.execute(items.where(CouponPrintItem.position.not_in(failed)).values(result=PRINTED))
    if r.kind == PRINT:                             # a reprint changes no count: the coupon was printed before
        await _move(session, r.id, PRINTED, actor, PRINTED)
        await _move(session, r.id, UNPRINTED, actor, NOT_PRINTED)
    r.outcome_by, r.outcome_at, r.outcome_note = actor, now(), note
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="coupon_print.outcome", entity_type=LOT, entity_id=lot.id,
                       after={"lot_no": lot.lot_no, "request_id": r.id, "kind": r.kind, "note": note,
                              "printed": r.quantity - len(failed), "not_printed_positions": sorted(failed)})


async def outcome(session: AsyncSession, request_id: int, body: OutcomeIn, actor: int) -> None:
    """What a person says came out of the printer: once, for good."""
    try:
        r, lot = await _locked(session, request_id)
        opened = r.handed_over_at is not None
        if not opened and body.result != "none":
            raise ConflictError("The print dialog was never opened for these coupons, so none can have come out.")
        every = set(range(1, r.quantity + 1))
        failed = {"all": set(), "none": every, "some": set(body.not_printed)}[body.result]
        errors = {}
        if body.result == "some" and not (failed and failed < every):
            errors["not_printed"] = "Mark the coupons that did not print: at least one, and not all of them."
        if failed and opened and len(body.note) < 5:
            errors["note"] = "Say what happened (at least 5 characters)."
        if errors:
            raise ValidationError(" ".join(errors.values()), details={"field_errors": errors})
        await _close(session, r, lot, failed, body.note if opened else body.note or NEVER_OPENED, actor)
        await session.commit()
    except Exception:
        await session.rollback()
        raise


async def close_unopened(session: AsyncSession, lot: CouponLot, actor: int) -> None:
    """Closes first prints whose dialog never opened: nothing can have come out, so their coupons are free again.
    Refused while an opened one has no answer. The caller holds the lot lock and commits."""
    waiting = (await session.execute(select(CouponPrintRequest).where(
        CouponPrintRequest.lot_id == lot.id, CouponPrintRequest.kind == PRINT, CouponPrintRequest.outcome_at.is_(None))
        .execution_options(populate_existing=True))).scalars().all()
    if any(print_state(r) != NOT_OPENED for r in waiting):
        raise ConflictError(f"A print of {lot.lot_no} has no answer yet. Say what came out of the printer first. "
                            "Nothing was changed.")
    for r in waiting:
        await _close(session, r, lot, set(range(1, r.quantity + 1)), NEVER_OPENED, actor)
