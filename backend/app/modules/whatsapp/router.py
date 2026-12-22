"""WhatsApp endpoints (``/api/whatsapp``): the integration status, Settings → WhatsApp Integration, customers'
WhatsApp numbers and the render call of the headless browser (ticket only, no sign-in).

No endpoint returns a secret: the access token and the webhook secrets are reported only as set / not set.
"""
from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.modules.whatsapp import numbers, render
from app.modules.whatsapp import settings as wa_settings
from app.modules.whatsapp.schemas import (
    CustomerNumberIn, CustomerNumberOut, RenderOut, SettingsIn, SettingsOut, StatusOut, TestOut,
)
from app.rbac.models import User

router = APIRouter(prefix="/whatsapp", tags=["whatsapp"])

CAN_MANAGE = require_permission("whatsapp_settings:manage")
CAN_READ_CUSTOMER = require_permission("customer:read")
CAN_RECORD_NUMBER = require_permission("customer:create", "customer:update")


@router.get("/status", response_model=StatusOut)
async def status(session: AsyncSession = Depends(get_session), _: User = Depends(get_current_user)):
    s = await wa_settings.state(session)
    return StatusOut(active=s["active"], delivery_status=s["webhooks_active"])


@router.get("/settings", response_model=SettingsOut)
async def get_settings(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    return SettingsOut(configuration=wa_settings.configuration(), state=await wa_settings.state(session))


@router.put("/settings", response_model=SettingsOut)
async def save_settings(body: SettingsIn, session: AsyncSession = Depends(get_session),
                        user: User = Depends(CAN_MANAGE)):
    state = await wa_settings.save(session, enabled=body.enabled, webhooks_enabled=body.webhooks_enabled,
                                   base_version=body.base_version, actor=user.id)
    return SettingsOut(configuration=wa_settings.configuration(), state=state)


@router.post("/settings/test", response_model=TestOut)
async def test_connection(session: AsyncSession = Depends(get_session), user: User = Depends(CAN_MANAGE)):
    """Reads the business number and the template from Meta. Sends no message."""
    return await wa_settings.test_connection(session, actor=user.id)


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
    row = await render.consume(session, ticket)
    await session.commit()                      # the ticket is spent even if the payload cannot be built
    data = await render.payload(session, row)
    response.headers.update(NO_STORE)
    return data
