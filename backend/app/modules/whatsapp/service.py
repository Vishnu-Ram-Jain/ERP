"""Send requests (plan §8, §13): what a bill's WhatsApp dialog shows, and queuing a send, retry or resend.

A request only records an attempt (``pending``) in its own short transaction; the worker does the rest. It never
touches Sales: the bill is only read. Refusals:

- 409: integration off or not configured; dealer or cancelled bill; an attempt in flight (naming who started it and
  when); an accepted attempt exists and ``kind`` is not ``resend``; the last attempt is Not confirmed and
  ``acknowledge_uncertain`` is missing; "No WhatsApp" on record and the number is not being saved.
- 422: invalid number, a retry that does not follow a failed or not-confirmed attempt.
- 403: ``resend`` without ``whatsapp:resend``; saving a number without the customer right.

WhatsApp History (phase 5, ``whatsapp_history:read``): every attempt by the day it was requested, paged and sorted
on the server; the exact PDF sent, or 410 once its file has expired.
"""
import datetime as dt
import hashlib
import json

from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common.dates import business_today, business_tz
from app.common.list_query import SortParams, ilike, order_for
from app.core.uploads import file_response
from app.core.config import settings as config
from app.core.exceptions import AppError, ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.branches import service as branches
from app.modules.coupons.lots import on_days
from app.modules.dashboard.service import check_period
from app.modules.customers.models import Customer
from app.modules.sales import service as sales
from app.modules.sales.models import Sale
from app.modules.sales.service import check_key
from app.modules.whatsapp import documents, numbers, phone, worker
from app.modules.whatsapp import settings as wa_settings
from app.modules.whatsapp.models import (
    ACCEPTED, DELIVERED, ENTERED, FAILED, IN_FLIGHT, MOBILE, PENDING, READ, RESEND, RETRY, SEND, SENT, STORED,
    UNCERTAIN, WhatsAppDocument, WhatsAppMessage,
)
from app.rbac.models import User

ENTITY = "whatsapp_message"
DONE = (ACCEPTED, SENT, DELIVERED, READ)            # WhatsApp has the message


class IdempotencyConflictError(ConflictError):
    code = "idempotency_conflict"


class GoneError(AppError):
    status_code = 410
    code = "gone"


def _can(codes: set[str], *wanted: str) -> bool:
    return "*" in codes or any(c in codes for c in wanted)


def can_view_bill(codes: set[str]) -> bool:
    return _can(codes, "sale:read", "sale:create")


def _local(t: dt.datetime | None) -> str:
    return t.astimezone(business_tz()).strftime("%d-%m-%Y %I:%M %p") if t else ""


def request_hash(sale_id: int, body) -> str:
    data = {"sale_id": sale_id, **body.model_dump(mode="json")}
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


async def attempts(session: AsyncSession, sale_id: int) -> list[tuple[WhatsAppMessage, str, WhatsAppDocument | None]]:
    by = aliased(User)
    rows = await session.execute(
        select(WhatsAppMessage, by.full_name, WhatsAppDocument)
        .join(by, by.id == WhatsAppMessage.requested_by)
        .outerjoin(WhatsAppDocument, WhatsAppDocument.id == WhatsAppMessage.document_id)
        .where(WhatsAppMessage.sale_id == sale_id).order_by(WhatsAppMessage.id)
        .execution_options(populate_existing=True))
    return [(m, name or "", d) for m, name, d in rows.all()]


def message_out(m: WhatsAppMessage, requested_by_name: str, doc: WhatsAppDocument | None, codes: set[str]) -> dict:
    full = _can(codes, "whatsapp:send", "customer:update")
    return {
        "id": m.id, "sale_id": m.sale_id, "bill_no": m.bill_no, "customer_id": m.customer_id,
        "customer_name": m.customer_name,
        "recipient": phone.display(m.recipient_e164) if full else phone.mask(m.recipient_e164),
        "recipient_source": m.recipient_source, "number_saved": m.number_saved, "kind": m.kind,
        "retry_of_id": m.retry_of_id, "acknowledged_uncertain": m.acknowledged_uncertain, "status": m.status,
        "failure_stage": m.failure_stage, "error_code": m.error_code, "error_title": m.error_title,
        "auto_attempts": m.auto_attempts, "next_attempt_at": m.next_attempt_at,
        "requested_by_name": requested_by_name, "requested_at": m.requested_at, "accepted_at": m.accepted_at,
        "sent_at": m.sent_at, "delivered_at": m.delivered_at, "read_at": m.read_at, "failed_at": m.failed_at,
        "document": None if doc is None else {
            "id": doc.id, "revision_no": doc.revision_no, "is_revised": doc.is_revised,
            "file_name": documents.file_name(doc), "size_bytes": doc.size_bytes, "page_count": doc.page_count,
            "created_at": doc.created_at, "file_expires_at": doc.file_expires_at,
            "file_available": doc.file_deleted_at is None},
    }


