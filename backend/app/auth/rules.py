"""What a login needs (docs/LOGIN_SAFETY.md). The strict rules are those of a server on the internet (ENVIRONMENT=production);
on a development computer the second step is a choice and a password has 6 characters or more, as before."""
import ipaddress

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import UserSecondStep
from app.core.config import settings
from app.core.exceptions import PermissionDeniedError, ValidationError
from app.rbac.models import User

WITH_SECOND_STEP, WITHOUT, DEVELOPMENT = 10, 15, 6
ALL_BRANCHES = {"branch:all", "report:all_branches"}
ACCOUNTANT = "Accountant"
CHANGE_PASSWORD, SET_UP = "password", "second_step"


def needs_second_step(is_admin: bool, role: str, codes: set[str]) -> bool:
    """Admin, Accountant and everybody who may see all branches."""
    return is_admin or role == ACCOUNTANT or bool(ALL_BRANCHES & codes)


def compulsory(user: User) -> bool:
    return settings.is_production and needs_second_step(user.is_superuser, user.role.name if user.role else "", user.effective_permission_codes)


def shortest(second_step: bool) -> int:
    if not settings.is_production:
        return DEVELOPMENT
    return WITH_SECOND_STEP if second_step else WITHOUT


def check_password(password: str, second_step: bool, field: str = "password") -> None:
    if len(password) < (least := shortest(second_step)):
        message = f"At least {least} characters. A short sentence is fine." if least > DEVELOPMENT else f"At least {least} characters."
        raise ValidationError(message, details={"field_errors": {field: message}})


async def second_step_of(session: AsyncSession, user_id: int) -> UserSecondStep | None:
    """The second step of a person, once it was confirmed with a code."""
    return (await session.execute(select(UserSecondStep).where(
        UserSecondStep.user_id == user_id, UserSecondStep.confirmed_at.is_not(None)))).scalar_one_or_none()


async def missing(session: AsyncSession, user: User) -> str:
    """What the person must do before anything else opens."""
    if user.must_change_password:
        return CHANGE_PASSWORD
    return SET_UP if compulsory(user) and await second_step_of(session, user.id) is None else ""


class SetupNeeded(PermissionDeniedError):
    code = "login_setup"


async def ready(session: AsyncSession, user: User) -> None:
    if what := await missing(session, user):
        raise SetupNeeded("Choose a new password first." if what == CHANGE_PASSWORD else "Set up the second step of your login first.",
                          details={"setup": what})


def check_address(user: User, ip: str) -> None:
    """ADMIN_NETWORKS, empty at the start: an Admin can then log in only over the private connection."""
    if not user.is_superuser or not settings.admin_networks:
        return
    try:
        inside = any(ipaddress.ip_address(ip) in ipaddress.ip_network(n) for n in settings.admin_networks)
    except ValueError:
        inside = False
    if not inside:
        raise PermissionDeniedError("An Admin can log in only over the private connection.")
