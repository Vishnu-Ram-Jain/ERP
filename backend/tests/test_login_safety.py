"""Login safety (docs/LOGIN_SAFETY.md): the growing wait, the second step, recovery codes, logins that end at once, and the rules
of a server on the internet. Owner approval 2026-12-28."""
import asyncio
import base64
import datetime as dt
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, update

from app.audit.models import AuditLog
from app.auth import attempts, reset_admin, second_step, sessions
from app.auth.models import LoginAttempt, LoginSession, UserSecondStep
from app.core import start_check
from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.main import app
from app.rbac.models import Role, User
from tests._branches import at, db, two  # noqa: F401

GOOD, LONG = "right-password-1", "a long sentence is a password"
URL = "https://shop.test"


@pytest.fixture(autouse=True)
async def no_admins_left_behind():
    """Other tests count the active Admins of the shop."""
    yield
    await db(lambda s: s.execute(update(User).where(User.username != settings.seed_admin_username, User.role_id.in_(
        select(Role.id).where(Role.is_superuser.is_(True)))).values(is_active=False)))


def h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def computer(base: str = "http://test", ip: str = "", **headers) -> AsyncClient:
    """A computer of its own: no cookie and no address is shared."""
    return AsyncClient(transport=ASGITransport(app=app, client=(ip or f"test-{uuid.uuid4().hex[:12]}", 1)), base_url=base, headers=headers)


def server_computer(**headers) -> AsyncClient:
    return computer(URL, **{"origin": URL, **headers})


async def person(role: str = "Employee", password: str = GOOD, **more) -> SimpleNamespace:
    name = f"l{uuid.uuid4().hex[:8]}"

    async def add(s):
        u = User(username=name, password_hash=hash_password(password), full_name=name, is_active=True,
                 role_id=await s.scalar(select(Role.id).where(Role.name == role)), **more)
        s.add(u)
        await s.flush()
        return u.id
    return SimpleNamespace(id=await db(add), name=name, password=password)


async def sign_in(c: AsyncClient, p, password: str | None = None):
    return await c.post("/api/auth/login", data={"username": p.name, "password": password or p.password})


async def count(p) -> int:
    return await db(lambda s: s.scalar(select(func.count()).select_from(LoginSession).where(
        LoginSession.user_id == p.id, LoginSession.ended_at.is_(None))))


async def older(p, seconds: int) -> None:
    """The tries of a person, that much earlier."""
    async def move(s):
        for a in (await s.execute(select(LoginAttempt).where(LoginAttempt.name_hash == attempts.name_hash(p.name)))).scalars():
            a.created_at -= dt.timedelta(seconds=seconds)
    await db(move)


async def set_login(p, **values) -> None:
    await db(lambda s: s.execute(update(LoginSession).where(LoginSession.user_id == p.id).values(**values)))


async def step_on(c: AsyncClient, token: str, p) -> tuple[str, list[str]]:
    """Turns the second step on. Returns the secret and the recovery codes."""
    start = await c.post("/api/auth/my/second-step/start", headers=h(token), json={"password": p.password})
    assert start.status_code == 200, start.text
    secret = start.json()["secret"]
    r = await c.post("/api/auth/my/second-step/confirm", headers=h(token), json={"setup": start.json()["setup"], "code": now_code(secret)})
    assert r.status_code == 200, r.text
    return secret, r.json()["codes"]


def now_code(secret: str, later: int = 0) -> str:
    return second_step.code_at(secret, int(time.time()) // second_step.STEP + later)


async def forget_code(p) -> None:
    """So that a test need not wait 30 seconds for the next code."""
    await db(lambda s: s.execute(update(UserSecondStep).where(UserSecondStep.user_id == p.id).values(last_used_step=0)))


@pytest.fixture
def server(monkeypatch):
    """The rules of a server on the internet."""
    from pydantic import SecretStr
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "public_url", URL)
    monkeypatch.setattr(settings, "second_step_keys", SecretStr("1:" + base64.b64encode(b"k" * 32).decode()))