async def _suggestion(session: AsyncSession, customer: Customer) -> tuple[dict | None, bool]:
    """(suggestion, no_whatsapp): the saved WhatsApp number, else a valid registered mobile, else none."""
    now = await numbers.current(session, customer.id)
    if now is not None and now.no_whatsapp:
        return None, True
    if now is not None:
        return {"number": now.number_e164, "display": phone.display(now.number_e164), "source": STORED}, False
    mobile = phone.from_registered_mobile(customer.mobile)
    if mobile:
        return {"number": mobile, "display": phone.display(mobile), "source": MOBILE}, False
    return None, False


async def _customer(session: AsyncSession, customer_id: int) -> Customer:
    return (await session.execute(select(Customer).where(Customer.id == customer_id)
                                  .execution_options(populate_existing=True))).unique().scalar_one()


async def view(session: AsyncSession, sale_id: int, user: User) -> dict:
    """The bill's WhatsApp dialog: can it be sent, to which suggested number, and every attempt so far."""
    codes = user.effective_permission_codes
    if not can_view_bill(codes):
        raise PermissionDeniedError("Viewing this bill needs the right to view bills.")
    state = await wa_settings.state(session)
    reason = None
    try:
        sale = await documents.eligible_sale(session, sale_id)
    except documents.NotEligible as exc:
        reason, sale = str(exc), None
    if sale is None:
        sale = await sales.load(session, sale_id)          # the bill itself, for its number (404 if missing)
    if reason is None and not state["active"]:
        reason = "WhatsApp sending is switched off or not configured."
    rows = await attempts(session, sale_id)
    suggestion, no_whatsapp = (None, False)
    customer_id = sale.customer_id
    if customer_id:
        suggestion, no_whatsapp = await _suggestion(session, await _customer(session, customer_id))
    if not _can(codes, "whatsapp:send", "customer:update") and suggestion:
        suggestion = {**suggestion, "number": None, "display": phone.mask(suggestion["number"])}
    out = [message_out(m, name, d, codes) for m, name, d in rows]
    sent_doc = next((d for m, _, d in reversed(rows) if m.status in DONE and d is not None), None)
    changed = reason is None and sent_doc is not None and (await documents.bill_state(session, sale))[0] != sent_doc.bill_state
    any_rows = customer_id is not None and (await session.execute(
        select(numbers.Row.id).where(numbers.Row.customer_id == customer_id).limit(1))).first() is not None
    return {
        "sale_id": sale.id, "bill_no": sale.bill_no, "bill_date": sale.bill_date, "customer_id": customer_id,
        "customer_name": sale.party_name, "eligible": reason is None, "reason": reason,
        "delivery_status": state["webhooks_active"], "suggestion": suggestion, "no_whatsapp": no_whatsapp,
        "can_send": _can(codes, "whatsapp:send"), "can_resend": _can(codes, "whatsapp:resend"),
        "can_save_number": _can(codes, "customer:update") or (not any_rows and _can(codes, "customer:create")),
        "accepted": any(m.status in DONE for m, _, _ in rows), "changed_since_sent": changed,
        "in_flight": next((o for o in out if o["status"] in IN_FLIGHT), None),
        "attempts": out,
    }


