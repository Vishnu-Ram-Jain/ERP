"""Customers, Phase 3: Address optional (item 6) and unique mobile numbers (item 7).

Owner decisions 2026-12-09:
* "+91 98480 12345", "098480 12345", "98480-12345" and "9848012345" are the same number;
* active and inactive customers keep their number; a deleted customer's number is free;
* the database refuses a duplicate too (migration a7c3e9d1b5f2), so two simultaneous saves
  cannot both take a number;
* Address is optional; Pincode stays mandatory.
"""
import asyncio
import os
import random
import sqlite3
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

import pytest

from app.modules.customers.mobile import normalise_mobile

BACKEND = Path(__file__).resolve().parent.parent


def _h(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _number() -> str:
    """A 10-digit mobile no other test uses (the test database is shared)."""
    return "7" + "".join(random.choice("0123456789") for _ in range(9))


def _spaced(n: str) -> str:
    return f"{n[:5]} {n[5:]}"


def _body(mobile: str, **extra) -> dict:
    return {"name": f"Mob {uuid.uuid4().hex[:6]}", "mobile": mobile, "address": "Manikonda",
            "pincode": "500089", **extra}


# --- normalisation -------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["+91 98480 12345", "098480 12345", "98480-12345", "9848012345",
                                 "0091 98480 12345", "91-9848012345", " (98480) 12345 "])
def test_the_owner_examples_are_one_number(raw):
    assert normalise_mobile(raw) == "9848012345"


@pytest.mark.parametrize("raw, expected", [
    ("", None), (None, None), ("abc", None),
    ("040 2345 6789", "4023456789"),          # a trunk 0 + 10 digits
    ("12345", "12345"),                       # other lengths are kept as their digits
    ("919848012345678", "919848012345678"),
])
def test_normalisation_edges(raw, expected):
    assert normalise_mobile(raw) == expected


