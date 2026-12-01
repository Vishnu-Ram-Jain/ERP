"""Voiding a tagged piece vs cancelling / amending its purchase, run concurrently.

Root cause being guarded: voiding locked only the piece, while purchase operations lock
the purchase. SQLite hid it (its write lock covers the whole database), but on PostgreSQL
a cancellation could read a piece as in stock, the void could commit, and the
cancellation would then overwrite the voided piece as "reversed".

The fix has two layers:
* voiding a receipt-tagged piece takes the purchase lock first (order purchase -> piece,
  the same order every purchase operation uses), so the operations serialise;
* cancellation reverses pieces with a compare-and-set (status in_stock and live), and
  refuses — rolling everything back — if any piece changed, instead of overwriting it.

What these tests can and cannot prove
-------------------------------------
On SQLite (the default run) a waiting request waits for the database-wide lock, so
"the second request waited" holds even without the fix when the void goes first. The
tests therefore also record WHICH lock each request asked for and in what order: the
void must ask for the purchase lock while the purchase operation holds it. The
compare-and-set is exercised by making a piece change visible between cancellation's
read and its write (what READ COMMITTED does on PostgreSQL after a concurrent commit).

The real PostgreSQL interleaving (row locks, a lock-skipping writer committing mid-
cancellation) only runs when the suite is pointed at PostgreSQL via TEST_POSTGRES_URL
(see conftest.py); otherwise that test is reported as SKIPPED, not passed.
"""
import asyncio
import time

import pytest
from sqlalchemy import text

from app.core.database import AsyncSessionLocal, engine
from app.modules.inventory import service as inv
from app.modules.purchases import lifecycle
from app.modules.purchases import service as purchase_service
from app.modules.purchases.models import Purchase
from tests.test_purchase_lifecycle import _amend_body, _h, _posted, _tag
from tests._nontag import nontag_refs

pytestmark = pytest.mark.asyncio

HOLD_SECONDS = 0.6  # well under SQLite's 5 s busy timeout
IS_POSTGRES = engine.dialect.name == "postgresql"
VOID_REASON = "Wrong weight entered"


class Gate:
    """During race(): pauses the first request at a point where it holds its locks,
    and records every lock request (which path, which table, when asked, when got)."""

    def __init__(self, monkeypatch):
        self.holding = asyncio.Event()
        self._release = asyncio.Event()
        self._armed = False
        self.released_at: float | None = None
        self.locks: list[tuple[str, str, float, float]] = []  # (path, table, asked, got)
        orig_load, orig_get = lifecycle.load, inv.get_product

        async def load(session, purchase_id, *, for_update=False):
            p = await orig_load(session, purchase_id, for_update=for_update)
            if for_update:  # purchase op: purchase lock held, purchase read
                await self._pause_if_armed()
            return p

        async def get_product(session, product_id, *, include_voided=False):
            p = await orig_get(session, product_id, include_voided=include_voided)
            if include_voided:  # void: purchase + piece locks held, piece read
                await self._pause_if_armed()
            return p

        def recorder(orig, path):
            async def lock_row(session, model, row_id, column="updated_by"):
                asked = time.perf_counter()
                await orig(session, model, row_id, column)
                self.locks.append((path, model.__name__, asked, time.perf_counter()))
            return lock_row

        monkeypatch.setattr(lifecycle, "lock_row", recorder(lifecycle.lock_row, "purchase-op"))
        monkeypatch.setattr(inv, "lock_row", recorder(inv.lock_row, "void"))
        monkeypatch.setattr(lifecycle, "load", load)
        monkeypatch.setattr(inv, "get_product", get_product)

    async def _pause_if_armed(self):
        if self._armed:
            self._armed = False
            self.holding.set()
            await self._release.wait()

    async def race(self, first, second):
        self.locks.clear()  # ignore locks taken by the test setup
        self._armed = True
        a = asyncio.create_task(first)
        await asyncio.wait_for(self.holding.wait(), 10)
        b = asyncio.create_task(second)
        await asyncio.sleep(HOLD_SECONDS)
        b_finished_early = b.done()
        self.released_at = time.perf_counter()
        self._release.set()
        ra, rb = await asyncio.wait_for(asyncio.gather(a, b), 20)
        return ra, rb, b_finished_early

    def assert_waited_for_purchase_lock(self, path: str, b_finished_early: bool) -> None:
        assert not b_finished_early, "second request completed while the first held the purchase lock"
        mine = [lk for lk in self.locks if lk[0] == path and lk[1] == "Purchase"]
        assert len(mine) == 1, f"{path} must take the purchase lock exactly once: {self.locks}"
        _, _, asked, got = mine[0]
        assert asked < self.released_at < got, (
            f"{path} must ask for the purchase lock while it is held and get it only after release"
        )


@pytest.fixture
def gate(monkeypatch):
    return Gate(monkeypatch)


# ------------------------------------------------------------------ helpers
async def _posted_with_pieces(client, h, n=3):
    posted = await _posted(client, h)
    created = (await _tag(client, h, posted, 0, n))["created"]
    return posted, [c["id"] for c in created], [c["tag_number"] for c in created]