async def request_send(session: AsyncSession, sale_id: int, body, user: User, *, idempotency_key: str | None) -> dict:
    """Record a send, retry or resend attempt (``pending``). The worker renders, uploads and sends it."""
    key = check_key(idempotency_key)
    codes = user.effective_permission_codes
    if not can_view_bill(codes):
        raise PermissionDeniedError("Sending a bill needs the right to view bills.")
    req_hash = request_hash(sale_id, body)
    replay = (await session.execute(select(WhatsAppMessage).where(WhatsAppMessage.idempotency_key == key))
              ).scalar_one_or_none()
    if replay is not None:
        if replay.requested_by != user.id or replay.request_hash != req_hash:
            raise IdempotencyConflictError("This request key was already used for a different request. Nothing was "
                                           "sent by this request.")
        return await one(session, replay.id, user)

    if body.kind == RESEND and not _can(codes, "whatsapp:resend"):
        raise PermissionDeniedError("Sending an invoice again after WhatsApp accepted it needs the resend right.")
    if not (await wa_settings.state(session))["active"]:
        raise ConflictError("WhatsApp sending is switched off or not configured.")
    try:
        sale = await documents.eligible_sale(session, sale_id)
    except documents.NotEligible as exc:
        raise ConflictError(str(exc)) from None
    number = phone.require(body.recipient, field="recipient")

    rows = await attempts(session, sale_id)
    flying = next(((m, name) for m, name, _ in rows if m.status in IN_FLIGHT), None)
    if flying:
        raise ConflictError(f"Already being sent by {flying[1] or 'another user'} at {_local(flying[0].requested_at)}.")
    accepted = any(m.status in DONE for m, _, _ in rows)
    last = rows[-1][0] if rows else None
    if body.kind == SEND and accepted:
        raise ConflictError("WhatsApp already accepted this invoice. Use Send again to send it once more.")
    if body.kind == RESEND and not accepted:
        raise ConflictError("WhatsApp has not accepted this invoice yet: use Send.")
    if body.kind == RETRY:
        if last is None or body.retry_of_id != last.id or last.status not in (FAILED, UNCERTAIN):
            raise ValidationError("A retry follows the bill's latest attempt, when it failed or was not confirmed.",
                                  details={"field": "retry_of_id"})
    elif body.retry_of_id is not None:
        raise ValidationError("Only a retry names an earlier attempt.", details={"field": "retry_of_id"})
    uncertain = last is not None and last.status == UNCERTAIN
    if uncertain and not body.acknowledge_uncertain:
        raise ConflictError("The last attempt was not confirmed: WhatsApp may already have it. Confirm that you want "
                            "to send it again.", details={"needs_acknowledgement": True})

    customer = await _customer(session, sale.customer_id)
    saved = await numbers.current(session, customer.id)
    if saved is not None and saved.no_whatsapp and not body.save_number:
        raise ConflictError("This customer is marked No WhatsApp. Save the number you are sending to, to change that.")
    if saved is not None and not saved.no_whatsapp and saved.number_e164 == number:
        source = STORED
    elif phone.from_registered_mobile(customer.mobile) == number:
        source = MOBILE
    else:
        source = ENTERED
    number_saved = False
    if body.save_number and source != STORED:
        await numbers.change(session, customer.id, action="set", number=number, source="send_dialog",
                             expected_current_id=saved.id if saved else None, actor=user.id, codes=codes,
                             source_sale_id=sale.id, commit=False)
        number_saved = True

    m = WhatsAppMessage(
        sale_id=sale.id, bill_no=sale.bill_no, customer_id=customer.id, customer_name=sale.party_name,
        recipient_e164=number, recipient_source=source, number_saved=number_saved, kind=body.kind,
        retry_of_id=body.retry_of_id, acknowledged_uncertain=bool(uncertain and body.acknowledge_uncertain),
        template_name=config.whatsapp_template_name.strip(),
        template_language=config.whatsapp_template_language.strip(),
        status=PENDING, next_attempt_at=None, requested_by=user.id, idempotency_key=key, request_hash=req_hash)
    session.add(m)
    try:
        await session.flush()
    except IntegrityError:                          # another employee queued this bill at the same moment
        await session.rollback()
        raise ConflictError("This invoice is already being sent by another user.") from None
    await record_audit(session, actor_user_id=user.id, action=f"whatsapp.{body.kind}_requested", entity_type=ENTITY,
                       entity_id=m.id, after={"sale_id": sale.id, "bill_no": sale.bill_no,
                                              "recipient": phone.mask(number), "source": source,
                                              "number_saved": number_saved, "retry_of_id": body.retry_of_id,
                                              "acknowledged_uncertain": m.acknowledged_uncertain})
    await session.commit()
    worker.wake()
    return await one(session, m.id, user)


async def one(session: AsyncSession, message_id: int, user: User) -> dict:
    """One attempt, for the dialog's polling."""
    codes = user.effective_permission_codes
    if not can_view_bill(codes):
        raise PermissionDeniedError("Viewing this bill needs the right to view bills.")
    by = aliased(User)
    row = (await session.execute(
        select(WhatsAppMessage, by.full_name, WhatsAppDocument).join(by, by.id == WhatsAppMessage.requested_by)
        .outerjoin(WhatsAppDocument, WhatsAppDocument.id == WhatsAppMessage.document_id)
        .where(WhatsAppMessage.id == message_id).execution_options(populate_existing=True))).first()
    if row is None:
        raise NotFoundError("Attempt not found")
    m, name, d = row
    return message_out(m, name or "", d, codes)