# ------------------------------------------------------------------ the wait
def test_the_wait_grows_and_never_locks():
    assert [attempts.wait_after(n) for n in range(12)] == [0] * 6 + [30, 60, 120, 300, 900, 900]


async def test_five_tries_are_free_then_the_right_password_must_wait_too():
    p = await person()
    async with computer() as c:
        for _ in range(6):
            assert (await sign_in(c, p, "wrong")).status_code == 401
        r = await sign_in(c, p)
        assert r.status_code == 429 and r.json()["code"] == "login_wait" and 0 < r.json()["details"]["seconds"] <= 30
        await older(p, 31)
        assert (await sign_in(c, p)).status_code == 200
        assert (await sign_in(c, p, "wrong")).status_code == 401              # after a right one the count begins again
        assert (await sign_in(c, p)).status_code == 200


async def test_guesses_from_elsewhere_do_not_slow_a_known_computer():
    p = await person()
    async with computer() as shop, computer() as stranger:
        assert (await sign_in(shop, p)).status_code == 200
        for _ in range(6):
            assert (await sign_in(stranger, p, "wrong")).status_code == 401
        assert (await sign_in(stranger, p)).status_code == 429
        assert (await sign_in(shop, p)).status_code == 200
        assert (await sign_in(stranger, p)).status_code == 429                # and the shop's login does not help the stranger
        async with computer() as another:                                     # a new cookie is no way out
            assert (await sign_in(another, p)).status_code == 429


async def test_many_tries_from_one_address_slow_every_name_there(monkeypatch):
    monkeypatch.setattr(attempts, "FREE_FROM_ADDRESS", 3)
    p = await person()
    async with computer(ip="203.0.113.9") as c, computer(ip="203.0.113.10") as elsewhere:
        for n in range(4):
            await c.post("/api/auth/login", data={"username": f"nobody-{uuid.uuid4().hex}", "password": "x"})
        assert (await sign_in(c, p)).status_code == 429
        assert (await sign_in(elsewhere, p)).status_code == 200


async def test_an_unknown_name_gets_the_same_answers_and_is_not_kept():
    p = await person()
    ghost = SimpleNamespace(name=f"My-Secret-{uuid.uuid4().hex}", password="x")
    async with computer() as a, computer() as b:
        for _ in range(6):
            r1, r2 = await sign_in(a, p, "wrong"), await sign_in(b, ghost)
            assert (r1.status_code, r1.json()) == (r2.status_code, r2.json()) == (401, {"detail": "Incorrect username or password"})
        r1, r2 = await sign_in(a, p, "wrong"), await sign_in(b, ghost)
        assert r1.status_code == r2.status_code == 429 and r1.json()["code"] == r2.json()["code"]
    rows = await db(lambda s: s.execute(select(LoginAttempt.name_hash, LoginAttempt.user_id).where(
        LoginAttempt.name_hash == attempts.name_hash(ghost.name))))
    assert {(len(n), u) for n, u in rows} == {(64, None)}


async def test_many_guesses_at_the_same_moment_are_all_counted():
    p = await person()
    async with computer() as c:
        answers = [r.status_code for r in await asyncio.gather(*(sign_in(c, p, f"guess-{n}") for n in range(12)))]
    assert answers.count(401) <= 6 and set(answers) <= {401, 429, 503}, answers


async def test_tries_older_than_90_days_are_removed():
    p = await person()
    async with computer() as c:
        await sign_in(c, p, "wrong")
        await older(p, 91 * 24 * 3600)
        assert (await sign_in(c, p)).status_code == 200
    kept = await db(lambda s: s.scalar(select(func.count()).select_from(LoginAttempt).where(LoginAttempt.user_id == p.id)))
    assert kept == 1


