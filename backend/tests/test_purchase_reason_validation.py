"""Cancellation and amendment reasons: 5-500 meaningful characters AFTER trimming.

Before the fix, the length was checked on the raw text and the service trimmed it
afterwards, so a reason of only spaces cancelled or amended a purchase with an empty
stored reason. A rejected request must change nothing; an accepted one stores the
trimmed reason (purchase, change history and audit log).
"""
import uuid

import pytest
from sqlalchemy import select

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from tests.test_purchase_lifecycle import _amend_body, _h, _posted, _tag
from tests.test_purchase_terminal_state import _snapshot

pytestmark = pytest.mark.asyncio

MAX = "R" * 500

REJECTED = [
    pytest.param("", id="empty"),
    pytest.param("     ", id="five-spaces"),
    pytest.param("          ", id="ten-spaces"),
    pytest.param("abc", id="abc"),
    pytest.param("  abc  ", id="padded-abc"),
    pytest.param("R" * 501, id="501-chars"),
    pytest.param("   " + "R" * 501 + "   ", id="501-chars-padded"),
]
ACCEPTED = [  # (sent, stored)
    pytest.param("Wrong purchase", "Wrong purchase", id="plain"),
    pytest.param("  Wrong purchase  ", "Wrong purchase", id="padded"),
    pytest.param(MAX, MAX, id="500-chars"),
    pytest.param("  " + MAX + "  ", MAX, id="500-chars-padded"),
]


async def _tagged_purchase(client, h):
    posted = await _posted(client, h)
    await _tag(client, h, posted, 0, 2)
    return posted


async def _audit(purchase_id, action):
    async with AsyncSessionLocal() as s:
        return (await s.execute(select(AuditLog).where(
            AuditLog.entity_type == "purchase", AuditLog.entity_id == purchase_id, AuditLog.action == action)
            .order_by(AuditLog.id))).scalars().all()


async def _history(client, h, pid):
    return (await client.get(f"/api/purchases/{pid}/history", headers=h)).json()


# ------------------------------------------------------------------ cancellation
@pytest.mark.parametrize("reason", REJECTED)
async def test_cancel_rejects_reasons_without_5_to_500_meaningful_chars(client, admin_token, reason):
    h = _h(admin_token)
    posted = await _tagged_purchase(client, h)
    before = await _snapshot(posted["id"])
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": reason})
    assert r.status_code == 422, r.text
    assert await _snapshot(posted["id"]) == before          # purchase, lines, pieces, history, audit
    assert before["purchase"]["status"] == "posted"


@pytest.mark.parametrize("sent,stored", ACCEPTED)
async def test_cancel_accepts_and_stores_the_trimmed_reason(client, admin_token, sent, stored):
    h = _h(admin_token)
    posted = await _tagged_purchase(client, h)
    r = await client.post(f"/api/purchases/{posted['id']}/cancel", headers=h, json={"reason": sent})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["cancel_reason"] == stored
    cancel_rows = [x for x in await _history(client, h, posted["id"]) if x["change_type"] == "cancel"]
    assert [x["reason"] for x in cancel_rows] == [stored]
    audit = await _audit(posted["id"], "cancel")
    assert len(audit) == 1 and audit[0].after["reason"] == stored
    pieces = (await _snapshot(posted["id"]))["products"]
    assert pieces and all(p["status"] == "reversed" for p in pieces)  # reversal itself unchanged


# ------------------------------------------------------------------ amendment
@pytest.mark.parametrize("reason", REJECTED)
async def test_amend_rejects_reasons_without_5_to_500_meaningful_chars(client, admin_token, reason):
    h = _h(admin_token)
    posted = await _tagged_purchase(client, h)
    before = await _snapshot(posted["id"])
    body = _amend_body(posted, invoice_no="INV-REASON-CHECK", reason=reason)
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 422, r.text
    assert await _snapshot(posted["id"]) == before


@pytest.mark.parametrize("sent,stored", ACCEPTED)
async def test_amend_accepts_and_stores_the_trimmed_reason(client, admin_token, sent, stored):
    h = _h(admin_token)
    posted = await _tagged_purchase(client, h)
    inv_ok = f"INV-REASON-OK-{uuid.uuid4().hex[:8]}"  # unique per run (PUR-029)
    body = _amend_body(posted, invoice_no=inv_ok, reason=sent)
    r = await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    amend_rows = [x for x in await _history(client, h, posted["id"]) if x["amendment_no"] >= 1]
    assert amend_rows and {x["reason"] for x in amend_rows} == {stored}
    audit = await _audit(posted["id"], "amend")
    assert len(audit) == 1 and audit[0].after["reason"] == stored
    pieces = (await _snapshot(posted["id"]))["products"]
    assert all(p["purchase_order_number"] == inv_ok for p in pieces)  # propagation unchanged
