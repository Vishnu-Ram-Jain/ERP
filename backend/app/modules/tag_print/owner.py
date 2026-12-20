"""Proof that a decision comes from the shop owner (owner instruction 2026-12-20).

Being the only active Admin proves nothing: an Admin login can be shared, or left signed in. An owner
decision (the O-8 / O-9 risk records, TVS-E's clarification in place of O-8, approving the layout choices,
the pilot result) therefore needs BOTH:

* the one user named in the server's settings (``TAG_PRINT_OWNER_USERNAME``), still the only active Admin;
* the owner passphrase, typed for that decision. It is separate from the login password, is known to the
  owner only, and the server stores its Argon2 hash only (``TAG_PRINT_OWNER_PASSPHRASE_HASH``).

Both settings live in the server's ``.env``, outside the application: no screen, role or permission can set or
change them, and until they are set every owner decision is refused. ``python -m
app.modules.tag_print.owner_setup`` makes the two lines. Whoever can edit the server's files could still
replace them; each record keeps ``key_id``, so a changed passphrase is visible in the history.

The passphrase travels in a header, never in a body, so it cannot appear in a validation error, a stored
request or an audit row. It is accepted only over HTTPS or from this computer itself (``connection_is_private``):
on plain HTTP anyone on the network could read it. Wrong ones are audited and, after ``MAX_FAILURES`` within ``LOCK_MINUTES``, refused
for that time, in the database, so a restart does not clear the count.
"""
import datetime as dt
import hashlib
import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from argon2 import Type, extract_parameters
from argon2.exceptions import InvalidHashError
from fastapi import Depends, Header, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.auth.deps import get_current_user
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import PermissionDeniedError
from app.core.security import verify_password
from app.modules.tag_print import physical
from app.rbac.models import User

HEADER = "X-Tag-Owner-Passphrase"
MIN_LENGTH, MAX_LENGTH = 12, 128
MAX_FAILURES, LOCK_MINUTES = 5, 15
AUDIT_FAILED = "tag_print_owner.verify_failed"


class OwnerIdentityNotConfigured(PermissionDeniedError):
    code = "owner_identity_not_configured"


class OwnerConnectionNotSecure(PermissionDeniedError):
    code = "owner_connection_not_secure"


class OwnerPassphraseWrong(PermissionDeniedError):
    code = "owner_passphrase_wrong"


class OwnerVerificationLocked(PermissionDeniedError):
    code = "owner_verification_locked"


@dataclass(frozen=True)
class OwnerProof:
    """This request, and only this one, was made by the owner."""
    user_id: int
    key_id: str


def configured() -> bool:
    """A name and a well-formed Argon2id hash; anything else counts as not set up, never as a wrong passphrase."""
    try:
        if extract_parameters(settings.tag_print_owner_passphrase_hash).type is not Type.ID:
            return False
    except InvalidHashError:
        return False
    return bool(settings.tag_print_owner_username.strip())


def is_owner(user: User) -> bool:
    return configured() and user.is_superuser and user.username == settings.tag_print_owner_username.strip()


def _this_computer(host: str | None) -> bool:
    host = (host or "").strip().strip("[]").lower()
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost" or host.endswith(".localhost")


def connection_is_private(request: Request) -> bool:
    """HTTPS all the way, or never left this computer. Every sign of a plain-HTTP hop counts against it: the page's
    own address (``Origin``, which the browser sets and a page cannot change) and any forwarded client address. A
    proxy's ``X-Forwarded-Proto: https`` counts only where the server trusts that proxy (uvicorn's
    ``--forwarded-allow-ips``), which then shows here as ``request.url.scheme``."""
    origin = request.headers.get("origin")
    if origin is not None:
        page = urlsplit(origin)
        if page.scheme != "https" and not (page.scheme == "http" and _this_computer(page.hostname)):
            return False
    if request.url.scheme == "https":
        return True
    forwarded = [a for h in ("x-forwarded-for", "x-real-ip") for a in request.headers.get(h, "").split(",") if a.strip()]
    return (request.client is not None and _this_computer(request.client.host) and "forwarded" not in request.headers
            and all(_this_computer(a) for a in forwarded))


async def prove(session: AsyncSession, user: User, passphrase: str) -> OwnerProof:
    """Runs in its own transaction, before the decision's. The guard serialises the attempts, so parallel
    guesses cannot outrun the count."""
    if not configured():
        raise OwnerIdentityNotConfigured("The owner's identity is not set up on the server, so owner decisions are "
                                         "refused. Nothing was recorded.")
    if not is_owner(user):
        raise physical.OwnerAuthorityRequired("Only the shop owner can record this decision.")
    await physical.acquire_guard(session, bump=False)
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=LOCK_MINUTES)
    failures = (await session.execute(select(func.count()).select_from(AuditLog).where(
        AuditLog.action == AUDIT_FAILED, AuditLog.entity_id == user.id, AuditLog.created_at >= since))).scalar_one()
    if failures >= MAX_FAILURES:
        raise OwnerVerificationLocked(f"Too many wrong owner passphrases. Wait {LOCK_MINUTES} minutes. Nothing was recorded.")
    stored = settings.tag_print_owner_passphrase_hash
    if len(passphrase) > MAX_LENGTH or not verify_password(passphrase, stored):
        await record_audit(session, actor_user_id=user.id, action=AUDIT_FAILED, entity_type="user", entity_id=user.id)
        await session.commit()
        raise OwnerPassphraseWrong("The owner passphrase is not correct. Nothing was recorded.")
    await session.commit()                                   # releases the guard; nothing was written
    return OwnerProof(user_id=user.id, key_id=hashlib.sha256(stored.encode()).hexdigest()[:12])


async def owner_proof(request: Request, user: User = Depends(get_current_user), session: AsyncSession = Depends(get_session),
                      passphrase: str | None = Header(default=None, alias=HEADER)) -> OwnerProof | None:
    """``None`` when no passphrase was sent; the decision itself then refuses (``owner_verification_required``)."""
    if passphrase is None:
        return None
    if not connection_is_private(request):                   # never checked, so it tells nothing about the passphrase
        raise OwnerConnectionNotSecure(
            "The owner passphrase was sent over a connection that is not secure, so it was not accepted. Open the ERP over "
            "https, or on the server computer itself, and change the passphrase. Nothing was recorded.")
    return await prove(session, user, passphrase)
