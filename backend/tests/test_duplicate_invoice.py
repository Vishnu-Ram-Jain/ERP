"""PUR-029 — a dealer's invoice number is accepted only once for that dealer.

Owner-confirmed rules (docs/ARCHITECTURE.md §12.1):
* drafts and posted purchases hold their Dealer + Invoice No; cancelled purchases and
  deleted drafts release it;
* checked on every save that creates or changes the pair (draft create, draft edit,
  amendment) and again at posting; a purchase never conflicts with itself;
* leading/trailing spaces removed, letter case ignored, inner spaces/punctuation kept;
* a blank invoice (drafts only) never conflicts;
* enforced on the server under the dealer-row lock, so simultaneous saves of the same
  pair cannot both succeed; the answer is 409 ``duplicate_invoice`` with
  "<invoice> - Invoice Already Generated. Try Another".

The concurrency tests force the overlap (the first request is held inside its
transaction right after its check) instead of hoping ``asyncio.gather`` overlaps, and a
control run without the dealer lock proves the race they guard against is real.
"""
import asyncio
import contextvars
import sqlite3
import time
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.database import engine
from app.modules.purchases import lifecycle
from tests._required import dealer_required
from tests._unique import uniq
from tests.test_purchase_transaction_type import _ctx, _h, _post, _resubmit, payload, piece_line

pytestmark = pytest.mark.asyncio

MSG = "{} - Invoice Already Generated. Try Another"


def _inv(prefix="INV") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8].upper()}"


async def _dealer(client, h) -> int:
    run = uniq(6).upper()
    r = await client.post("/api/dealers", headers=h, json={
        "name": f"PUR029 Dealer {run}", "short_code": f"P29{run}", "contact_number": "9000000029",
        **await dealer_required(client, h)})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def _save(client, h, c, invoice, dealer=None, **hdr):
    body = payload(c, [piece_line(c, pcs=1, rate="100")], invoice_no=invoice,
                   dealer_id=dealer or c["dealer"], **hdr)
    return await client.post("/api/purchases", headers=h, json=body)


async def _draft(client, h, c, invoice, dealer=None):
    r = await _save(client, h, c, invoice, dealer)
    assert r.status_code == 201, r.text
    return r.json()


def _assert_duplicate(r, shown):
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["code"] == "duplicate_invoice"
    assert body["message"] == MSG.format(shown)
    assert body["details"]["invoice_no"] == shown


async def _counts():
    out = []
    async with engine.connect() as conn:
        for q in ("SELECT COUNT(*) FROM purchases", "SELECT COUNT(*) FROM purchase_items",
                  "SELECT COUNT(*) FROM audit_logs", "SELECT COUNT(*) FROM purchase_change_logs"):
            out.append((await conn.execute(text(q))).scalar())
    return tuple(out)