# ------------------------------------------------------------------ WhatsApp History (phase 5)
STATUS_GROUPS = {
    "in_progress": IN_FLIGHT, "accepted": (ACCEPTED,), "sent": (SENT,), "delivered": (DELIVERED,), "read": (READ,),
    "failed": (FAILED,), "uncertain": (UNCERTAIN,),
}


async def history(session: AsyncSession, user: User, *, date_from: dt.date, date_to: dt.date, status: str | None,
                  search: str | None, page: int, page_size: int, sort: SortParams) -> dict:
    """Every attempt requested on these days. The counts cover every matching row, not only the page shown."""
    check_period(date_from, date_to, business_today())
    where = [*on_days(WhatsAppMessage.requested_at, date_from, date_to),
             WhatsAppMessage.sale_id.in_(select(Sale.id).where(await branches.shown(session, Sale.branch_id)))]
    if search and search.strip():
        where.append(or_(ilike(WhatsAppMessage.bill_no, search), ilike(WhatsAppMessage.customer_name, search)))
    counted = list(where)
    if status:
        where.append(WhatsAppMessage.status.in_(STATUS_GROUPS[status]))
    by = aliased(User)
    done = WhatsAppMessage.status.in_(DONE)
    total, = (await session.execute(select(func.count()).select_from(WhatsAppMessage).where(*where))).one()
    groups = (await session.execute(select(
        func.coalesce(func.sum(case((done, 1), else_=0)), 0),
        func.coalesce(func.sum(case((WhatsAppMessage.status == FAILED, 1), else_=0)), 0),
        func.coalesce(func.sum(case((WhatsAppMessage.status == UNCERTAIN, 1), else_=0)), 0),
        func.coalesce(func.sum(case((WhatsAppMessage.status.in_(IN_FLIGHT), 1), else_=0)), 0),
    ).where(*counted))).one()
    order = order_for(sort, {
        "requested_at": WhatsAppMessage.requested_at, "bill_no": WhatsAppMessage.sale_id,
        "customer_name": WhatsAppMessage.customer_name, "kind": WhatsAppMessage.kind, "status": WhatsAppMessage.status,
        "requested_by_name": by.full_name, "accepted_at": WhatsAppMessage.accepted_at,
        "delivered_at": WhatsAppMessage.delivered_at, "read_at": WhatsAppMessage.read_at,
        "failed_at": WhatsAppMessage.failed_at, "error_title": WhatsAppMessage.error_title,
    }, [WhatsAppMessage.requested_at.desc(), WhatsAppMessage.id.desc()], [WhatsAppMessage.id])
    rows = (await session.execute(
        select(WhatsAppMessage, by.full_name, WhatsAppDocument).join(by, by.id == WhatsAppMessage.requested_by)
        .outerjoin(WhatsAppDocument, WhatsAppDocument.id == WhatsAppMessage.document_id)
        .where(*where).order_by(*order).limit(page_size).offset((page - 1) * page_size))).all()
    codes = user.effective_permission_codes
    return {"items": [message_out(m, name or "", d, codes) for m, name, d in rows], "total": total, "page": page,
            "page_size": page_size, "accepted": int(groups[0]), "failed": int(groups[1]),
            "uncertain": int(groups[2]), "in_progress": int(groups[3])}


async def pdf(session: AsyncSession, message_id: int):
    """The exact PDF this attempt sent (or would send). 410 once the file has passed its retention date."""
    row = (await session.execute(
        select(WhatsAppMessage, WhatsAppDocument).outerjoin(WhatsAppDocument, WhatsAppDocument.id ==
                                                            WhatsAppMessage.document_id)
        .where(WhatsAppMessage.id == message_id))).first()
    if row is None:
        raise NotFoundError("Attempt not found")
    doc = row[1]
    if doc is None:
        raise NotFoundError("No PDF was made for this attempt.")
    expired = doc.file_expires_at is not None and doc.file_expires_at <= worker.now()
    if expired or not documents.usable(doc, doc.bill_state, doc.print_settings_version):       # deleted, past its date or missing
        raise GoneError(f"This PDF was kept {config.whatsapp_pdf_retention_days} days and has been deleted. "
                        "Print the bill to get the invoice.")
    return file_response(doc.storage_key, download_name=documents.file_name(doc), attachment=True)
