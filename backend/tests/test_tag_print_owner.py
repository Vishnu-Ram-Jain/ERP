"""The owner's identity for owner decisions (``tag_print/owner.py``): a named user AND a passphrase only the owner
knows. Being signed in as the only active Admin is not enough. Every passphrase here is invented."""
import asyncio
import copy
import datetime as dt
import logging

import pytest
from sqlalchemy import func, select, text, update
from starlette.requests import Request

from app.audit.models import AuditLog
from app.core.config import Settings, settings
from app.core.database import AsyncSessionLocal
from app.core.security import verify_password
from app.modules.tag_print import owner, owner_setup
from app.modules.tag_print.models import TagPrintConfigVersion
from tests._tag_physical import MEASURED, OWNER, OWNER_PASSPHRASE, name_the_owner, readiness
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _get, _put, _save
from tests.test_tag_print_physical_gate import _generation
from tests.test_tagging_hardening import _employee
from tests import _clock


@pytest.fixture
async def margins(client, admin_token):
    """(headers, a save that marks one margin as approved by the owner)."""
    h = _h(admin_token)
    await _save(client, h, MEASURED)
    cur = await _get(client, h)
    cfg = copy.deepcopy(cur["config"])
    cfg["physical"]["layout"]["margin_top_mm"]["approval"] = "owner_approved"
    yield h, lambda headers: _put(client, headers, cfg, cur["version"])
    async with AsyncSessionLocal() as s:                       # a lock must not outlive the test
        await s.execute(update(AuditLog).where(AuditLog.action == owner.AUDIT_FAILED).values(action="test_reset"))
        await s.commit()


async def _state() -> tuple:
    async with AsyncSessionLocal() as s:
        versions = (await s.execute(select(func.count()).select_from(TagPrintConfigVersion))).scalar_one()
    return versions, await _generation()


async def _refused(r, code: str, reason: str, before: tuple) -> None:
    assert r.status_code in (403, 422) and r.json()["code"] == code and reason in r.json()["message"], r.text
    assert await _state() == before


@pytest.mark.asyncio
async def test_the_only_admin_without_the_passphrase_is_not_the_owner(client, margins, monkeypatch):
    h, approve = margins
    before = await _state()
    await _refused(await approve(h), "layout_approval_owner_only", "passphrase is required", before)
    await _refused(await approve({**h, **OWNER}), "owner_identity_not_configured", "not set up", before)
    name_the_owner(monkeypatch)
    await _refused(await approve(h), "layout_approval_owner_only", "passphrase is required", before)
    # The shared login password is not the passphrase.
    await _refused(await approve({**h, owner.HEADER: settings.seed_admin_password}), "owner_passphrase_wrong", "", before)
    ok = await approve({**h, **OWNER})
    assert ok.status_code == 200, ok.text
    assert ok.json()["config"]["physical"]["layout"]["margin_top_mm"]["approval"] == "owner_approved"
    async with AsyncSessionLocal() as s:
        entry = (await s.execute(select(AuditLog).where(AuditLog.action == "tag_print_config.save")
                                 .order_by(AuditLog.id.desc()).limit(1))).scalar_one()
    assert entry.after["owner_approved"] == ["margin_top_mm"] and len(entry.after["owner_key_id"]) == 12
    assert OWNER_PASSPHRASE not in str(entry.after)


@pytest.mark.asyncio
async def test_another_user_with_the_passphrase_is_not_the_owner(client, margins, monkeypatch):
    h, approve = margins
    name_the_owner(monkeypatch)
    _uid, employee = await _employee(client, h, ["tag_print_settings:manage"])
    before = await _state()
    await _refused(await approve({**employee, **OWNER}), "owner_authority_required", "shop owner", before)
    assert (await readiness(client, employee))["owner_authority"]["you_are_owner"] is False
    assert (await readiness(client, h))["owner_authority"] == {
        "active_admins": 1, "unambiguous": True, "identity_configured": True, "you_are_owner": True}
    monkeypatch.setattr(settings, "tag_print_owner_username", "somebody_else")          # the Admin is not the named owner
    await _refused(await approve({**h, **OWNER}), "owner_authority_required", "shop owner", before)


