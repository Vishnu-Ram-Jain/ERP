"""For the server only, when no Admin can log in: ``python -m app.auth.reset_admin <user name>``.

It takes away the second step, makes a new password that is shown once and must be changed at the first login, ends the person's
logins, and writes it in the audit log. It works only for an Admin: an Admin helps everybody else on the screens."""
import asyncio
import secrets
import sys

from sqlalchemy import select

from app.audit.service import record_audit
from app.auth import attempts, service
from app.core.database import AsyncSessionLocal
from app.core.security import hash_password
from app.rbac.models import User


def random_password() -> str:
    """Four groups of five, without letters that look like others: easy to type from paper."""
    letters = "abcdefghjkmnpqrstuvwxyz23456789"
    return "-".join("".join(secrets.choice(letters) for _ in range(5)) for _ in range(4))


async def reset(username: str) -> str:
    async with AsyncSessionLocal() as session:
        user = (await session.execute(select(User).where(User.username == username, User.is_deleted.is_(False)))).scalar_one_or_none()
        if user is None or not user.is_superuser:
            raise SystemExit(f"There is no Admin with the user name {username!r}.")
        password = random_password()
        user.password_hash, user.must_change_password, user.is_active = hash_password(password), True, True
        await attempts.clear(session, user.id, user.username)
        await record_audit(session, actor_user_id=None, action="admin_reset_on_server", entity_type="user", entity_id=user.id)
        await service.remove(session, user, None, "second_step_reset")
        return password


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Write the user name of one Admin: python -m app.auth.reset_admin <user name>")
    password = asyncio.run(reset(sys.argv[1]))
    print(f"New password of {sys.argv[1]} (shown only now, to be changed at the first login): {password}")


if __name__ == "__main__":
    main()
