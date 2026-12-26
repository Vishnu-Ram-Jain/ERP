"""WhatsApp endpoints (``/api/whatsapp``): the integration status, Settings → WhatsApp Integration, customers'
WhatsApp numbers and the render call of the headless browser (ticket only, no sign-in).

No endpoint returns a secret: the access token and the webhook secrets are reported only as set / not set.
"""
import datetime as dt
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.common.list_query import MAX_PAGE_SIZE, SortParams
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.whatsapp import numbers, preflight, render, service, webhook
from app.modules.whatsapp import settings as wa_settings
from app.modules.whatsapp.schemas import (
    CustomerNumberIn, CustomerNumberOut, MessageList, MessageOut, PdfPrinterOut, RenderOut, SaleWhatsAppOut, SendIn,
    SettingsIn, SettingsOut, StatusOut, TestOut,
)
from app.rbac.models import User

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])

CAN_MANAGE = require_permission("whatsapp_settings:manage")
CAN_READ_CUSTOMER = require_permission("customer:read")
CAN_RECORD_NUMBER = require_permission("customer:create", "customer:update")
CAN_SEND = require_permission("whatsapp:send")
CAN_SEE_SENDS = require_permission("whatsapp:send", "whatsapp_history:read")
CAN_READ_HISTORY = require_permission("whatsapp_history:read")


@router.get("/status", response_model=StatusOut)
async def status(session: AsyncSession = Depends(get_session), _: User = Depends(get_current_user)):
    s = await wa_settings.state(session)
    return StatusOut(active=s["active"], delivery_status=s["webhooks_active"])


@router.get("/settings", response_model=SettingsOut)
async def get_settings(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    return SettingsOut(configuration=wa_settings.configuration(), state=await wa_settings.state(session),
                       pdf_printer=preflight.status())


@router.put("/settings", response_model=SettingsOut)
async def save_settings(body: SettingsIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    state = await wa_settings.save(session, enabled=body.enabled, webhooks_enabled=body.webhooks_enabled,
                                   base_version=body.base_version, actor=user.id)
    return SettingsOut(configuration=wa_settings.configuration(), state=state, pdf_printer=preflight.status())


@router.post("/settings/test", response_model=TestOut)
async def test_connection(session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    """Reads the business number and the template from Meta. Sends no message."""
    return await wa_settings.test_connection(session, actor=user.id)


@router.post("/settings/pdf-check", response_model=PdfPrinterOut)
async def pdf_check(session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    """Prints a sample invoice (no real bill) to a PDF with this API's PDF printer and the current print settings.
    Sends nothing, keeps no PDF and creates no WhatsApp record; works before the Meta values are set."""
    return await preflight.run(session, actor=user.id)


@router.get("/customers/{customer_id}/number", response_model=CustomerNumberOut)
async def customer_number(customer_id: int, session: AsyncSession = Depends(get_session),
                          user: User = Depends(CAN_READ_CUSTOMER)):
    return await numbers.read(session, customer_id, user.effective_permission_codes)


@router.post("/customers/{customer_id}/number", response_model=CustomerNumberOut)
async def change_customer_number(customer_id: int, body: CustomerNumberIn, session: AsyncSession = Depends(get_session),
                                 user: User = Depends(CAN_RECORD_NUMBER)):
    """Set, correct, remove or mark "No WhatsApp". ``customer:create`` alone records only a customer's first entry."""
    return await numbers.change(session, customer_id, action=body.action, number=body.number, source=body.source,
                                expected_current_id=body.expected_current_id, actor=user.id,
                                codes=user.effective_permission_codes)


LOOPBACK = frozenset({"127.0.0.1", "::1", "localhost"})
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache", "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex"}


@router.post("/render", response_model=RenderOut)
async def render_invoice(request: Request, response: Response, session: AsyncSession = Depends(get_session),
                         ticket: str | None = Header(default=None, alias=render.HEADER)):
    """The invoice for the headless browser: one ticket, one bill, once, within 60 seconds. No sign-in. Local callers
    only, as an extra layer (behind the Vite proxy every caller looks local, so the ticket is the real control)."""
    host = request.client.host if request.client else ""
    if host not in LOOPBACK:
        raise NotFoundError(render.NO_TICKET)
    response.headers.update(NO_STORE)
    if preflight.consume(ticket):               # a PDF printer check: the sample invoice, no bill
        return await preflight.payload(session)
    row = await render.consume(session, ticket)
    await session.commit()                      # the ticket is spent even if the payload cannot be built
    return await render.payload(session, row)


@router.get("/sales/{sale_id}", response_model=SaleWhatsAppOut)
async def sale_whatsapp(sale_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_SEE_SENDS)):
    """The bill's WhatsApp dialog: eligibility, suggested number and its source, and every attempt."""
    return await service.view(session, sale_id, user)


@router.post("/sales/{sale_id}/send", response_model=MessageOut, status_code=202)
async def send(sale_id: int, body: SendIn, session: AsyncSession = Depends(get_session),
               key: str | None = Header(default=None, alias="Idempotency-Key"), user: User = Depends(CAN_SEND)):
    """Queue a send, retry or resend. 202: the worker prepares the PDF and sends it; poll the attempt."""
    return await service.request_send(session, sale_id, body, user, idempotency_key=key)


@router.get("/messages", response_model=MessageList)
async def history(date_from: dt.date, date_to: dt.date,
                  status: Literal["in_progress", "accepted", "sent", "delivered", "read", "failed", "uncertain"] | None = None,
                  search: str | None = Query(None, max_length=120), page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                  sort_by: str | None = Query(None, max_length=40), sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
                  session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ_HISTORY)):
    """WhatsApp History (Sales → WhatsApp History): every attempt, by the day it was requested."""
    return await service.history(session, user, date_from=date_from, date_to=date_to, status=status, search=search,
                                 page=page, page_size=page_size, sort=SortParams(sort_by=sort_by, sort_dir=sort_dir))


@router.get("/messages/{message_id}/pdf")
async def message_pdf(message_id: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(CAN_READ_HISTORY)):
    """The exact PDF the attempt sent; 410 once it has passed its retention date."""
    return await service.pdf(session, message_id)


@router.get("/messages/{message_id}", response_model=MessageOut)
async def message(message_id: int, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_SEE_SENDS)):
    return await service.one(session, message_id, user)


# ------------------------------------------------------------------ delivery status (webhook; 404 while off)
@router.get("/webhook", response_class=PlainTextResponse, include_in_schema=False)
async def webhook_handshake(session: AsyncSession = Depends(get_session),
                            mode: str | None = Query(default=None, alias="hub.mode"),
                            token: str | None = Query(default=None, alias="hub.verify_token"),
                            challenge: str | None = Query(default=None, alias="hub.challenge")):
    """Meta's verification of the webhook address. No sign-in: the verify token is the check."""
    await webhook.require_on(session)
    return PlainTextResponse(webhook.verify_handshake(mode, token, challenge))


@router.post("/webhook", include_in_schema=False)
async def webhook_report(request: Request, session: AsyncSession = Depends(get_session),
                         signature: str | None = Header(default=None, alias="X-Hub-Signature-256")):
    """A status report from Meta. No sign-in: the body's HMAC signature with the app secret is the check."""
    await webhook.require_on(session)
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > webhook.MAX_BYTES:
        raise webhook.PayloadTooLargeError("The report is too large.")
    await webhook.receive(session, await request.body(), signature)
    return {"ok": True}
