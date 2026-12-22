"""Settings → WhatsApp Integration (owner decisions D2, D5).

The credentials and ids live in the backend .env only (``app/core/config.py``); this module reports which of them
are set (never a secret value) and keeps, in ``whatsapp_settings``, the Admin's two switches:

* ``enabled``: invoices may be sent. Only when every required .env value is set.
* ``webhooks_enabled``: delivery status from Meta's webhook (D2, webhook-ready V1). Only when the integration is on
  and the two webhook secrets are set. Off, the webhook address answers 404 and the screens say delivery is not
  tracked; on, nothing else needs installing in the application.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.config import settings
from app.core.exceptions import ConflictError, ValidationError
from app.modules.whatsapp import client
from app.modules.whatsapp.models import WhatsAppSettings

ENTITY = "whatsapp_settings"
WEBHOOK_PATH = "/api/whatsapp/webhook"
REQUIRED = {
    "WHATSAPP_ACCESS_TOKEN": lambda: bool(settings.whatsapp_access_token.get_secret_value().strip()),
    "WHATSAPP_PHONE_NUMBER_ID": lambda: bool(settings.whatsapp_phone_number_id.strip()),
    "WHATSAPP_BUSINESS_ACCOUNT_ID": lambda: bool(settings.whatsapp_business_account_id.strip()),
    "WHATSAPP_GRAPH_API_VERSION": lambda: bool(settings.whatsapp_graph_api_version.strip()),
    "WHATSAPP_TEMPLATE_NAME": lambda: bool(settings.whatsapp_template_name.strip()),
    "WHATSAPP_TEMPLATE_LANGUAGE": lambda: bool(settings.whatsapp_template_language.strip()),
    "WHATSAPP_RENDER_BASE_URL": lambda: bool(settings.whatsapp_render_base_url.strip()),
}
WEBHOOK = {
    "WHATSAPP_APP_SECRET": lambda: bool(settings.whatsapp_app_secret.get_secret_value().strip()),
    "WHATSAPP_WEBHOOK_VERIFY_TOKEN": lambda: bool(settings.whatsapp_webhook_verify_token.get_secret_value().strip()),
}
SECRETS = {"WHATSAPP_ACCESS_TOKEN", "WHATSAPP_APP_SECRET", "WHATSAPP_WEBHOOK_VERIFY_TOKEN"}


def missing() -> list[str]:
    return [name for name, present in REQUIRED.items() if not present()]


def configured() -> bool:
    return not missing()


def webhook_configured() -> bool:
    return all(present() for present in WEBHOOK.values())


def configuration() -> dict:
    """What the Settings screen shows. Secrets: only whether they are set. Ids: their values (not secret)."""
    values = {
        "WHATSAPP_PHONE_NUMBER_ID": settings.whatsapp_phone_number_id.strip(),
        "WHATSAPP_BUSINESS_ACCOUNT_ID": settings.whatsapp_business_account_id.strip(),
        "WHATSAPP_GRAPH_API_VERSION": settings.whatsapp_graph_api_version.strip(),
        "WHATSAPP_TEMPLATE_NAME": settings.whatsapp_template_name.strip(),
        "WHATSAPP_TEMPLATE_LANGUAGE": settings.whatsapp_template_language.strip(),
        "WHATSAPP_RENDER_BASE_URL": settings.whatsapp_render_base_url.strip(),
    }
    items = []
    for name, present in {**REQUIRED, **WEBHOOK}.items():
        items.append({"name": name, "secret": name in SECRETS, "required": name in REQUIRED, "set": present(),
                      "value": None if name in SECRETS else values.get(name) or None})
    return {"items": items, "configured": configured(), "webhook_configured": webhook_configured(),
            "pdf_retention_days": settings.whatsapp_pdf_retention_days,
            "worker_enabled": settings.whatsapp_worker_enabled, "webhook_path": WEBHOOK_PATH}


async def row(session: AsyncSession) -> WhatsAppSettings | None:
    return (await session.execute(select(WhatsAppSettings).where(WhatsAppSettings.id == 1))).scalar_one_or_none()


async def state(session: AsyncSession) -> dict:
    """The switches as saved, and as in force (a switch works only while its .env values are set)."""
    r = await row(session)
    enabled = bool(r and r.enabled)
    webhooks = bool(r and r.webhooks_enabled)
    return {
        "version": r.version if r else 0,
        "enabled": enabled, "webhooks_enabled": webhooks,
        "active": enabled and configured(),
        "webhooks_active": enabled and webhooks and configured() and webhook_configured(),
        "last_test_at": r.last_test_at if r else None, "last_test_ok": r.last_test_ok if r else None,
        "last_test_detail": r.last_test_detail if r else "",
        "last_webhook_at": r.last_webhook_at if r else None,
    }


async def _locked_row(session: AsyncSession, actor: int) -> WhatsAppSettings:
    """The settings row under a write lock, taken before reading (``lock_row``). The first save creates the row;
    two first saves at once: the second insert of id 1 fails and nothing of it is kept."""
    await lock_row(session, WhatsAppSettings, 1)
    r = (await session.execute(select(WhatsAppSettings).where(WhatsAppSettings.id == 1)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if r is None:
        r = WhatsAppSettings(id=1, enabled=False, webhooks_enabled=False, version=0, updated_by=actor)
        session.add(r)
        await session.flush()
    return r


async def save(session: AsyncSession, *, enabled: bool, webhooks_enabled: bool, base_version: int,
               actor: int) -> dict:
    """Change the switches. ``base_version`` must be the version on the screen (two Admins at once)."""
    if enabled and not configured():
        raise ValidationError("WhatsApp cannot be switched on: these backend .env values are not set: "
                              + ", ".join(missing()) + ".", details={"field": "enabled"})
    if webhooks_enabled and not enabled:
        raise ValidationError("Delivery status needs WhatsApp sending switched on.",
                              details={"field": "webhooks_enabled"})
    if webhooks_enabled and not webhook_configured():
        raise ValidationError("Delivery status cannot be switched on: WHATSAPP_APP_SECRET and "
                              "WHATSAPP_WEBHOOK_VERIFY_TOKEN must be set in the backend .env, and the public "
                              "HTTPS address must forward to " + WEBHOOK_PATH + ".",
                              details={"field": "webhooks_enabled"})
    r = await _locked_row(session, actor)
    if base_version != r.version:
        raise ConflictError("The WhatsApp settings were changed by someone else since you opened them. "
                            "Reload the page and make your change again. Nothing was saved.")
    before = {"enabled": r.enabled, "webhooks_enabled": r.webhooks_enabled, "version": r.version}
    r.enabled, r.webhooks_enabled = enabled, webhooks_enabled
    r.version += 1
    r.updated_by, r.updated_at = actor, dt.datetime.now(dt.timezone.utc)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type=ENTITY, entity_id=1, before=before,
                       after={"enabled": enabled, "webhooks_enabled": webhooks_enabled, "version": r.version})
    await session.commit()
    return await state(session)


async def test_connection(session: AsyncSession, *, actor: int) -> dict:
    """Ask Meta about the business number and the template. Sends no message. The result is kept."""
    if not configured():
        result = client.ConnectionResult([client.Check("Configuration", False, "Not set in the backend .env: "
                                                       + ", ".join(missing()))])
    else:
        result = await client.check_connection()
    r = await _locked_row(session, actor)
    r.last_test_at, r.last_test_ok, r.last_test_detail = dt.datetime.now(dt.timezone.utc), result.ok, result.summary()
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="test_connection", entity_type=ENTITY, entity_id=1,
                       after={"ok": result.ok, "detail": result.summary()})
    await session.commit()
    return {"ok": result.ok, "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in result.checks],
            "state": await state(session)}