# ------------------------------------------------------------------ logins the server knows
async def test_the_long_token_is_only_in_a_cookie_scripts_cannot_read():
    p = await person()
    async with computer() as c:
        r = await sign_in(c, p)
        cookies = r.headers.get_list("set-cookie")
        token = c.cookies["session_80"]
        assert token not in r.text and "refresh_token" not in r.json()
        assert all("HttpOnly" in x and "SameSite=strict" in x and "Path=/" in x for x in cookies) and len(cookies) == 2
        kept = await db(lambda s: s.execute(select(LoginSession).where(LoginSession.user_id == p.id)))
        row = kept.scalar_one()
        assert token not in (row.token_hash, row.device_hash) and len(row.token_hash) == 64


async def test_a_renewal_changes_the_token_and_an_old_one_used_later_ends_the_login():
    p = await person()
    async with computer() as c, computer() as thief:
        access = (await sign_in(c, p)).json()["access_token"]
        stolen = c.cookies["session_80"]
        assert (await c.post("/api/auth/refresh")).status_code == 200
        assert c.cookies["session_80"] != stolen
        old = {"cookie": f"session_80={stolen}"}
        same_moment = await thief.post("/api/auth/refresh", headers=old)      # two tabs at once: the same new token, no harm
        assert same_moment.status_code == 200 and thief.cookies["session_80"] == c.cookies["session_80"]
        await set_login(p, last_used_at=attempts.now() - dt.timedelta(minutes=2))
        thief.cookies.clear()
        assert (await thief.post("/api/auth/refresh", headers=old)).status_code == 401
        assert (await c.post("/api/auth/refresh")).status_code == 401
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 401
    reason = await db(lambda s: s.scalar(select(LoginSession.ended_reason).where(LoginSession.user_id == p.id)))
    assert reason == "token_reused"


async def test_two_tabs_renewing_at_the_same_moment_both_stay_logged_in():
    p = await person()
    async with computer() as c:
        await sign_in(c, p)
        answers = await asyncio.gather(*(c.post("/api/auth/refresh") for _ in range(4)))
        assert {r.status_code for r in answers} == {200}
        assert (await c.post("/api/auth/refresh")).status_code == 200


@pytest.mark.parametrize("values", [
    {"last_used_at": attempts.now() - dt.timedelta(hours=12, minutes=1)}, {"expires_at": attempts.now() - dt.timedelta(minutes=1)}],
    ids=["12 hours without use", "7 days in all"])
async def test_a_login_ends_by_itself(values):
    p = await person()
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        until = await db(lambda s: s.scalar(select(LoginSession.expires_at).where(LoginSession.user_id == p.id)))
        assert dt.timedelta(days=6, hours=23) < until - attempts.now() <= dt.timedelta(days=7)
        await set_login(p, **values)
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 401
        assert (await c.post("/api/auth/refresh")).status_code == 401


async def test_a_renewal_does_not_make_a_login_longer_than_seven_days():
    p = await person()
    until = select(LoginSession.expires_at).where(LoginSession.user_id == p.id)
    async with computer() as c:
        await sign_in(c, p)
        before = await db(lambda s: s.scalar(until))
        await c.post("/api/auth/refresh")
        assert await db(lambda s: s.scalar(until)) == before


async def test_logging_out_ends_the_login_on_the_server():
    p = await person()
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 200
        assert (await c.post("/api/auth/logout")).status_code == 204
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 401
        assert (await c.post("/api/auth/refresh")).status_code == 401


async def test_a_new_password_ends_the_logins_everywhere_and_the_old_one_stops():
    p = await person()
    async with computer() as here, computer() as phone:
        access = (await sign_in(here, p)).json()["access_token"]
        other = (await sign_in(phone, p)).json()["access_token"]
        url = "/api/auth/my/password"
        assert (await here.post(url, headers=h(access), json={"password": "wrong", "new_password": LONG})).status_code == 422
        assert (await here.post(url, headers=h(access), json={"password": GOOD, "new_password": GOOD})).status_code == 422
        r = await here.post(url, headers=h(access), json={"password": GOOD, "new_password": LONG})
        assert r.status_code == 200, r.text
        assert (await here.get("/api/auth/me", headers=h(r.json()["access_token"]))).status_code == 200
        for c, t in ((phone, other), (here, access)):
            assert (await c.get("/api/auth/me", headers=h(t))).status_code == 401
        assert (await phone.post("/api/auth/refresh")).status_code == 401
        assert (await sign_in(phone, p)).status_code == 401 and (await sign_in(phone, p, LONG)).status_code == 200