def _void(client, h, product_id):
    return client.delete(f"/api/inventory/{product_id}?reason={VOID_REASON}", headers=h)


def _cancel(client, h, pid):
    return client.post(f"/api/purchases/{pid}/cancel", headers=h, json={"reason": "Goods returned to dealer"})


def _amend_invoice(client, h, posted, invoice):
    return client.put(f"/api/purchases/{posted['id']}/amend", headers=h,
                      json=_amend_body(posted, invoice_no=invoice))


async def _pieces(ids) -> dict[int, dict]:
    async with AsyncSessionLocal() as s:
        rows = (await s.execute(text(
            "SELECT id, status, is_deleted, void_reason, voided_by, purchase_order_number, "
            f"purchase_item_id FROM products WHERE id IN ({','.join(str(i) for i in ids)})"
        ))).mappings()
        return {r["id"]: dict(r) for r in rows}


async def _purchase_row(pid) -> dict:
    async with AsyncSessionLocal() as s:
        return dict((await s.execute(text("SELECT * FROM purchases WHERE id = :i"), {"i": pid})).mappings().one())


async def _audit_actions(entity_type, entity_id) -> list[str]:
    async with AsyncSessionLocal() as s:
        return list((await s.execute(text(
            "SELECT action FROM audit_logs WHERE entity_type = :t AND entity_id = :i ORDER BY id"),
            {"t": entity_type, "i": entity_id})).scalars())


def _assert_voided(row):
    assert row["status"] == "voided" and bool(row["is_deleted"]) and row["void_reason"] == VOID_REASON, row


async def _history(client, h, pid):
    return (await client.get(f"/api/purchases/{pid}/history", headers=h)).json()


# ------------------------------------------------------------------ lock order
async def test_void_locks_the_purchase_before_the_piece(client, admin_token, gate):
    h = _h(admin_token)
    _, ids, _ = await _posted_with_pieces(client, h, n=1)
    gate.locks.clear()
    assert (await _void(client, h, ids[0])).status_code == 204
    assert [(p, t) for p, t, _, _ in gate.locks] == [("void", "Purchase"), ("void", "Product")]


async def test_direct_entry_void_takes_only_the_piece_lock(client, admin_token, gate):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Direct piece", "gross_wt": "2"})
    assert r.status_code == 201, r.text
    gate.locks.clear()
    assert (await _void(client, h, r.json()["id"])).status_code == 204
    assert [(p, t) for p, t, _, _ in gate.locks] == [("void", "Product")]