@pytest.mark.asyncio
async def test_wrong_passphrases_are_recorded_and_lock_the_check_for_a_while(client, margins, monkeypatch):
    h, approve = margins
    name_the_owner(monkeypatch)
    before = await _state()
    for _ in range(owner.MAX_FAILURES):
        await _refused(await approve({**h, owner.HEADER: "a wrong passphrase"}), "owner_passphrase_wrong", "", before)
    await _refused(await approve({**h, **OWNER}), "owner_verification_locked", "Wait", before)      # even the right one
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(select(AuditLog).where(AuditLog.action == owner.AUDIT_FAILED))).scalars().all()
        assert len(rows) == owner.MAX_FAILURES and all(r.after is None for r in rows)               # never what was typed
        await s.execute(update(AuditLog).where(AuditLog.action == owner.AUDIT_FAILED).values(
            created_at=_clock.now() - dt.timedelta(minutes=owner.LOCK_MINUTES + 1)))
        await s.commit()
    assert (await approve({**h, **OWNER})).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", ["", "not a hash", "$argon2id$broken"])
async def test_a_missing_or_broken_setting_refuses_every_owner_decision(client, margins, monkeypatch, stored):
    h, approve = margins
    name_the_owner(monkeypatch)
    monkeypatch.setattr(settings, "tag_print_owner_passphrase_hash", stored)
    await _refused(await approve({**h, **OWNER}), "owner_identity_not_configured", "not set up", await _state())