async def test_an_admin_sees_and_ends_the_logins_of_a_person(client, admin_token):
    p = await person()
    async with computer(**{"user-agent": "Mozilla/5.0 (Windows NT 10.0) Chrome/130 Safari/537"}) as a, computer() as b:
        one = (await sign_in(a, p)).json()["access_token"]
        two_ = (await sign_in(b, p)).json()["access_token"]
        rows = (await client.get(f"/api/rbac/users/{p.id}/logins", headers=h(admin_token))).json()
        assert [r["device"] for r in rows] == ["Unknown program", "Chrome on Windows"]
        r = await client.post(f"/api/rbac/users/{p.id}/end-logins?login_id={rows[1]['id']}", headers=h(admin_token))
        assert r.status_code == 204
        assert (await a.get("/api/auth/me", headers=h(one))).status_code == 401
        assert (await b.get("/api/auth/me", headers=h(two_))).status_code == 200
        assert (await client.post(f"/api/rbac/users/{p.id}/end-logins", headers=h(admin_token))).status_code == 204
        assert (await b.get("/api/auth/me", headers=h(two_))).status_code == 401


async def test_a_new_password_from_the_admin_and_a_switched_off_login_end_at_once(client, admin_token):
    p = await person()
    async with computer() as c:
        for change in ({"password": LONG}, {"is_active": False}):
            await sign_in(c, p)
            assert await count(p) == 1
            r = await client.put(f"/api/rbac/users/{p.id}", headers=h(admin_token), json=change)
            assert r.status_code == 200, r.text
            assert await count(p) == 0
            p.password = LONG


async def test_nobody_changes_their_own_password_without_the_present_one():
    p = await person("Admin")
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        r = await c.put(f"/api/rbac/users/{p.id}", headers=h(access), json={"password": LONG})
        assert (r.status_code, r.json()["message"]) == (422, "Change your own password in My login.")
        r = await c.post("/api/auth/my/password", headers=h(access), json={"password": LONG, "new_password": LONG + " two"})
        assert (r.status_code, await count(p)) == (422, 1)
        assert (await sign_in(c, p)).status_code == 200                                   # still the present password


async def test_a_person_ends_their_other_logins():
    p, stranger = await person(), await person()
    async with computer() as here, computer() as phone, computer() as c:
        access = (await sign_in(here, p)).json()["access_token"]
        await sign_in(phone, p)
        await sign_in(c, stranger)
        mine = (await here.get("/api/auth/my", headers=h(access))).json()
        assert [x["this_one"] for x in mine["logins"]] == [False, True]
        theirs = await db(lambda s: s.scalar(select(LoginSession.id).where(LoginSession.user_id == stranger.id)))
        assert (await here.post(f"/api/auth/my/logins/end?login_id={theirs}", headers=h(access))).status_code == 404
        assert (await here.post("/api/auth/my/logins/end", headers=h(access))).status_code == 204
        assert (await phone.post("/api/auth/refresh")).status_code == 401
        assert (await here.post("/api/auth/refresh")).status_code == 200
        assert await count(stranger) == 1


async def test_a_branch_or_permission_taken_away_works_at_the_next_click(client, admin_token, two):  # noqa: F811
    from tests._branches import login
    ah = h(admin_token)
    p = await login(client, ah, ["customer:read"], two.one, two.two)
    assert (await client.get("/api/customers", headers=at(p.h, two.two))).status_code == 200
    from app.modules.branches.models import EmployeeBranch
    await db(lambda s: s.execute(update(EmployeeBranch).where(
        EmployeeBranch.employee_id == p.employee_id, EmployeeBranch.branch_id == two.two).values(is_active=False)))
    assert (await client.get("/api/customers", headers=at(p.h, two.two))).status_code == 403
    r = await client.put(f"/api/rbac/users/{p.user_id}", headers=ah, json={"permission_codes": []})
    assert r.status_code == 200
    assert (await client.get("/api/customers", headers=at(p.h, two.one))).status_code == 403


