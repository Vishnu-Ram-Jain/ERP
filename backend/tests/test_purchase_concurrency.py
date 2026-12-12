"""Simultaneous lifecycle operations on ONE purchase are serialised by its row lock.

Every lifecycle operation (draft edit, post, amend, cancel, delete, image) starts with
``lifecycle.load(..., for_update=True)``, which takes ``lock_row(Purchase, id)`` BEFORE
reading the status that ``ensure_can`` checks. These tests make the interleaving
deterministic instead of hoping ``asyncio.gather`` overlaps the two requests:

1. request A is paused *inside* its transaction, right after it has taken the lock and
   read the purchase (so it holds the lock and has made its status decision input);
2. request B is started and must stop at the lock: it is still unfinished while A is
   paused, and it asked for the lock before A was released but only got it afterwards;
3. A is released and commits; B then reads A's committed state.

Each B refusal message tells which state B saw ("cancelled" vs "posted and locked" /
"already posted"), so a stale read would fail the test even if the status code matched.
With ``lock_row`` disabled these tests fail (B finishes while A is paused, and acts on
stale state), so they genuinely exercise the lock and not just ``ensure_can``.
"""
import asyncio
import contextvars
import time
import uuid

import pytest

from app.modules.purchases import lifecycle
from tests.test_purchase_lifecycle import _amend_body, _h, _payload, _posted, _tag

pytestmark = pytest.mark.asyncio

# A per-run invoice: amendments to one fixed number would collide (PUR-029).
AMENDED = f"AMENDED-FIRST-{uuid.uuid4().hex[:8]}"

_role: contextvars.ContextVar[str | None] = contextvars.ContextVar("lock_role", default=None)
HOLD_SECONDS = 0.6  # well under SQLite's 5 s busy timeout


class LockGate:
    """During race(): pauses the FIRST locked purchase load and records the lock timing
    of later ones."""

    def __init__(self, monkeypatch):
        self.holding = asyncio.Event()
        self._release = asyncio.Event()
        self._armed = False  # armed by race(), so test setup (e.g. posting) runs normally
        self.released_at: float | None = None
        self.requested: list[float] = []  # later callers: asked for the purchase lock
        self.acquired: list[float] = []   # later callers: got it
        orig_load, orig_lock = lifecycle.load, lifecycle.lock_row

        async def lock_row(session, model, row_id, column="updated_by"):
            if _role.get() != "later":
                return await orig_lock(session, model, row_id, column)
            self.requested.append(time.perf_counter())
            await orig_lock(session, model, row_id, column)
            self.acquired.append(time.perf_counter())

        async def load(session, purchase_id, *, for_update=False):
            if not for_update:
                return await orig_load(session, purchase_id)
            first, self._armed = self._armed, False
            token = _role.set("first" if first else "later")
            try:
                purchase = await orig_load(session, purchase_id, for_update=True)
            finally:
                _role.reset(token)
            if first:  # lock held + purchase read: keep the transaction open
                self.holding.set()
                await self._release.wait()
            return purchase

        monkeypatch.setattr(lifecycle, "lock_row", lock_row)
        monkeypatch.setattr(lifecycle, "load", load)

    async def race(self, first, second):
        """Run ``first`` until it holds the lock, start ``second``, then release ``first``."""
        self.requested.clear()  # ignore locks taken by the test setup
        self.acquired.clear()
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

    def assert_serialised(self, b_finished_early: bool) -> None:
        assert not b_finished_early, "second request completed while the first held the purchase lock"
        assert len(self.requested) == 1, "second request never reached the purchase lock"
        assert self.requested[0] < self.released_at < self.acquired[0], (
            "second request must ask for the lock while it is held and get it only after release"
        )


@pytest.fixture
def gate(monkeypatch):
    return LockGate(monkeypatch)


# ------------------------------------------------------------------ helpers
async def _draft(client, h, invoice=None):
    payload = {**await _payload(client, h), "invoice_no": invoice or f"INV-RACE-{uuid.uuid4().hex[:8]}"}
    r = await client.post("/api/purchases", headers=h, json=payload)
    assert r.status_code == 201, r.text
    return (await client.get(f"/api/purchases/{r.json()['id']}", headers=h)).json()


