"""Auth endpoints: login in two steps, renewal, logout, and each person's own login (docs/LOGIN_SAFETY.md)."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.auth import rules, second_step, service, sessions
from app.auth.deps import can_sign_in, signed_in_user
from app.auth.models import LOGOUT, SECOND_STEP_RESET, LoginSession
from app.auth.schemas import (
    AccessTokenResponse,
    CodeIn,
    ConfirmIn,
    LoginRow,
    MyLogin,
    PasswordIn,
    ProofIn,
    RecoveryCodes,
    SecondStepIn,
    SetupOut,
    TokenResponse,
    UserPublic,
)
from app.auth.service import LOGIN
from app.core.database import get_session
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError
from app.core.security import create_access_token
from app.rbac.models import User

router = APIRouter(prefix="/auth", tags=["auth"])


async def _to_public(session: AsyncSession, user: User) -> UserPublic:
    codes = sorted(user.effective_permission_codes)
    return UserPublic(
        id=user.id,
        username=user.username,
        full_name=user.full_name,
        role=user.role.name if user.role else "",
        is_superuser=user.is_superuser,
        permissions=codes,
        setup=await rules.missing(session, user),
    )


async def _logged_in(session: AsyncSession, request: Request, response: Response, who: sessions.Visitor, user: User, s: LoginSession,
                     token: str) -> TokenResponse:
    sessions.write_cookies(request, response, who, token, s.expires_at)
    return TokenResponse(access_token=create_access_token(user.id, s.id), user=await _to_public(session, user))


@router.post("/login", response_model=TokenResponse)
async def login(request: Request, response: Response, form: OAuth2PasswordRequestForm = Depends(), session: AsyncSession = Depends(get_session)):
    who = sessions.visitor(request)
    user, ticket = await service.password(session, form.username, form.password, who)
    if ticket:
        sessions.write_cookies(request, response, who, None)
        return TokenResponse(second_step=True, ticket=ticket)
    return await _logged_in(session, request, response, who, user, *await service.enter(session, user, who))


@router.post("/second-step", response_model=TokenResponse)
async def login_code(body: SecondStepIn, request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    who = sessions.visitor(request)
    user, s, token = await service.code(session, body.ticket, body.code, body.recovery, who)
    return await _logged_in(session, request, response, who, user, s, token)


@router.post("/refresh", response_model=AccessTokenResponse)
async def refresh(request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    """A new short token for the login in the cookie, which changes at the same time."""
    who = sessions.visitor(request)
    renewed = await sessions.renew(session, who.token)
    user = await session.get(User, renewed[0].user_id) if renewed else None
    if renewed is None or not await can_sign_in(session, user):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in again")
    s, token = renewed
    try:
        rules.check_address(user, who.ip)
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=exc.message)
    sessions.write_cookies(request, response, who, token, s.expires_at)
    return AccessTokenResponse(access_token=create_access_token(user.id, s.id), user_id=user.id)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, session: AsyncSession = Depends(get_session)):
    who = sessions.visitor(request)
    if (user_id := await sessions.end_token(session, who.token)) is not None:
        await record_audit(session, actor_user_id=user_id, action="logout", entity_type="user", entity_id=user_id)
    await session.commit()
    sessions.write_cookies(request, response, who, None)


@router.get("/me", response_model=UserPublic)
async def me(current: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    return await _to_public(session, current)


# ------------------------------------------------------------------ my login
def login_rows(rows: list[LoginSession], this: int | None) -> list[LoginRow]:
    return [LoginRow(id=s.id, device=s.device_name, address=s.ip_address, since=s.created_at, last_used=s.last_used_at, until=s.expires_at,
                     this_one=s.id == this) for s in rows]


@router.get("/my", response_model=MyLogin)
async def my_login(user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    z = await rules.second_step_of(session, user.id)
    needed = rules.compulsory(user)
    return MyLogin(second_step=z is not None, compulsory=needed, since=z.confirmed_at if z else None, recovery_left=second_step.codes_left(z) if z else 0,
                   shortest_password=rules.shortest(z is not None or needed),
                   logins=login_rows(await sessions.open_ones(session, user.id), session.info[LOGIN].id))


@router.post("/my/password", response_model=TokenResponse)
async def change_password(body: PasswordIn, request: Request, response: Response, user: User = Depends(signed_in_user),
                          session: AsyncSession = Depends(get_session)):
    who = sessions.visitor(request)
    s, token = await service.change_password(session, user, who, body.password, body.new_password, body.code)
    return await _logged_in(session, request, response, who, user, s, token)


@router.post("/my/second-step/start", response_model=SetupOut)
async def start_second_step(body: ProofIn, request: Request, user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    """For the first phone, or for a new one: then a code of the old phone or a recovery code is needed too."""
    await service.prove(session, user, sessions.visitor(request), body.password, body.code)
    return second_step.begin(user.id, user.username)


@router.post("/my/second-step/confirm", response_model=RecoveryCodes)
async def confirm_second_step(body: ConfirmIn, user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    codes = await second_step.confirm(session, user.id, body.setup, body.code)
    await sessions.end(session, SECOND_STEP_RESET, LoginSession.user_id == user.id, keep=session.info[LOGIN].id)
    await record_audit(session, actor_user_id=user.id, action="second_step_on", entity_type="user", entity_id=user.id)
    await session.commit()
    return RecoveryCodes(codes=codes)


@router.post("/my/second-step/codes", response_model=RecoveryCodes)
async def new_recovery_codes(body: CodeIn, request: Request, user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    """Ten new codes; the old ones stop working."""
    if await rules.second_step_of(session, user.id) is None:
        raise ConflictError("The second step is not on.")
    await service.prove_code(session, user, sessions.visitor(request), body.code)
    z = await rules.second_step_of(session, user.id)
    codes, z.recovery_codes = second_step.new_codes()
    await record_audit(session, actor_user_id=user.id, action="recovery_codes_made", entity_type="user", entity_id=user.id)
    await session.commit()
    return RecoveryCodes(codes=codes)


@router.post("/my/second-step/off", status_code=204)
async def second_step_off(body: ProofIn, request: Request, user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    await service.turn_off(session, user, sessions.visitor(request), body.password, body.code)


@router.post("/my/logins/end", status_code=204)
async def end_my_other_logins(login_id: int | None = None, user: User = Depends(signed_in_user), session: AsyncSession = Depends(get_session)):
    """Every other login of the person, or only ``login_id``."""
    n = await sessions.end(session, LOGOUT, LoginSession.user_id == user.id, *([LoginSession.id == login_id] if login_id else []),
                           keep=session.info[LOGIN].id)
    if login_id and not n:
        raise NotFoundError("This login has already ended.")
    await record_audit(session, actor_user_id=user.id, action="logins_ended", entity_type="user", entity_id=user.id, after={"logins_ended": n})
    await session.commit()