def test_the_migration_uses_the_same_rule():
    """The migration holds a frozen copy of normalise_mobile: they must agree."""
    import importlib.util
    path = BACKEND / "alembic" / "versions" / "a7c3e9d1b5f2_customer_mobile_unique.py"
    spec = importlib.util.spec_from_file_location("mig_a7c3", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for raw in ["+91 98480 12345", "098480 12345", "0091 98480 12345", "12345", "", None, "x", "040 2345 6789"]:
        assert mod._normalise(raw) == normalise_mobile(raw), raw


# --- Address and Pincode (item 6) -------------------------------------------------------

@pytest.mark.asyncio
async def test_address_is_optional(client, admin_token):
    h = _h(admin_token)
    body = _body(_number())
    body.pop("address")
    r = await client.post("/api/customers", headers=h, json=body)
    assert r.status_code == 201, r.text
    assert r.json()["address"] == ""
    blank = _body(_number(), address="   ")
    r2 = await client.post("/api/customers", headers=h, json=blank)
    assert r2.status_code == 201 and r2.json()["address"] == "", r2.text
    # Modify without an address keeps working too.
    upd = {**body, "address": ""}
    r3 = await client.put(f"/api/customers/{r.json()['id']}", headers=h, json=upd)
    assert r3.status_code == 200, r3.text


@pytest.mark.asyncio
async def test_pincode_is_still_mandatory(client, admin_token):
    h = _h(admin_token)
    for pin in (None, "", "   "):
        body = _body(_number())
        if pin is None:
            body.pop("pincode")
        else:
            body["pincode"] = pin
        assert (await client.post("/api/customers", headers=h, json=body)).status_code == 422


@pytest.mark.asyncio
async def test_an_existing_address_is_kept(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/customers", headers=h, json=_body(_number(), address="Plot 7, Manikonda"))
    got = (await client.get(f"/api/customers/{r.json()['id']}", headers=h)).json()
    assert got["address"] == "Plot 7, Manikonda"


# --- uniqueness (item 7) ----------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_same_number_in_any_format_is_refused(client, admin_token):
    h = _h(admin_token)
    n = _number()
    first = await client.post("/api/customers", headers=h, json=_body(_spaced(n)))
    assert first.status_code == 201, first.text
    holder = first.json()
    for variant in (n, f"+91 {_spaced(n)}", f"0{n}", f"{n[:5]}-{n[5:]}"):
        r = await client.post("/api/customers", headers=h, json=_body(variant))
        assert r.status_code == 409, (variant, r.text)
        body = r.json()
        assert body["code"] == "conflict"
        assert holder["name"] in body["message"] and holder["code"] in body["message"]
        assert body["details"] == {"field": "mobile", "customer_id": holder["id"]}
    # The number is shown as entered; the normalised form is internal.
    assert (await client.get(f"/api/customers/{holder['id']}", headers=h)).json()["mobile"] == _spaced(n)


@pytest.mark.asyncio
async def test_inactive_customers_keep_their_number(client, admin_token):
    h = _h(admin_token)
    n = _number()
    c = (await client.post("/api/customers", headers=h, json=_body(n))).json()
    r = await client.patch(f"/api/customers/{c['id']}/active", headers=h, json={"is_active": False})
    assert r.status_code == 200, r.text
    assert (await client.post("/api/customers", headers=h, json=_body(n))).status_code == 409


@pytest.mark.asyncio
async def test_a_deleted_customers_number_is_free(client, admin_token):
    h = _h(admin_token)
    n = _number()
    c = (await client.post("/api/customers", headers=h, json=_body(n))).json()
    assert (await client.delete(f"/api/customers/{c['id']}", headers=h)).status_code == 204
    r = await client.post("/api/customers", headers=h, json=_body(f"+91{n}"))
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_editing_keeps_or_changes_the_number(client, admin_token):
    h = _h(admin_token)
    a_no, b_no = _number(), _number()
    a = (await client.post("/api/customers", headers=h, json=_body(a_no))).json()
    b = (await client.post("/api/customers", headers=h, json=_body(b_no))).json()
    # Same number (even reformatted): fine.
    r = await client.put(f"/api/customers/{a['id']}", headers=h, json=_body(_spaced(a_no), name=a["name"]))
    assert r.status_code == 200, r.text
    # B's number: refused, and A is unchanged.
    r = await client.put(f"/api/customers/{a['id']}", headers=h, json=_body(b_no, name="Changed"))
    assert r.status_code == 409 and b["code"] in r.json()["message"], r.text
    got = (await client.get(f"/api/customers/{a['id']}", headers=h)).json()
    assert got["name"] == a["name"] and got["mobile"] == _spaced(a_no)
    # A free number: fine.
    assert (await client.put(f"/api/customers/{a['id']}", headers=h, json=_body(_number()))).status_code == 200


@pytest.mark.asyncio
async def test_two_simultaneous_creates_give_one_customer(client, admin_token):
    h = _h(admin_token)
    n = _number()
    results = await asyncio.gather(*(client.post("/api/customers", headers=h, json=_body(v))
                                     for v in (n, f"+91 {n}", f"0{n}")))
    codes = sorted(r.status_code for r in results)
    assert codes.count(201) == 1, [r.text for r in results]
    assert all(c in (201, 409) for c in codes), [r.text for r in results]
    found = (await client.get("/api/customers", headers=h, params={"f_mobile": n[-6:], "page_size": 50})).json()
    assert sum(1 for x in found["items"] if normalise_mobile(x["mobile"]) == n) == 1


@pytest.mark.asyncio
async def test_the_database_itself_refuses_a_duplicate(client, admin_token):
    """A save that passes the check because another took the number in between is still
    refused by the unique index, and answered as a 409 (not a 500)."""
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal as SessionLocal
    from app.modules.customers import service
    from app.modules.customers.models import Customer
    from app.modules.customers.schemas import CustomerCreate

    h = _h(admin_token)
    n = _number()
    taken = (await client.post("/api/customers", headers=h, json=_body(n))).json()

    async def no_holder(session, mobile, *, exclude_id=None):   # the check sees nobody
        return normalise_mobile(mobile), None

    original = service.mobile_holder
    service.mobile_holder = no_holder
    try:
        async with SessionLocal() as s:
            from app.core.exceptions import ConflictError
            with pytest.raises(ConflictError) as err:
                await service.create_customer(s, CustomerCreate(**_body(f"0{n}")), 1)
    finally:
        service.mobile_holder = original
    assert "already used" in str(err.value.message)
    async with SessionLocal() as s:
        same = (await s.execute(select(Customer).where(Customer.mobile_normalized == n,
                                                        Customer.is_deleted.is_(False)))).scalars().all()
    assert [c.id for c in same] == [taken["id"]]


# --- the form's check (GET /customers/mobile-check) -------------------------------------

@pytest.mark.asyncio
async def test_mobile_check(client, admin_token):
    h = _h(admin_token)
    n = _number()
    c = (await client.post("/api/customers", headers=h, json=_body(n))).json()
    free = (await client.get("/api/customers/mobile-check", headers=h, params={"mobile": _number()})).json()
    assert free["available"] is True and free["customer"] is None
    used = (await client.get("/api/customers/mobile-check", headers=h, params={"mobile": f"+91 {_spaced(n)}"})).json()
    assert used == {"normalized": n, "available": False,
                    "customer": {"id": c["id"], "code": c["code"], "name": c["name"], "is_active": True}}
    own = (await client.get("/api/customers/mobile-check", headers=h,
                            params={"mobile": n, "exclude_id": c["id"]})).json()
    assert own["available"] is True
    blank = (await client.get("/api/customers/mobile-check", headers=h, params={"mobile": "  "})).json()
    assert blank == {"normalized": None, "available": True, "customer": None}


@pytest.mark.asyncio
async def test_mobile_check_needs_a_customer_permission_and_hides_names_without_read(client, admin_token):
    """A user who may create customers but not read them learns only that the number is
    taken; a user with no customer permission is refused."""
    h = _h(admin_token)
    n = _number()
    c = (await client.post("/api/customers", headers=h, json=_body(n))).json()

    async def user_with(perms: list[str]) -> dict:
        roles = (await client.get("/api/rbac/roles", headers=h)).json()
        emp_role = next(r for r in roles if r["name"] == "Employee")
        uname, pw = f"u{uuid.uuid4().hex[:8]}", "Passw0rd123"
        r = await client.post("/api/rbac/users", headers=h, json={
            "username": uname, "password": pw, "full_name": "T", "role_id": emp_role["id"],
            "permission_codes": perms})
        assert r.status_code == 201, r.text
        tok = (await client.post("/api/auth/login", data={"username": uname, "password": pw})).json()["access_token"]
        return _h(tok)

    creator = await user_with(["customer:create"])
    r = await client.get("/api/customers/mobile-check", headers=creator, params={"mobile": n})
    assert r.status_code == 200 and r.json()["available"] is False and r.json()["customer"] is None
    r = await client.post("/api/customers", headers=creator, json=_body(n))
    assert r.status_code == 409 and c["name"] not in r.json()["message"] and "another customer" in r.json()["message"]
    assert r.json()["details"]["customer_id"] is None

    outsider = await user_with(["dealer:read"])
    assert (await client.get("/api/customers/mobile-check", headers=outsider,
                             params={"mobile": n})).status_code == 403


# --- migration a7c3e9d1b5f2 -------------------------------------------------------------

def _alembic(db: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"}
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND, env=env,
                          capture_output=True, text=True, timeout=300)


def _insert_customer(con, cid, code, mobile, deleted=0):
    cols = {r[1]: r for r in con.execute("PRAGMA table_info(customers)")}
    values = {"id": cid, "code": code, "name": f"N{cid}", "mobile": mobile, "is_deleted": deleted,
              "is_active": 1, "is_chit_customer": 0}
    for name, (_, _, typ, notnull, default, pk) in cols.items():
        if name in values or pk or not notnull or default is not None:
            continue
        t = (typ or "").upper()
        values[name] = "2026-05-01 10:00:00" if "DATETIME" in t else (0 if any(k in t for k in ("INT", "NUM", "BOOL")) else "")
    con.execute(f"INSERT INTO customers ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
                list(values.values()))


@pytest.fixture
def scratch_db():
    with tempfile.TemporaryDirectory() as d:
        db = Path(d) / "mig.db"
        r = _alembic(db, "upgrade", "f6d2b8e4a7c1")
        assert r.returncode == 0, r.stderr[-3000:]
        yield db


def test_migration_backfills_and_round_trips(scratch_db):
    con = sqlite3.connect(scratch_db)
    _insert_customer(con, 1, "C1", "+91 98480 12345")
    _insert_customer(con, 2, "C2", "98480 12345", deleted=1)       # deleted: may share
    _insert_customer(con, 3, "C3", "  ")                           # no digits: reserves nothing
    _insert_customer(con, 4, "C4", "")
    _insert_customer(con, 5, "C5", "040-2345 6789")
    con.commit()
    before = con.execute("SELECT id, code, mobile, is_deleted FROM customers ORDER BY id").fetchall()
    con.close()

    assert _alembic(scratch_db, "upgrade", "a7c3e9d1b5f2").returncode == 0
    con = sqlite3.connect(scratch_db)
    got = dict(con.execute("SELECT id, mobile_normalized FROM customers"))
    assert got == {1: "9848012345", 2: "9848012345", 3: None, 4: None, 5: "4023456789"}
    assert con.execute("SELECT id, code, mobile, is_deleted FROM customers ORDER BY id").fetchall() == before
    with pytest.raises(sqlite3.IntegrityError):
        _insert_customer(con, 6, "C6", "x")
        con.execute("UPDATE customers SET mobile_normalized='9848012345' WHERE id=6")
    con.rollback()
    con.close()

    r = _alembic(scratch_db, "downgrade", "f6d2b8e4a7c1")
    assert r.returncode == 0, r.stderr[-3000:]
    con = sqlite3.connect(scratch_db)
    assert "mobile_normalized" not in {r[1] for r in con.execute("PRAGMA table_info(customers)")}
    assert con.execute("SELECT id, code, mobile, is_deleted FROM customers ORDER BY id").fetchall() == before
    con.close()
    assert _alembic(scratch_db, "upgrade", "a7c3e9d1b5f2").returncode == 0
    con = sqlite3.connect(scratch_db)
    assert dict(con.execute("SELECT id, mobile_normalized FROM customers"))[1] == "9848012345"
    con.close()


def test_migration_stops_on_duplicates_and_changes_nothing(scratch_db):
    con = sqlite3.connect(scratch_db)
    _insert_customer(con, 1, "C1", "+91 98480 12345")
    _insert_customer(con, 2, "C2", "098480-12345", deleted=0)
    _insert_customer(con, 3, "C3", "9000000001")
    con.commit()
    before = con.execute("SELECT * FROM customers ORDER BY id").fetchall()
    con.close()

    r = _alembic(scratch_db, "upgrade", "a7c3e9d1b5f2")
    assert r.returncode != 0
    assert "C1 (id 1)" in r.stderr and "C2 (id 2)" in r.stderr and "Nothing was changed" in r.stderr
    con = sqlite3.connect(scratch_db)
    assert con.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "f6d2b8e4a7c1"
    assert "mobile_normalized" not in {r[1] for r in con.execute("PRAGMA table_info(customers)")}
    assert con.execute("SELECT * FROM customers ORDER BY id").fetchall() == before
    con.close()
