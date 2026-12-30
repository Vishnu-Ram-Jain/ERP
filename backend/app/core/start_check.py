"""Checks before the ERP starts: the main version of PostgreSQL everywhere, and on the internet (ENVIRONMENT=production) its own secrets
(docs/LOGIN_SAFETY.md)."""
from urllib.parse import urlsplit

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import second_step
from app.core.config import Settings, settings
from app.core.exceptions import AppError
from app.core.postgres import MAIN
from app.core.security import verify_password
from app.rbac.models import Role, User

SHORTEST_KEY = 32


class UnsafeStart(AppError):
    status_code = 500
    code = "unsafe_start"


def default_of(name: str):
    return Settings.model_fields[name].default


def settings_problems() -> list[str]:
    """Names of settings only, never a value."""
    out = []
    if settings.secret_key == default_of("secret_key") or settings.secret_key.startswith("dev-secret") or len(settings.secret_key) < SHORTEST_KEY:
        out.append(f"SECRET_KEY must be this instance's own random text of at least {SHORTEST_KEY} characters.")
    url = urlsplit(settings.public_url)
    if url.scheme != "https" or not url.netloc or url.path.strip("/"):
        out.append("PUBLIC_URL must be the exact address of this instance, beginning with https:// and without a page.")
    if not settings.instance_uid.strip():
        out.append("INSTANCE_UID must be the number of this instance's database.")
    try:
        second_step.keys()
    except (AppError, ValueError):
        out.append("SECOND_STEP_KEYS must be set: 1:<32 random bytes, base64>.")
    return out


async def database_version(session: AsyncSession) -> None:
    """Every computer has the same main version, so that a backup made on one can be restored on another."""
    if (found := int((await session.execute(text("SHOW server_version_num"))).scalar_one()) // 10_000) != MAIN:
        raise UnsafeStart(f"The ERP does not start: it needs PostgreSQL {MAIN}, and PostgreSQL {found} is running.")


async def check(session: AsyncSession) -> None:
    await database_version(session)
    if not settings.is_production:
        return
    problems = settings_problems()
    default = default_of("seed_admin_password")
    admins = (await session.execute(select(User).join(Role).where(
        Role.is_superuser.is_(True), User.is_active.is_(True), User.is_deleted.is_(False)))).scalars()
    problems += [f"The login {u.username} still has the default password. Give it a new one: python -m app.auth.reset_admin {u.username}"
                 for u in admins if verify_password(default, u.password_hash)]
    if problems:
        raise UnsafeStart("The ERP does not start, because it would not be safe on the internet:\n  - " + "\n  - ".join(problems))
