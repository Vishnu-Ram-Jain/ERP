"""GM-012 — overweight tagging is blocked (owner-confirmed 2026-12-01).

* The cumulative tagged gross weight of a weight-based line (gm and legacy) may equal
  but never exceed its purchased Gross Wt: zero tolerance, compared on the 3-decimal
  values as stored.
* Quantity is checked first, then weight; both under the purchase lock and before
  anything is written, so a refusal creates no asset and no idempotency record and
  carries ``idempotency_checked = true``.
* Voided assets release their weight (as they release their quantity).
* Concurrent requests cannot together exceed the line: the concurrency tests force the
  overlap, and a control run without the purchase lock shows the over-tagging the lock
  prevents.
"""
import asyncio
import contextvars
import time

import pytest
from sqlalchemy import text

from app.core.database import engine
from app.modules.inventory import tagging
from app.modules.transfers import balances
from tests._idem import new_key, tag_headers
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, gm_line, payload

pytestmark = pytest.mark.asyncio

MSG = "Cannot tag {} g. Only {} g is available for tagging against this purchase."


async def _line(client, h, pcs=6, gross="12.000", legacy=False):
    """A posted purchase with one weight-based line; ``legacy`` clears its Transaction
    Type afterwards (legacy lines can no longer be created through the API)."""
    c = await _ctx(client, h)
    p = await _post(client, h, (await _create(client, h, payload(
        c, [gm_line(c, pcs=pcs, gross=gross)], invoice_no=f"GM012-{new_key()[-8:]}")))["id"])
    if legacy:
        async with engine.begin() as conn:
            await conn.execute(text("UPDATE purchase_items SET transaction_type = NULL WHERE id = :i"),
                               {"i": p["items"][0]["id"]})
    return p


def _tag(client, h, p, grams, key=None):
    return client.post("/api/inventory/tag", headers=tag_headers(h, key), json={
        "receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"],
        "items": [{"gross_wt": g, "sale_mc": "10"} for g in grams]})


async def _status(client, h, p):
    r = await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)
    return r.json()["lines"][0]


async def _assets(p):
    """(live asset count, tagged gross weight rounded to the stored 3 decimals)."""
    async with engine.connect() as conn:
        n, total = (await conn.execute(text(
            "SELECT COUNT(*), COALESCE(SUM(gross_wt), 0) FROM products "
            "WHERE purchase_item_id = :i AND NOT is_deleted"), {"i": p["items"][0]["id"]})).one()
    return n, round(float(total), 3)


async def _records(p):
    async with engine.connect() as conn:
        return (await conn.execute(text(
            "SELECT COUNT(*) FROM inventory_tag_requests WHERE purchase_item_id = :i"),
            {"i": p["items"][0]["id"]})).scalar()


def _assert_weight_refusal(r, attempted, available):
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "tag_weight_exceeded"
    assert body["message"] == MSG.format(attempted, available)
    assert (body["details"]["attempted_g"], body["details"]["available_g"]) == (attempted, available)
    assert body["details"]["idempotency_checked"] is True


async def _with_7_5_tagged(client, h, **kw):
    p = await _line(client, h, **kw)
    assert (await _tag(client, h, p, ["7.500"])).status_code == 201
    return p