def test_the_setup_tool_prints_settings_the_server_accepts_and_never_the_passphrase(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("builtins.input", lambda _: "admin")
    monkeypatch.setattr(owner_setup.getpass, "getpass", lambda _: OWNER_PASSPHRASE)
    owner_setup.main()
    printed = capsys.readouterr().out
    assert OWNER_PASSPHRASE not in printed
    env = tmp_path / "test.env"
    env.write_text("\n".join(line for line in printed.splitlines() if line.startswith("TAG_PRINT_")), encoding="utf-8")
    loaded = Settings(_env_file=env)
    assert loaded.tag_print_owner_username == "admin"
    assert verify_password(OWNER_PASSPHRASE, loaded.tag_print_owner_passphrase_hash)
    for weak in ("short", "x" * 129, " leading space here", "pässphrase not ascii"):
        assert owner_setup.problem(weak)
    monkeypatch.setattr(owner_setup.getpass, "getpass", lambda _: "short")
    with pytest.raises(SystemExit):
        owner_setup.main()


# --- how the passphrase travels, and where it must never appear (owner request 2026-12-20) -------------------
LAN = "192.168.1.20"
SHOP = f"http://{LAN}:8000"


def _request(client=("127.0.0.1", 1), scheme="http", **headers) -> Request:
    return Request({"type": "http", "method": "POST", "path": "/", "scheme": scheme, "server": ("erp", 80),
                    "client": client, "headers": [(k.replace("_", "-").encode(), v.encode()) for k, v in headers.items()]})


@pytest.mark.parametrize("request_, private", [
    (_request(), True),                                                              # the server computer itself
    (_request(("::1", 1)), True),
    (_request(origin="http://localhost:5173"), True),                                # its own browser
    (_request(origin="http://127.0.0.1:5173"), True),
    (_request((LAN, 1), "https", origin="https://erp.example"), True),
    (_request((LAN, 1), "https"), True),
    (_request((LAN, 1)), False),                                                     # plain HTTP over the network
    (_request((LAN, 1), x_forwarded_proto="https"), False),                          # only a trusted proxy may say so
    (_request(origin=SHOP), False),                                                  # behind a local proxy on plain HTTP
    (_request(x_forwarded_for=LAN), False),
    (_request(x_real_ip=LAN), False),
    (_request(forwarded=f"for={LAN}"), False),
    (_request((LAN, 1), "https", origin=SHOP), False),                               # the page itself came over HTTP
    (_request(origin="null"), False),
    (_request(origin="http://localhost.evil.example"), False),
    (_request(None), False),
])
def test_the_passphrase_is_accepted_only_over_https_or_on_this_computer(request_, private):
    assert owner.connection_is_private(request_) is private


@pytest.mark.asyncio
async def test_a_passphrase_sent_over_plain_http_is_not_even_checked(client, margins, monkeypatch):
    h, approve = margins
    name_the_owner(monkeypatch)
    checked = []
    monkeypatch.setattr(owner, "verify_password", lambda *a: checked.append(a) or True)
    before = await _state()
    for passphrase in (OWNER_PASSPHRASE, "a wrong one, but long enough"):
        await _refused(await approve({**h, owner.HEADER: passphrase, "Origin": SHOP}), "owner_connection_not_secure",
                       "not secure", before)
    async with AsyncSessionLocal() as s:
        assert (await s.execute(select(func.count()).select_from(AuditLog).where(
            AuditLog.action == owner.AUDIT_FAILED))).scalar_one() == 0
    assert not checked
    # Without the passphrase, plain HTTP is like any other page: the decision itself is what is refused.
    await _refused(await approve({**h, "Origin": SHOP}), "layout_approval_owner_only", "passphrase is required", before)


@pytest.mark.asyncio
async def test_parallel_guesses_cannot_outrun_the_lock(client, margins, monkeypatch):
    h, approve = margins
    name_the_owner(monkeypatch)
    answers = await asyncio.gather(*(approve({**h, owner.HEADER: f"a wrong passphrase {i}"}) for i in range(12)))
    codes = [r.json()["code"] for r in answers]
    assert codes.count("owner_passphrase_wrong") == owner.MAX_FAILURES
    assert codes.count("owner_verification_locked") == 12 - owner.MAX_FAILURES
    assert (await approve({**h, **OWNER})).json()["code"] == "owner_verification_locked"     # nor the right one, now


def test_only_an_argon2id_hash_counts(monkeypatch):
    from argon2 import PasswordHasher, Type
    name_the_owner(monkeypatch)
    assert settings.tag_print_owner_passphrase_hash.startswith("$argon2id$") and owner.configured()
    assert OWNER_PASSPHRASE not in settings.tag_print_owner_passphrase_hash
    weaker = PasswordHasher(type=Type.I, time_cost=1, memory_cost=8, parallelism=1).hash(OWNER_PASSPHRASE)
    for stored in (weaker, OWNER_PASSPHRASE, "$2b$12$abcdefghijklmnopqrstuv", ""):
        monkeypatch.setattr(settings, "tag_print_owner_passphrase_hash", stored)
        assert not owner.configured()


@pytest.mark.asyncio
async def test_the_passphrase_appears_in_no_log_no_answer_and_no_stored_row(client, margins, monkeypatch, caplog, capfd):
    h, approve = margins
    name_the_owner(monkeypatch)
    wrong = "a wrong passphrase to look for"
    with caplog.at_level(logging.DEBUG):
        answers = [await approve({**h, owner.HEADER: wrong}), await approve({**h, **OWNER, "Origin": SHOP}),
                   await client.put("/api/tag-print/config", headers={**h, **OWNER}, json={"bad": "body"}),
                   await approve({**h, **OWNER})]
    assert [r.status_code for r in answers] == [403, 403, 422, 200]
    captured = capfd.readouterr()
    async with AsyncSessionLocal() as s:
        tables = [t for (t,) in (await s.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "AND (table_name LIKE 'tag\\_print%' OR table_name = 'audit_logs')"))).all()]
        assert {"audit_logs", "tag_print_config_versions", "tag_print_requests"} <= set(tables)
        stored = "".join([str((await s.execute(text(f"SELECT * FROM {t}"))).all()) for t in tables])
    for secret in (wrong, OWNER_PASSPHRASE, settings.tag_print_owner_passphrase_hash):
        for place in (caplog.text, captured.out, captured.err, stored, *(r.text + str(r.headers) for r in answers)):
            assert secret not in place