async def test_a_token_of_another_instance_is_refused_even_with_the_same_key(client, monkeypatch):
    p = await person()
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        monkeypatch.setattr(settings, "instance_letter", "B")
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 401
        monkeypatch.undo()
        assert (await c.get("/api/auth/me", headers=h(access))).status_code == 200
    old = jwt.encode({"sub": str(p.id), "type": "access", "exp": time.time() + 600}, settings.secret_key, algorithm="HS256")
    assert (await client.get("/api/auth/me", headers=h(old))).status_code == 401          # one from before the upgrade
    somebody_elses = create_access_token(1, await db(lambda s: s.scalar(select(LoginSession.id).where(LoginSession.user_id == p.id))))
    assert (await client.get("/api/auth/me", headers=h(somebody_elses))).status_code == 401


# ------------------------------------------------------------------ the second step
def test_the_codes_are_those_of_the_standard():
    """RFC 6238, appendix B (SHA-1), the last six digits."""
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert [second_step.code_at(secret, t // 30) for t in (59, 1111111109, 1234567890, 20000000000)] == ["287082", "081804", "005924", "353130"]


async def test_login_with_the_second_step():
    p = await person()
    async with computer() as c, computer() as phone:
        access = (await sign_in(c, p)).json()["access_token"]
        await sign_in(phone, p)
        secret, codes = await step_on(c, access, p)
        assert len(set(codes)) == 10 and await count(p) == 1                 # the other logins ended
        r = await sign_in(c, p)
        assert r.json()["second_step"] and r.json()["access_token"] == "" and "session_80" not in c.cookies
        ticket = r.json()["ticket"]
        assert (await c.get("/api/auth/me", headers=h(ticket))).status_code == 401
        url = "/api/auth/second-step"
        assert (await c.post(url, json={"ticket": ticket, "code": now_code(secret)})).status_code == 401      # used at the set-up
        good = {"ticket": ticket, "code": now_code(secret, 1)}
        assert (await phone.post(url, json=good)).status_code == 401         # the ticket belongs to the computer of the password
        r = await c.post(url, json=good)
        assert r.status_code == 200 and (await c.get("/api/auth/me", headers=h(r.json()["access_token"]))).status_code == 200
        assert (await c.post(url, json=good)).status_code == 401             # a code works once
        row = await db(lambda s: s.scalar(select(UserSecondStep).where(UserSecondStep.user_id == p.id)))
        assert secret not in row.secret_encrypted and not any(x.replace("-", "") in str(row.recovery_codes) for x in codes)


async def test_one_code_sent_many_times_at_once_opens_one_login():
    p = await person()
    async with computer() as c:
        secret, _ = await step_on(c, (await sign_in(c, p)).json()["access_token"], p)
        await forget_code(p)
        ticket = (await sign_in(c, p)).json()["ticket"]
        body = {"ticket": ticket, "code": now_code(secret)}
        answers = [r.status_code for r in await asyncio.gather(*(c.post("/api/auth/second-step", json=body) for _ in range(5)))]
    assert answers.count(200) == 1, answers


async def test_wrong_codes_wait_too_and_a_right_password_does_not_help():
    p = await person()
    async with computer() as c, computer() as stranger:
        await step_on(c, (await sign_in(c, p)).json()["access_token"], p)
        ticket = (await sign_in(stranger, p)).json()["ticket"]
        for _ in range(6):
            assert (await stranger.post("/api/auth/second-step", json={"ticket": ticket, "code": "000000"})).status_code == 401
        ticket = (await sign_in(stranger, p)).json()["ticket"]
        r = await stranger.post("/api/auth/second-step", json={"ticket": ticket, "code": "000000"})
        assert r.status_code == 429


async def test_a_recovery_code_works_once():
    p = await person()
    async with computer() as c:
        _, codes = await step_on(c, (await sign_in(c, p)).json()["access_token"], p)
        for expected in (200, 401):
            ticket = (await sign_in(c, p)).json()["ticket"]
            r = await c.post("/api/auth/second-step", json={"ticket": ticket, "code": codes[3].lower(), "recovery": True})
            assert r.status_code == expected, r.text
            if expected == 200:
                access = r.json()["access_token"]
        assert (await c.get("/api/auth/my", headers=h(access))).json()["recovery_left"] == 9
        new = await c.post("/api/auth/my/second-step/codes", headers=h(access), json={"code": codes[4]})
        assert new.status_code == 200 and not set(new.json()["codes"]) & set(codes)
        assert (await c.get("/api/auth/my", headers=h(access))).json()["recovery_left"] == 10


async def test_a_new_phone_needs_the_old_one_or_a_recovery_code():
    p = await person()
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        old, codes = await step_on(c, access, p)
        url = "/api/auth/my/second-step/start"
        assert (await c.post(url, headers=h(access), json={"password": GOOD})).status_code == 422
        start = await c.post(url, headers=h(access), json={"password": GOOD, "code": codes[0]})
        assert start.status_code == 200, start.text
        await forget_code(p)
        ticket = (await sign_in(c, p)).json()["ticket"]                        # not confirmed yet: the old phone still works
        assert (await c.post("/api/auth/second-step", json={"ticket": ticket, "code": now_code(old)})).status_code == 200


async def test_turning_it_off_needs_the_password_and_a_code():
    p = await person()
    async with computer() as c:
        access = (await sign_in(c, p)).json()["access_token"]
        _, codes = await step_on(c, access, p)
        url = "/api/auth/my/second-step/off"
        assert (await c.post(url, headers=h(access), json={"password": GOOD, "code": "000000"})).status_code == 422
        assert (await c.post(url, headers=h(access), json={"password": GOOD, "code": codes[0]})).status_code == 204
        assert (await sign_in(c, p)).json()["second_step"] is False


async def test_another_admin_resets_a_lost_phone(client, admin_token):
    p, admin, staff = await person(), await person("Admin"), await person()
    async with computer() as c, computer() as a:
        await step_on(c, (await sign_in(c, p)).json()["access_token"], p)
        access = (await sign_in(a, admin)).json()["access_token"]
        secret, _ = await step_on(a, access, admin)
        await forget_code(admin)
        url = f"/api/rbac/users/{p.id}/reset-second-step"
        assert (await a.post(url, headers=h(access), json={"password": GOOD, "code": "000000"})).status_code == 422
        assert (await a.post(f"/api/rbac/users/{admin.id}/reset-second-step", headers=h(access),
                             json={"password": GOOD, "code": now_code(secret)})).status_code == 422
        r = await a.post(url, headers=h(access), json={"password": GOOD, "code": now_code(secret)})
        assert r.status_code == 204, r.text
        assert await count(p) == 0 and (await sign_in(c, p)).json()["second_step"] is False
        r = await client.put(f"/api/rbac/users/{staff.id}", headers=h(admin_token), json={"permission_codes": ["user:manage"]})
        manager = (await sign_in(c, staff)).json()["access_token"]
        assert (await c.post(url, headers=h(manager), json={"password": GOOD})).status_code == 403
        for path in ("end-logins", "end-wait"):
            assert (await c.post(f"/api/rbac/users/{admin.id}/{path}", headers=h(manager))).status_code == 403
    entry = await db(lambda s: s.scalar(select(AuditLog).where(AuditLog.action == "second_step_reset", AuditLog.entity_id == p.id)))
    assert entry.actor_user_id == admin.id


async def test_the_overview_shows_tries_and_alerts_and_the_wait_can_be_ended(client, admin_token):
    p = await person()
    async with computer() as c:
        for _ in range(6):
            await sign_in(c, p, "wrong")
        assert (await sign_in(c, p)).status_code == 429
        view = (await client.get("/api/rbac/logins", headers=h(admin_token))).json()
        row = next(x for x in view["people"] if x["user_id"] == p.id)
        assert (row["wrong_today"], row["waiting"], row["alert"], row["open_logins"]) == (6, True, False, 0)
        assert (await client.post(f"/api/rbac/users/{p.id}/end-wait", headers=h(admin_token))).status_code == 204
        assert (await sign_in(c, p)).status_code == 200

    async def twenty(s):
        s.add_all(LoginAttempt(user_id=p.id, name_hash=attempts.name_hash(p.name), ip_address="203.0.113.77", device_hash="x", step="password",
                               result="wrong", created_at=attempts.now()) for _ in range(20))
    await db(twenty)
    view = (await client.get("/api/rbac/logins", headers=h(admin_token))).json()
    assert any(p.name in a and "20" in a for a in view["alerts"])


def test_a_new_key_reads_what_the_old_one_wrote(monkeypatch):
    from pydantic import SecretStr
    one, two_ = (base64.b64encode(x * 32).decode() for x in (b"a", b"b"))
    monkeypatch.setattr(settings, "second_step_keys", SecretStr(f"1:{one}"))
    data, version = second_step.encrypt("secret", "user:1")
    monkeypatch.setattr(settings, "second_step_keys", SecretStr(f"1:{one},2:{two_}"))
    assert second_step.decrypt(data, version, "user:1") == "secret" and second_step.encrypt("x", "user:1")[1] == 2
    with pytest.raises(second_step.KeyMissing):
        second_step.decrypt(data, version, "user:2")                          # not one person's secret for another
    monkeypatch.setattr(settings, "second_step_keys", SecretStr(f"2:{two_}"))
    with pytest.raises(second_step.KeyMissing):
        second_step.decrypt(data, version, "user:1")


# ------------------------------------------------------------------ a server on the internet
async def test_on_a_server_nothing_opens_before_the_compulsory_second_step(server):
    p = await person("Admin", LONG)
    async with server_computer() as c:
        r = await sign_in(c, p)
        assert r.json()["user"]["setup"] == "second_step"
        access = r.json()["access_token"]
        r = await c.get("/api/customers", headers=h(access))
        assert r.status_code == 403 and r.json()["code"] == "login_setup" and r.json()["details"] == {"setup": "second_step"}
        await step_on(c, access, p)
        assert (await c.get("/api/customers", headers=h(access))).status_code == 200
        r = await c.post("/api/auth/my/second-step/off", headers=h(access), json={"password": LONG, "code": "000000"})
        assert r.status_code == 409


async def test_on_a_server_the_cookie_is_safe_and_only_the_erps_pages_may_renew(server):
    p = await person(password=LONG)
    async with server_computer() as c:
        r = await sign_in(c, p)
        assert r.status_code == 200, r.text
        cookies = r.headers.get_list("set-cookie")
        assert all(x.startswith("__Host-") and "Secure" in x and "HttpOnly" in x and "Domain" not in x for x in cookies)
        for origin in ({"origin": "https://evil.test"}, {"origin": "https://shop.test.evil.test"}, {"origin": ""}):
            assert (await c.post("/api/auth/refresh", headers=origin)).status_code == 403
        assert (await c.post("/api/auth/refresh")).status_code == 200


async def test_on_a_server_passwords_are_longer(server, client):
    admin = await person("Admin", LONG)
    async with server_computer() as c, server_computer() as d:
        access = (await sign_in(c, admin)).json()["access_token"]
        await step_on(c, access, admin)
        roles = {r["name"]: r["id"] for r in (await c.get("/api/rbac/roles", headers=h(access))).json()}

        async def make(password, role="Employee", codes=()):
            return (await c.post("/api/rbac/users", headers=h(access), json={
                "username": f"n{uuid.uuid4().hex[:8]}", "password": password, "role_id": roles[role], "permission_codes": list(codes)})).status_code
        assert await make("x" * 14) == 422 and await make("x" * 15) == 201
        for role, codes in (("Admin", ()), ("Accountant", ()), ("Employee", ("branch:all",)), ("Employee", ("report:all_branches",))):
            assert await make("x" * 9, role, codes) == 422 and await make("x" * 10, role, codes) == 201
        short = await person(password="short-one")                             # from before the rule
        r = await sign_in(d, short)
        assert r.json()["user"]["setup"] == "password"
        assert (await d.get("/api/customers", headers=h(r.json()["access_token"]))).json()["details"] == {"setup": "password"}
        r = await d.post("/api/auth/my/password", headers=h(r.json()["access_token"]), json={"password": "short-one", "new_password": LONG})
        assert r.status_code == 200 and r.json()["user"]["setup"] == ""


async def test_an_admin_only_over_the_private_connection_when_switched_on(monkeypatch):
    monkeypatch.setattr(settings, "admin_networks", ["10.8.0.0/24"])
    admin, p = await person("Admin"), await person()
    async with computer(ip="198.51.100.4") as outside, computer(ip="10.8.0.7") as inside:
        assert (await sign_in(outside, admin)).status_code == 403
        assert (await sign_in(outside, p)).status_code == 200
        assert (await sign_in(inside, admin)).status_code == 200


async def test_an_unsafe_server_does_not_start(server, monkeypatch):
    from pydantic import SecretStr
    monkeypatch.setattr(settings, "secret_key", "s" * 40)
    monkeypatch.setattr(settings, "instance_uid", "some-database")
    assert start_check.settings_problems() == []
    for name, bad in (("secret_key", start_check.default_of("secret_key")), ("secret_key", "short"), ("public_url", "http://shop.test"),
                      ("public_url", ""), ("instance_uid", ""), ("second_step_keys", SecretStr("")), ("second_step_keys", SecretStr("1:abc"))):
        with monkeypatch.context() as m:
            m.setattr(settings, name, bad)
            assert len(start_check.settings_problems()) == 1, name
    with pytest.raises(start_check.UnsafeStart, match="default password"):     # the test database has admin / admin123
        await db(start_check.check)
    monkeypatch.setattr(settings, "environment", "development")
    await db(start_check.check)


async def test_the_first_admin_of_a_server_gets_a_random_password_shown_once(server, monkeypatch):
    from app.seed import _seed_admin_user
    name = f"first-{uuid.uuid4().hex[:6]}"
    monkeypatch.setattr(settings, "seed_admin_username", name)

    async def make(s):
        return await _seed_admin_user(s, await s.scalar(select(Role).where(Role.name == "Admin")))
    password = await db(make)
    assert len(password) >= 20 and password != settings.seed_admin_password and await db(make) == ""
    async with server_computer() as c:
        r = await sign_in(c, SimpleNamespace(name=name, password=password))
        assert r.json()["user"]["setup"] == "password"


async def test_the_command_on_the_server_brings_back_a_locked_out_admin():
    admin, staff = await person("Admin"), await person()
    async with computer() as c:
        await step_on(c, (await sign_in(c, admin)).json()["access_token"], admin)
        with pytest.raises(SystemExit):
            await reset_admin.reset(staff.name)
        password = await reset_admin.reset(admin.name)
        assert await count(admin) == 0 and (await sign_in(c, admin)).status_code == 401
        r = await sign_in(c, admin, password)
        assert r.json()["second_step"] is False and r.json()["user"]["setup"] == "password"
    entry = await db(lambda s: s.scalar(select(AuditLog).where(AuditLog.action == "admin_reset_on_server", AuditLog.entity_id == admin.id)))
    assert entry is not None and entry.actor_user_id is None


def test_the_help_pages_are_closed_on_a_server():
    import os
    import subprocess
    import sys
    code = "from app.main import app; print(app.docs_url, app.redoc_url, app.openapi_url)"
    for environment, expected in (("production", "None None None"), ("development", "/docs /redoc /openapi.json")):
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env={**os.environ, "ENVIRONMENT": environment})
        assert out.stdout.strip() == expected, out.stderr[-500:]


def test_the_name_of_a_computer_is_readable():
    assert sessions.named("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Version/18 Safari/604") == "Safari on iPhone"
    assert sessions.named("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15) Chrome/130 Safari/537 Edg/130") == "Edge on Mac"
    assert sessions.named("") == "Unknown program"