# ------------------------------------------------------------------ void vs cancel
async def test_cancel_in_flight_then_void_waits_and_is_refused(client, admin_token, gate):
    h = _h(admin_token)
    posted, ids, tags = await _posted_with_pieces(client, h)

    ra, rb, early = await gate.race(_cancel(client, h, posted["id"]), _void(client, h, ids[0]))
    gate.assert_waited_for_purchase_lock("void", early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409 and "reversed" in rb.json()["message"], rb.text
    rows = await _pieces(ids)
    assert all(r["status"] == "reversed" and not r["is_deleted"] and r["void_reason"] in ("", None)
               for r in rows.values()), rows
    assert "void" not in await _audit_actions("product", ids[0])
    reversed_ = {x["field"] for x in await _history(client, h, posted["id"]) if x["change_type"] == "reverse"}
    assert reversed_ == {f"Tag {t}" for t in tags}


async def test_void_in_flight_then_cancel_waits_and_keeps_the_void(client, admin_token, gate):
    h = _h(admin_token)
    posted, ids, tags = await _posted_with_pieces(client, h)

    ra, rb, early = await gate.race(_void(client, h, ids[0]), _cancel(client, h, posted["id"]))
    gate.assert_waited_for_purchase_lock("purchase-op", early)

    assert ra.status_code == 204, ra.text
    assert rb.status_code == 200 and rb.json()["status"] == "cancelled", rb.text
    rows = await _pieces(ids)
    _assert_voided(rows[ids[0]])  # NOT overwritten as reversed
    assert all(rows[i]["status"] == "reversed" and not rows[i]["is_deleted"] for i in ids[1:]), rows
    assert all(r["purchase_item_id"] == posted["items"][0]["id"] for r in rows.values())
    reversed_ = {x["field"] for x in await _history(client, h, posted["id"]) if x["change_type"] == "reverse"}
    assert reversed_ == {f"Tag {t}" for t in tags[1:]}  # the voided tag is not reported as reversed


# ------------------------------------------------------------------ void vs amend
async def test_amend_in_flight_then_void_waits_and_voids_the_amended_piece(client, admin_token, gate):
    h = _h(admin_token)
    posted, ids, _ = await _posted_with_pieces(client, h, n=2)

    ra, rb, early = await gate.race(_amend_invoice(client, h, posted, "AMENDED-FIRST"), _void(client, h, ids[0]))
    gate.assert_waited_for_purchase_lock("void", early)

    assert ra.status_code == 200 and rb.status_code == 204, (ra.text, rb.text)
    rows = await _pieces(ids)
    _assert_voided(rows[ids[0]])
    assert rows[ids[0]]["purchase_order_number"] == "AMENDED-FIRST"  # amended, then voided
    assert rows[ids[1]]["status"] == "in_stock" and rows[ids[1]]["purchase_order_number"] == "AMENDED-FIRST"


async def test_void_in_flight_then_amend_waits_and_leaves_the_voided_piece_alone(client, admin_token, gate):
    h = _h(admin_token)
    posted, ids, _ = await _posted_with_pieces(client, h, n=2)

    ra, rb, early = await gate.race(_void(client, h, ids[0]), _amend_invoice(client, h, posted, "AMENDED-AFTER"))
    gate.assert_waited_for_purchase_lock("purchase-op", early)

    assert ra.status_code == 204 and rb.status_code == 200, (ra.text, rb.text)
    rows = await _pieces(ids)
    _assert_voided(rows[ids[0]])
    assert rows[ids[0]]["purchase_order_number"] == posted["invoice_no"]  # frozen as voided
    assert rows[ids[1]]["status"] == "in_stock" and rows[ids[1]]["purchase_order_number"] == "AMENDED-AFTER"
    d = (await client.get(f"/api/purchases/{posted['id']}", headers=h)).json()
    assert d["tagged_qty"] == 1 and d["items"][0]["pending_qty"] == posted["items"][0]["pcs"] - 1


# ------------------------------------------------------------------ compare-and-set
async def test_cancel_never_overwrites_a_piece_that_changed_under_it(client, admin_token, monkeypatch):
    """Simulates what PostgreSQL READ COMMITTED would show a cancellation if a writer
    skipped the purchase lock: a piece is voided between the cancellation's read of the
    pieces and its reversal. The cancellation must refuse and change nothing."""
    h = _h(admin_token)
    posted, ids, _ = await _posted_with_pieces(client, h, n=2)
    before_purchase = await _purchase_row(posted["id"])
    before_history = await _history(client, h, posted["id"])
    orig = purchase_service._reverse_pieces

    async def changed_underneath(session, purchase, pieces, actor_user_id):
        await session.execute(text(
            "UPDATE products SET status = 'voided', is_deleted = :t WHERE id = :i"), {"t": True, "i": ids[0]})
        return await orig(session, purchase, pieces, actor_user_id)

    monkeypatch.setattr(purchase_service, "_reverse_pieces", changed_underneath)
    r = await _cancel(client, h, posted["id"])
    assert r.status_code == 409 and "changed while it was being cancelled" in r.json()["message"], r.text

    rows = await _pieces(ids)  # rolled back: nothing reversed, nothing half-applied
    assert all(r["status"] == "in_stock" and not r["is_deleted"] for r in rows.values()), rows
    assert await _purchase_row(posted["id"]) == before_purchase
    assert await _history(client, h, posted["id"]) == before_history
    assert "cancel" not in await _audit_actions("purchase", posted["id"])


# ------------------------------------------------------------------ PostgreSQL only
@pytest.mark.skipif(not IS_POSTGRES, reason="needs PostgreSQL row locks: set TEST_POSTGRES_URL")
async def test_postgres_cancel_refuses_when_a_lock_skipping_void_commits_mid_cancel(
    client, admin_token, monkeypatch,
):
    """The original race, reproduced for real on PostgreSQL: the cancellation has read
    the pieces; a void that does NOT take the purchase lock commits; the cancellation
    must not overwrite the voided piece. (Impossible to interleave on SQLite: the void
    would wait for the database lock.)"""
    h = _h(admin_token)
    posted, ids, _ = await _posted_with_pieces(client, h, n=2)
    paused, release = asyncio.Event(), asyncio.Event()
    orig_reverse, orig_inv_lock = purchase_service._reverse_pieces, inv.lock_row

    async def pause_then_reverse(session, purchase, pieces, actor_user_id):
        paused.set()
        await release.wait()
        return await orig_reverse(session, purchase, pieces, actor_user_id)

    async def lock_skipping(session, model, row_id, column="updated_by"):
        if model is not Purchase:  # simulate a writer that forgot the purchase lock
            await orig_inv_lock(session, model, row_id, column)

    monkeypatch.setattr(purchase_service, "_reverse_pieces", pause_then_reverse)
    monkeypatch.setattr(inv, "lock_row", lock_skipping)
    cancel = asyncio.create_task(_cancel(client, h, posted["id"]))
    await asyncio.wait_for(paused.wait(), 10)
    void = await asyncio.wait_for(_void(client, h, ids[0]), 10)  # commits while cancel is open
    assert void.status_code == 204, void.text
    release.set()
    r = await asyncio.wait_for(cancel, 20)

    assert r.status_code == 409, r.text
    rows = await _pieces(ids)
    _assert_voided(rows[ids[0]])
    assert rows[ids[1]]["status"] == "in_stock"
    assert (await _purchase_row(posted["id"]))["status"] == "posted"
