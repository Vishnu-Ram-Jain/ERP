"""User & permission management (Admin-only)."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import rules, sessions
from app.auth.models import BY_ADMIN, PASSWORD_CHANGED, LoginSession
from app.core.exceptions import ConflictError, PermissionDeniedError, NotFoundError, ValidationError
from app.core.security import hash_password
from app.rbac.models import Permission, Role, User
from app.rbac.schemas import UserCreate, UserOut, UserUpdate


async def _permissions_by_codes(
    session: AsyncSession, codes: list[str]
) -> list[Permission]:
    if not codes:
        return []
    rows = (
        await session.execute(select(Permission).where(Permission.code.in_(codes)))
    ).scalars().all()
    found = {p.code for p in rows}
    missing = set(codes) - found
    if missing:
        raise ValidationError(f"Unknown permission codes: {', '.join(sorted(missing))}")
    return list(rows)


async def _get_role(session: AsyncSession, role_id: int) -> Role:
    role = (
        await session.execute(select(Role).where(Role.id == role_id))
    ).scalar_one_or_none()
    if role is None:
        raise ValidationError(f"Role {role_id} does not exist")
    return role


def _guard_grants(actor: User, role: Role | None, codes: list[str] | None) -> None:
    """Only an Admin (superuser) can hand out Admin; anyone else may grant only the
    permissions they hold themselves — so managing users can't become a back door
    to more access than the manager has."""
    if actor.is_superuser:
        return
    if role is not None and role.is_superuser:
        raise PermissionDeniedError("Only an Admin can assign the Admin role.")
    if codes:
        beyond = sorted(set(codes) - actor.effective_permission_codes)
        if beyond:
            raise PermissionDeniedError(
                "You can only grant permissions you hold yourself. Not allowed: " + ", ".join(beyond)
            )


async def _active_admins(session: AsyncSession) -> int:
    return (
        await session.execute(
            select(func.count()).select_from(User).join(Role, User.role_id == Role.id).where(
                Role.is_superuser.is_(True), User.is_active.is_(True), User.is_deleted.is_(False)
            )
        )
    ).scalar_one()


def to_user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        is_active=user.is_active,
        role=user.role,  # type: ignore[arg-type]
        employee_id=user.employee_id,
        permissions=sorted(user.effective_permission_codes),
    )


async def list_users(session: AsyncSession) -> list[User]:
    return (
        await session.execute(
            select(User).where(User.is_deleted.is_(False)).order_by(User.username)
        )
    ).scalars().all()


async def get_user(session: AsyncSession, user_id: int) -> User:
    user = (
        await session.execute(
            select(User).where(User.id == user_id, User.is_deleted.is_(False))
        )
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("User not found")
    return user


async def create_user(session: AsyncSession, data: UserCreate, actor: User) -> User:
    exists = (
        await session.execute(select(User).where(User.username == data.username))
    ).scalar_one_or_none()
    if exists:
        raise ConflictError("This username is already taken")

    role = await _get_role(session, data.role_id)
    _guard_grants(actor, role, data.permission_codes)
    rules.check_password(data.password, rules.needs_second_step(role.is_superuser, role.name, {p.code for p in role.permissions} | set(data.permission_codes)))
    user = User(
        username=data.username,
        password_hash=hash_password(data.password),
        full_name=data.full_name,
        role_id=role.id,
        employee_id=data.employee_id,
    )
    if not role.is_superuser:
        user.direct_permissions = await _permissions_by_codes(
            session, data.permission_codes
        )
    session.add(user)
    await session.commit()
    return await get_user(session, user.id)


async def update_user(
    session: AsyncSession, user_id: int, data: UserUpdate, actor: User
) -> User:
    user = await get_user(session, user_id)
    new_role = await _get_role(session, data.role_id) if data.role_id is not None else None
    if user.is_superuser and not actor.is_superuser:
        raise PermissionDeniedError("Only an Admin can change an Admin's account.")
    _guard_grants(actor, new_role, data.permission_codes)
    if user.id == actor.id and (data.is_active is False or (new_role and new_role.id != user.role_id)):
        raise ValidationError("You cannot deactivate your own login or change your own role.")
    if user.id == actor.id and data.password:                    # there the present password is asked for first
        raise ValidationError("Change your own password in My login.")
    losing_admin = user.is_superuser and user.is_active and (
        data.is_active is False or (new_role is not None and not new_role.is_superuser)
    )
    if losing_admin and await _active_admins(session) <= 1:
        raise ValidationError("This is the last active Admin; the shop would be locked out.")

    if data.full_name is not None:
        user.full_name = data.full_name
    if data.is_active is not None:
        user.is_active = data.is_active
    if data.employee_id is not None:
        user.employee_id = data.employee_id
    if new_role is not None:
        user.role_id = new_role.id
    if data.password:
        rules.check_password(data.password, rules.compulsory(user) or await rules.second_step_of(session, user.id) is not None)
        user.password_hash = hash_password(data.password)
    if data.permission_codes is not None:
        user.direct_permissions = await _permissions_by_codes(
            session, data.permission_codes
        )
    if data.password or data.is_active is False:
        await sessions.end(session, PASSWORD_CHANGED if data.password else BY_ADMIN, LoginSession.user_id == user.id)

    await session.commit()
    return await get_user(session, user.id)