# ------------------------------------------------------------------ acceptance rows 1-4
async def test_same_dealer_rejected_other_invoice_and_other_dealer_accepted(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer_b = await _dealer(client, h)
    inv, inv2 = _inv(), _inv()
    await _draft(client, h, c, inv)                               # 1 Dealer A / INV accepted
    _assert_duplicate(await _save(client, h, c, inv), inv)        # 2 same pair rejected
    await _draft(client, h, c, inv2)                              # 3 other invoice accepted
    await _draft(client, h, c, inv, dealer=dealer_b)              # 4 same invoice, other dealer


async def test_rejected_save_writes_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv = _inv()
    await _draft(client, h, c, inv)
    before = await _counts()
    _assert_duplicate(await _save(client, h, c, inv), inv)
    assert await _counts() == before


# ------------------------------------------------------------------ normalisation (rows 5, 6)
async def test_case_and_outer_spaces_are_ignored_inner_spaces_are_not(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    base = _inv()
    stored = await _draft(client, h, c, f"   {base}   ")
    assert stored["invoice_no"] == base                           # stored trimmed
    shown = f"{base.lower()}"
    _assert_duplicate(await _save(client, h, c, f"  {shown} "), shown)   # row 5
    spaced = base.replace("-", " ", 1)                             # "INV 1A2B..." vs "INV-1A2B..."
    await _draft(client, h, c, spaced)                             # row 6: accepted
    _assert_duplicate(await _save(client, h, c, spaced.lower()), spaced.lower())


# ------------------------------------------------------------------ releases (rows 7, 8, 9)
async def test_cancelled_purchase_releases_its_invoice(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv = _inv()
    p = await _draft(client, h, c, inv)
    await _post(client, h, p["id"])
    _assert_duplicate(await _save(client, h, c, inv), inv)       # posted holds it
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Entered twice"})
    assert r.status_code == 200, r.text
    await _draft(client, h, c, inv)                               # row 7


async def test_deleted_draft_releases_its_invoice(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv = _inv()
    d = await _draft(client, h, c, inv)
    assert (await client.delete(f"/api/purchases/{d['id']}", headers=h)).status_code == 204
    await _draft(client, h, c, inv)                               # row 8


async def test_blank_invoice_drafts_never_conflict_and_cannot_post(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    a = await _draft(client, h, c, "   ")
    b = await _draft(client, h, c, "")                            # row 9
    assert a["invoice_no"] == b["invoice_no"] == ""
    r = await client.post(f"/api/purchases/{a['id']}/post", headers=h)
    assert r.status_code == 422 and "Invoice No is required" in r.text


# ------------------------------------------------------------------ draft edit and posting
async def test_draft_edit_into_a_taken_pair_is_rejected_other_edits_are_not(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv_a, inv_b = _inv(), _inv()
    await _draft(client, h, c, inv_a)
    d = await _draft(client, h, c, inv_b)
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, invoice_no=inv_a.lower()))
    _assert_duplicate(r, inv_a.lower())
    r = await client.put(f"/api/purchases/{d['id']}", headers=h, json=_resubmit(d, remark="edited"))
    assert r.status_code == 200, r.text                          # own pair, never a duplicate


async def test_posting_rechecks_the_invoice(client, admin_token):
    """A pair that is already taken when the draft is posted (only possible for data
    saved before the rule existed) is refused at posting, and nothing is posted."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    inv = _inv()
    first = await _draft(client, h, c, inv)
    second = await _draft(client, h, c, _inv())
    async with engine.begin() as conn:  # simulate pre-rule data: two drafts, one pair
        await conn.execute(text("UPDATE purchases SET invoice_no = :v WHERE id = :i"),
                           {"v": inv.lower(), "i": second["id"]})
    _assert_duplicate(await client.post(f"/api/purchases/{second['id']}/post", headers=h), inv.lower())
    detail = (await client.get(f"/api/purchases/{second['id']}", headers=h)).json()
    assert detail["status"] == "draft" and detail["receipt_no"] is None
    assert (await client.post(f"/api/purchases/{first['id']}/post", headers=h)).status_code == 409


# ------------------------------------------------------------------ amendment (rows 10, 11)
async def test_amendment_into_a_taken_pair_is_rejected(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer_b = await _dealer(client, h)
    inv = _inv()
    await _post(client, h, (await _draft(client, h, c, inv))["id"])                    # A / INV
    p = await _post(client, h, (await _draft(client, h, c, inv, dealer=dealer_b))["id"])  # B / INV
    body = _resubmit(p, dealer_id=c["dealer"], reason="Dealer corrected on the bill")
    _assert_duplicate(await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body), inv)  # row 10
    body = _resubmit(p, remark="Amended remark", reason="Remark corrected on the bill")
    assert (await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)).status_code == 200  # row 11
    body = _resubmit(p, invoice_no=inv.lower(), reason="Invoice case corrected")
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text                          # same pair (case only): itself
    other = _inv()
    await _draft(client, h, c, other, dealer=dealer_b)
    body = _resubmit(p, invoice_no=other, reason="Invoice number corrected")
    _assert_duplicate(await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body), other)


async def test_dealer_row_is_not_modified_by_its_lock(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    q = text("SELECT updated_at, updated_by FROM dealers WHERE id = :i")
    async with engine.connect() as conn:
        before = (await conn.execute(q, {"i": dealer})).one()
    await asyncio.sleep(1.1)  # CURRENT_TIMESTAMP has 1 s resolution on SQLite
    await _draft(client, h, c, _inv(), dealer=dealer)
    async with engine.connect() as conn:
        assert (await conn.execute(q, {"i": dealer})).one() == before


# ------------------------------------------------------------------ lock timeout
async def test_lock_timeout_is_a_clear_503_and_saves_nothing(client, admin_token, monkeypatch):
    h = _h(admin_token)
    c = await _ctx(client, h)

    async def busy(*_a, **_k):
        raise OperationalError("UPDATE dealers ...", {}, sqlite3.OperationalError("database is locked"))

    monkeypatch.setattr(lifecycle, "lock_row", busy)
    before = await _counts()
    r = await _save(client, h, c, _inv())
    assert r.status_code == 503, r.text
    assert r.json()["code"] == "database_busy" and "Nothing was saved" in r.json()["message"]
    assert r.headers.get("retry-after") == "2"
    assert await _counts() == before


# ------------------------------------------------------------------ concurrency (row 12)
_role: contextvars.ContextVar[str | None] = contextvars.ContextVar("p29_role", default=None)
HOLD = 0.6  # well under SQLite's 5 s busy timeout


class CheckGate:
    """Holds the FIRST request inside its transaction right after its duplicate check
    (dealer lock taken, purchase not yet written) and records when later requests ask
    for and obtain the dealer lock."""

    def __init__(self, monkeypatch, *, lock: bool):
        self.holding, self.release = asyncio.Event(), asyncio.Event()
        self.first_taken = False
        self.requested: list[float] = []
        self.acquired: list[float] = []
        self.released_at: float | None = None
        orig_check, orig_lock = lifecycle.ensure_invoice_unique, lifecycle.lock_row

        async def lock_row(session, model, row_id, column="updated_by"):
            if model.__name__ != "Dealer":
                return await orig_lock(session, model, row_id, column)
            if _role.get() == "later":
                self.requested.append(time.perf_counter())
            if lock:
                await orig_lock(session, model, row_id, column)
            if _role.get() == "later":
                self.acquired.append(time.perf_counter())

        async def check(session, purchase):
            first = not self.first_taken
            self.first_taken = True
            token = _role.set("first" if first else "later")
            try:
                await orig_check(session, purchase)
            finally:
                _role.reset(token)
            if first:  # checked, lock held, nothing written yet: keep the transaction open
                self.holding.set()
                await self.release.wait()

        monkeypatch.setattr(lifecycle, "lock_row", lock_row)
        monkeypatch.setattr(lifecycle, "ensure_invoice_unique", check)

    async def race(self, first, *later):
        a = asyncio.create_task(first)
        await asyncio.wait_for(self.holding.wait(), 10)
        others = [asyncio.create_task(x) for x in later]
        await asyncio.sleep(HOLD)
        finished_early = [t.done() for t in others]
        self.released_at = time.perf_counter()
        self.release.set()
        return await asyncio.wait_for(asyncio.gather(a, *others), 30), finished_early


async def _rows_for(dealer, inv):
    async with engine.connect() as conn:
        vals = (await conn.execute(text(
            "SELECT invoice_no FROM purchases WHERE dealer_id = :d AND NOT is_deleted "
            "AND status IN ('draft', 'posted')"), {"d": dealer})).scalars().all()
    return sum(1 for v in vals if lifecycle.invoice_key(v) == lifecycle.invoice_key(inv))


async def test_simultaneous_creates_of_one_pair_exactly_one_succeeds(client, admin_token, monkeypatch):
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    inv = _inv("RACE")
    gate = CheckGate(monkeypatch, lock=True)
    variants = [inv, f" {inv.lower()} ", inv.upper(), f"{inv}  "]
    results, finished_early = await gate.race(*[_save(client, h, c, v, dealer=dealer) for v in variants])
    codes = [r.status_code for r in results]
    assert codes.count(201) == 1 and codes.count(409) == 3, codes
    assert all(r.json()["code"] == "duplicate_invoice" for r in results if r.status_code == 409)
    assert not any(finished_early), "a later request finished while the first held the dealer lock"
    assert len(gate.requested) == 3 and all(t < gate.released_at for t in gate.requested)
    assert all(t > gate.released_at for t in gate.acquired), "a later request got the lock while it was held"
    assert await _rows_for(dealer, inv) == 1


async def test_control_without_the_dealer_lock_the_race_is_real(client, admin_token, monkeypatch):
    """Same forced overlap with the dealer lock disabled: both requests pass the check
    and both purchases are written. This proves the test above detects a real race
    and that it is the dealer lock that prevents it."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    inv = _inv("CTRL")
    gate = CheckGate(monkeypatch, lock=False)
    results, finished_early = await gate.race(_save(client, h, c, inv, dealer=dealer),
                                              _save(client, h, c, inv.lower(), dealer=dealer))
    assert [r.status_code for r in results] == [201, 201]
    assert finished_early == [True]  # nothing made the second request wait
    assert await _rows_for(dealer, inv) == 2


async def test_simultaneous_amendments_into_one_pair_exactly_one_succeeds(client, admin_token, monkeypatch):
    """Amendments take the purchase lock first and the dealer lock last; two posted
    purchases amended to the same free invoice at the same time: one wins."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    dealer = await _dealer(client, h)
    p1 = await _post(client, h, (await _draft(client, h, c, _inv(), dealer=dealer))["id"])
    p2 = await _post(client, h, (await _draft(client, h, c, _inv(), dealer=dealer))["id"])
    target = _inv("AMND")
    gate = CheckGate(monkeypatch, lock=True)

    def amend(p, value):
        return client.put(f"/api/purchases/{p['id']}/amend", headers=h,
                          json=_resubmit(p, invoice_no=value, reason="Invoice number corrected"))

    results, finished_early = await gate.race(amend(p1, target), amend(p2, target.lower()))
    assert sorted(r.status_code for r in results) == [200, 409], [r.text for r in results]
    assert not any(finished_early)
    assert await _rows_for(dealer, target) == 1