async def _posted_with_tags(client, h, n=2):
    posted = await _posted(client, h)
    tags = [c["tag_number"] for c in (await _tag(client, h, posted, 0, n))["created"]]
    return posted, tags


def _edit(client, h, detail, invoice):
    body = _amend_body(detail, invoice_no=invoice)
    body.pop("reason")
    return client.put(f"/api/purchases/{detail['id']}", headers=h, json=body)


def _cancel(client, h, pid, reason="Goods returned to dealer"):
    return client.post(f"/api/purchases/{pid}/cancel", headers=h, json={"reason": reason})


def _post(client, h, pid):
    return client.post(f"/api/purchases/{pid}/post", headers=h)


async def _history(client, h, pid):
    return (await client.get(f"/api/purchases/{pid}/history", headers=h)).json()


async def _receipts(client, h):
    """Every issued Receipt No (all pages: the shared test database holds many purchases)."""
    rows, page = [], 1
    while True:
        data = (await client.get(f"/api/purchases?page_size=2000&page={page}", headers=h)).json()
        rows += data["items"]
        if page * 2000 >= data["total"]:
            break
        page += 1
    return sorted(r["receipt_no"] for r in rows if r.get("receipt_no"))


async def _asset(client, h, tag):
    return (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()


# ------------------------------------------------------------------ 1. edit vs cancel
async def test_cancel_in_flight_then_edit_waits_and_sees_cancelled(client, admin_token, gate):
    h = _h(admin_token)
    posted, tags = await _posted_with_tags(client, h)
    pid = posted["id"]

    ra, rb, early = await gate.race(_cancel(client, h, pid), _edit(client, h, posted, "EDITED-IN-RACE"))
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409, rb.text
    assert "cancelled" in rb.json()["message"].lower()  # fresh read (stale would say "posted")
    d = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    assert d["status"] == "cancelled" and d["invoice_no"] == posted["invoice_no"]
    assert [it["id"] for it in d["items"]] == [it["id"] for it in posted["items"]]
    for tag in tags:
        a = await _asset(client, h, tag)
        assert a["status"] == "reversed" and a["purchase_order_number"] == posted["invoice_no"]


async def test_edit_in_flight_then_cancel_waits_and_refuses_the_draft(client, admin_token, gate):
    h = _h(admin_token)
    draft = await _draft(client, h)

    ra, rb, early = await gate.race(_edit(client, h, draft, "EDITED-FIRST"), _cancel(client, h, draft["id"]))
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409 and "draft" in rb.json()["message"].lower(), rb.text
    d = (await client.get(f"/api/purchases/{draft['id']}", headers=h)).json()
    assert d["status"] == "draft" and d["invoice_no"] == "EDITED-FIRST" and d["receipt_no"] is None


async def test_post_in_flight_then_draft_edit_waits_and_finds_it_locked(client, admin_token, gate):
    """The race that would recreate R1 without the lock: an edit that read 'draft'
    before a concurrent post committed would rewrite a posted purchase."""
    h = _h(admin_token)
    draft = await _draft(client, h)

    ra, rb, early = await gate.race(_post(client, h, draft["id"]), _edit(client, h, draft, "EDIT-AFTER-POST"))
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409 and "posted and locked" in rb.json()["message"], rb.text
    d = (await client.get(f"/api/purchases/{draft['id']}", headers=h)).json()
    assert d["status"] == "posted" and d["invoice_no"] == draft["invoice_no"]
    assert [it["id"] for it in d["items"]] == [it["id"] for it in draft["items"]]


# ------------------------------------------------------------------ 2. post vs cancel
async def test_cancel_in_flight_then_post_waits_and_issues_no_receipt(client, admin_token, gate):
    h = _h(admin_token)
    posted, _ = await _posted_with_tags(client, h)
    pid, receipt = posted["id"], posted["receipt_no"]
    before = await _receipts(client, h)

    ra, rb, early = await gate.race(_cancel(client, h, pid), _post(client, h, pid))
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409 and "cancelled" in rb.json()["message"].lower(), rb.text
    d = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    assert d["status"] == "cancelled" and d["receipt_no"] == receipt
    assert await _receipts(client, h) == before  # no Receipt No issued or consumed


async def test_post_in_flight_then_cancel_runs_after_it(client, admin_token, gate):
    """Serial order post -> cancel is a legitimate history: one receipt, then reversal."""
    h = _h(admin_token)
    draft = await _draft(client, h)
    before = await _receipts(client, h)

    ra, rb, early = await gate.race(_post(client, h, draft["id"]), _cancel(client, h, draft["id"]))
    gate.assert_serialised(early)

    assert ra.status_code == 200 and rb.status_code == 200, (ra.text, rb.text)
    receipt = ra.json()["receipt_no"]
    assert rb.json()["status"] == "cancelled" and rb.json()["receipt_no"] == receipt
    assert await _receipts(client, h) == sorted(before + [receipt])  # exactly one new receipt
    assert [x["change_type"] for x in await _history(client, h, draft["id"])].count("cancel") == 1


# ------------------------------------------------------------------ 3. post vs post
async def test_two_simultaneous_posts_issue_exactly_one_receipt(client, admin_token, gate):
    h = _h(admin_token)
    draft = await _draft(client, h)
    before = await _receipts(client, h)

    ra, rb, early = await gate.race(_post(client, h, draft["id"]), _post(client, h, draft["id"]))
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    receipt = ra.json()["receipt_no"]
    assert rb.status_code == 409 and f"already posted as {receipt}" in rb.json()["message"], rb.text
    assert await _receipts(client, h) == sorted(before + [receipt])
    # nothing was consumed by the refused attempt: the next post continues the sequence
    nxt = await _posted(client, h)
    assert int(nxt["receipt_no"][-4:]) == int(receipt[-4:]) + 1
    assert nxt["receipt_no"][:-4] == receipt[:-4]


# ------------------------------------------------------------------ 4. amend vs cancel
async def test_cancel_in_flight_then_amend_waits_and_changes_nothing(client, admin_token, gate):
    h = _h(admin_token)
    posted, tags = await _posted_with_tags(client, h)
    pid = posted["id"]
    amend = client.put(f"/api/purchases/{pid}/amend", headers=h,
                       json=_amend_body(posted, invoice_no="AMENDED-IN-RACE"))

    ra, rb, early = await gate.race(_cancel(client, h, pid), amend)
    gate.assert_serialised(early)

    assert ra.status_code == 200, ra.text
    assert rb.status_code == 409 and "cancelled" in rb.json()["message"].lower(), rb.text
    d = (await client.get(f"/api/purchases/{pid}", headers=h)).json()
    assert d["status"] == "cancelled" and d["invoice_no"] == posted["invoice_no"]
    hist = await _history(client, h, pid)
    assert not any(x["field"] == "Invoice No" for x in hist)  # no amendment row
    assert hist and max(hist, key=lambda x: x["id"])["change_type"] in {"cancel", "reverse"}
    for tag in tags:  # reversed, never re-touched by the amendment
        a = await _asset(client, h, tag)
        assert a["status"] == "reversed" and a["purchase_order_number"] == posted["invoice_no"]


async def test_amend_in_flight_then_cancel_reverses_the_amended_purchase(client, admin_token, gate):
    h = _h(admin_token)
    posted, tags = await _posted_with_tags(client, h)
    pid = posted["id"]
    amend = client.put(f"/api/purchases/{pid}/amend", headers=h,
                       json=_amend_body(posted, invoice_no=AMENDED))

    ra, rb, early = await gate.race(amend, _cancel(client, h, pid))
    gate.assert_serialised(early)

    assert ra.status_code == 200 and rb.status_code == 200, (ra.text, rb.text)
    d = rb.json()
    assert d["status"] == "cancelled" and d["invoice_no"] == AMENDED
    hist = sorted(await _history(client, h, pid), key=lambda x: x["id"])
    amend_ids = [x["id"] for x in hist if x["field"] == "Invoice No"]
    cancel_ids = [x["id"] for x in hist if x["change_type"] == "cancel"]
    assert len(amend_ids) == 1 and len(cancel_ids) == 1 and amend_ids[0] < cancel_ids[0]
    for tag in tags:  # amendment reached the pieces, then cancel reversed them
        a = await _asset(client, h, tag)
        assert a["status"] == "reversed" and a["purchase_order_number"] == AMENDED
