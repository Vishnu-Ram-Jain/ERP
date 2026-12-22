"""Shared helpers of the coupon tests."""
import datetime as dt
import uuid

from sqlalchemy import func, select

from app.audit.models import AuditLog
from app.common.dates import business_today
from app.core.database import AsyncSessionLocal
from app.modules.coupons.models import Coupon

URL = "/api/coupons"
TODAY = business_today()
UNTIL = TODAY + dt.timedelta(days=30)
REASON = "Owner asked for it"


def key() -> str:
    return f"cpn-{uuid.uuid4().hex}"


def body(quantity=10, amount="500", **kw):
    return {"quantity": quantity, "amount": amount, "valid_from": TODAY.isoformat(), "valid_until": UNTIL.isoformat(),
            "description": "Festival Special Offer", **kw}


async def post(client, h, path, json, k=None):
    return await client.post(f"{URL}{path}", headers={**h, "Idempotency-Key": k or key()}, json=json)


async def lot(client, h, quantity=10, **kw) -> dict:
    r = await post(client, h, "/lots", body(quantity, **kw))
    assert r.status_code == 201, r.text
    return r.json()


async def reload(client, h, lot_id) -> dict:
    r = await client.get(f"{URL}/lots/{lot_id}", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def coupons(client, h, lot_id, **params) -> list[dict]:
    r = await client.get(f"{URL}/lots/{lot_id}/coupons", headers=h, params={"page_size": 1000, **params})
    assert r.status_code == 200, r.text
    return r.json()["items"]


async def request(client, h, lot_id, quantity=None, k=None, **kw) -> dict:
    r = await post(client, h, f"/lots/{lot_id}/print-requests", {"quantity": quantity, **kw}, k)
    assert r.status_code == 201, r.text
    return r.json()


def token() -> str:
    return uuid.uuid4().hex


async def handover(client, h, request_id, page=None):
    return await client.post(f"{URL}/print-requests/{request_id}/handover", headers=h, json={"page_token": page or token()})


async def answer(client, h, request_id, result="all", not_printed=(), note=""):
    return await client.post(f"{URL}/print-requests/{request_id}/outcome", headers=h,
                             json={"result": result, "not_printed": list(not_printed), "note": note})


async def printed(client, h, lot_id, quantity) -> dict:
    """Prints and confirms ``quantity`` coupons."""
    r = await request(client, h, lot_id, quantity)
    assert (await handover(client, h, r["id"])).status_code == 200
    a = await answer(client, h, r["id"])
    assert a.status_code == 200, a.text
    return a.json()


def counts(d: dict) -> tuple[int, int, int, int]:
    """(printed, waiting, remaining, cancelled before printing); they always add up to the quantity."""
    c = d["counts"]
    out = (c["printed"], c["waiting"], c["remaining"], c["cancelled_unprinted"])
    assert sum(out) == d["quantity"]
    return out


async def stored(lot_id: int) -> list[Coupon]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(Coupon).where(Coupon.lot_id == lot_id).order_by(Coupon.serial))).scalars())


async def count(model) -> int:
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(func.count()).select_from(model))).scalar_one()


async def audit(action: str, entity_id: int) -> list[AuditLog]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(select(AuditLog).where(AuditLog.action == action, AuditLog.entity_id == entity_id)
                                     .order_by(AuditLog.id))).scalars())