# ------------------------------------------------------------------ acceptance rows 1-5, 9
async def test_over_the_available_weight_is_rejected_and_writes_nothing(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    before_assets, before_records = await _assets(p), await _records(p)
    key = new_key()
    _assert_weight_refusal(await _tag(client, h, p, ["5.000"], key), "5.000", "4.500")   # row 1
    assert await _assets(p) == before_assets and await _records(p) == before_records       # row 9
    line = await _status(client, h, p)
    assert (line["tagged_g_wt"], line["pending_g_wt"], line["tagged_qty"]) == ("7.500", "4.500", 1)
    assert (await client.get(f"/api/inventory/tag-requests/{key}", headers=h)).status_code == 404


async def test_exactly_the_available_weight_is_accepted(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    r = await _tag(client, h, p, ["4.500"])                                                 # row 2
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    assert (r.json()["line"]["tagged_g_wt"], r.json()["line"]["pending_g_wt"]) == ("12.000", "0.000")


async def test_no_tolerance_one_milligram_over_is_rejected(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    _assert_weight_refusal(await _tag(client, h, p, ["4.501"]), "4.501", "4.500")           # row 3


async def test_several_pieces_in_one_request_are_summed(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    _assert_weight_refusal(await _tag(client, h, p, ["2.500", "2.500"]), "5.000", "4.500")  # row 5
    assert (await _assets(p))[0] == 1
    r = await _tag(client, h, p, ["2.000", "2.000"])                                        # row 4
    assert r.status_code == 201, r.text
    assert r.json()["line"]["pending_g_wt"] == "0.500"


async def test_weights_compare_as_stored_three_decimals(client, admin_token):
    """Each piece counts with the 3-decimal weight it is stored with."""
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    _assert_weight_refusal(await _tag(client, h, p, ["4.5006"]), "4.501", "4.500")
    r = await _tag(client, h, p, ["4.5004"])
    assert r.status_code == 201, r.text
    assert r.json()["created"][0]["gross_wt"] == "4.500"
    assert r.json()["line"]["pending_g_wt"] == "0.000"


# ------------------------------------------------------------------ void, quantity first
async def test_voided_asset_releases_its_weight(client, admin_token):                       # row 7
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    r = await _tag(client, h, p, ["2.500", "2.000"])
    assert r.status_code == 201 and r.json()["line"]["pending_g_wt"] == "0.000"
    _assert_weight_refusal(await _tag(client, h, p, ["2.000"]), "2.000", "0.000")
    two_gram = next(a for a in r.json()["created"] if a["gross_wt"] == "2.000")
    assert (await client.delete(f"/api/inventory/{two_gram['id']}?reason=Weighed wrongly", headers=h)).status_code == 204
    assert (await _status(client, h, p))["pending_g_wt"] == "2.000"
    r = await _tag(client, h, p, ["2.000"])
    assert r.status_code == 201, r.text
    assert r.json()["line"]["pending_g_wt"] == "0.000"


async def test_quantity_is_checked_before_weight(client, admin_token):                      # row 8
    h = _h(admin_token)
    p = await _line(client, h, pcs=2, gross="12.000")
    r = await _tag(client, h, p, ["5.000", "5.000", "3.000"])
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "conflict" and "piece(s) pending" in r.json()["message"]
    assert r.json()["details"]["idempotency_checked"] is True
    assert (await _assets(p))[0] == 0


async def test_legacy_line_follows_the_same_rule(client, admin_token):
    h = _h(admin_token)
    p = await _line(client, h, legacy=True)
    assert (await _tag(client, h, p, ["7.500"])).status_code == 201
    _assert_weight_refusal(await _tag(client, h, p, ["5.000"]), "5.000", "4.500")


# ------------------------------------------------------------------ idempotency (row 10)
async def test_replay_of_an_accepted_request_returns_its_result_without_rechecking(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    key = new_key()
    first = await _tag(client, h, p, ["4.500"], key)          # fills the line exactly
    assert first.status_code == 201, first.text
    again = await _tag(client, h, p, ["4.500"], key)          # would be over if re-checked
    assert again.status_code == 201, again.text
    assert again.headers.get("idempotent-replayed") == "true"
    assert again.json()["created"] == first.json()["created"]
    assert await _assets(p) == (2, 12.0)


async def test_a_refused_key_records_nothing_so_a_corrected_request_may_use_it(client, admin_token):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    key = new_key()
    _assert_weight_refusal(await _tag(client, h, p, ["5.000"], key), "5.000", "4.500")
    r = await _tag(client, h, p, ["4.000"], key)
    assert r.status_code == 201, r.text
    assert r.headers.get("idempotent-replayed") is None


# ------------------------------------------------------------------ concurrency (row 6)
_role: contextvars.ContextVar[str | None] = contextvars.ContextVar("gm012_role", default=None)
HOLD = 0.6  # well under SQLite's 5 s busy timeout


class WeightGate:
    """Holds the FIRST tagging request inside its transaction right after it recounted
    the line under the purchase lock (the figures the quantity and weight checks use;
    nothing written yet), and records when the later request asks for and obtains the
    purchase lock. ``lock=False`` disables the purchase lock (control run)."""

    def __init__(self, monkeypatch, *, lock: bool):
        self.holding, self.release = asyncio.Event(), asyncio.Event()
        self.armed = False
        self.first_held = False
        self.requested: list[float] = []
        self.acquired: list[float] = []
        self.released_at: float | None = None
        orig_totals, orig_lock = balances.tagged_totals, tagging.lock_row

        async def lock_row(session, model, row_id, column="updated_by"):
            later = self.first_held
            if later:
                self.requested.append(time.perf_counter())
            if lock:
                await orig_lock(session, model, row_id, column)
            if later:
                self.acquired.append(time.perf_counter())

        async def tagged_totals(session, item_ids, **kw):
            totals = await orig_totals(session, item_ids, **kw)
            # The line is counted twice: this branch, then all branches. The first request waits after its last count.
            if self.armed and not self.first_held and kw.get("branch_id") is None:
                self.first_held = True
                self.holding.set()
                await self.release.wait()
            return totals

        monkeypatch.setattr(tagging, "lock_row", lock_row)
        monkeypatch.setattr(balances, "tagged_totals", tagged_totals)

    async def race(self, first, second):
        self.armed = True
        a = asyncio.create_task(first)
        await asyncio.wait_for(self.holding.wait(), 10)
        b = asyncio.create_task(second)
        await asyncio.sleep(HOLD)
        finished_early = b.done()
        self.released_at = time.perf_counter()
        self.release.set()
        return await asyncio.wait_for(asyncio.gather(a, b), 30), finished_early


async def test_simultaneous_requests_cannot_together_exceed_the_line(client, admin_token, monkeypatch):
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    gate = WeightGate(monkeypatch, lock=True)
    (ra, rb), finished_early = await gate.race(_tag(client, h, p, ["3.000"]), _tag(client, h, p, ["3.000"]))
    assert not finished_early, "the second request finished while the first held the purchase lock"
    assert ra.status_code == 201, ra.text
    _assert_weight_refusal(rb, "3.000", "1.500")
    assert gate.requested and gate.requested[0] < gate.released_at < gate.acquired[0]
    assert await _assets(p) == (2, 10.5)
    assert (await _status(client, h, p))["pending_g_wt"] == "1.500"


async def test_control_without_the_purchase_lock_the_line_is_over_tagged(client, admin_token, monkeypatch):
    """Same forced overlap with the purchase lock disabled: both requests pass on a stale
    recount and the line ends over its purchased weight — what the lock prevents."""
    h = _h(admin_token)
    p = await _with_7_5_tagged(client, h)
    gate = WeightGate(monkeypatch, lock=False)
    (ra, rb), finished_early = await gate.race(_tag(client, h, p, ["3.000"]), _tag(client, h, p, ["3.000"]))
    assert finished_early is True
    assert (ra.status_code, rb.status_code) == (201, 201)
    assert await _assets(p) == (3, 13.5)
