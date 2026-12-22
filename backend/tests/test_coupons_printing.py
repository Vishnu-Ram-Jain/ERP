"""Coupon Code phases 7 and 8 (ERP-DEV-094): printing with a person's answer, reprints, cancelling and editing."""
import asyncio
import datetime as dt
import json

import pytest

from app.modules.coupons import changes, printing
from app.modules.coupons.models import CouponPrintRequest
from tests._coupons import (
    REASON, TODAY, UNTIL, URL, answer, audit, body, count, counts, coupons, handover, key, lot, post, printed, reload,
    request, stored, token,
)
from tests.test_purchase_transaction_type import _h


async def cancel_rest(client, h, lot_id, expected, reason=REASON):
    return await client.post(f"{URL}/lots/{lot_id}/cancel-remaining", headers=h,
                             json={"expected_count": expected, "reason": reason})


async def edit(client, h, d, expected, reason=REASON, version=None, **change):
    b = body(**change)
    del b["quantity"]
    return await client.put(f"{URL}/lots/{d['id']}/terms", headers=h, json={
        **b, "base_version": version or d["terms_history"][0]["version"], "expected_count": expected, "reason": reason})


# ================================================================= printing
async def test_print_40_of_100_then_the_rest_later(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 100, min_bill="2000")
    before = await count(CouponPrintRequest)
    p = await post(client, h, f"/lots/{d['id']}/print-preview", {"quantity": 40})
    assert p.status_code == 200 and len(p.json()["items"]) == 40
    assert await count(CouponPrintRequest) == before and counts(await reload(client, h, d["id"])) == (0, 0, 100, 0)

    r = await request(client, h, d["id"], 40)
    assert r["state"] == "not_opened" and r["items"] == p.json()["items"]
    codes = [c.code for c in await stored(d["id"])]
    v = r["items"][39]["values"]
    assert v == {"code": codes[39], "lot_no": d["lot_no"], "serial": 40, "amount": "500.00", "min_bill": "2000.00",
                 "issued_on": TODAY.isoformat(), "valid_from": TODAY.isoformat(), "valid_until": UNTIL.isoformat(),
                 "description": "Festival Special Offer"}
    # Asking, and opening the dialog, print nothing: only a person's answer does.
    waiting = await reload(client, h, d["id"])
    assert counts(waiting) == (0, 40, 60, 0) and waiting["status"] == "waiting"
    r = (await handover(client, h, r["id"])).json()
    assert r["state"] == "waiting" and counts(await reload(client, h, d["id"])) == (0, 40, 60, 0)
    done = await answer(client, h, r["id"])
    assert done.status_code == 200 and done.json()["state"] == "closed"
    after = await reload(client, h, d["id"])
    assert counts(after) == (40, 0, 60, 0) and after["status"] == "partly_printed" and after["counts"]["valid"] == 40
    rows = await stored(d["id"])
    assert [c.print_state for c in rows] == ["printed"] * 40 + ["unprinted"] * 60
    assert all((c.printed_at is not None) == (c.serial <= 40) for c in rows)
    # Later: the next 60 are the ones never printed.
    rest = await printed(client, h, d["id"], 60)
    assert [i["values"]["serial"] for i in rest["items"]] == list(range(41, 101))
    after = await reload(client, h, d["id"])
    assert counts(after) == (100, 0, 0, 0) and after["status"] == "printed"
    assert [(x["quantity"], x["printed"], x["state"]) for x in after["prints"]] == [(60, 60, "closed"), (40, 40, "closed")]
    logs = [x for a in ("request", "handover", "outcome") for x in await audit(f"coupon_print.{a}", d["id"])]
    assert len(logs) == 6 and not any(c in json.dumps([x.after for x in logs]) for c in codes)


async def test_some_or_none_came_out(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 40)
    r = await request(client, h, d["id"], 40)
    await handover(client, h, r["id"])
    for bad in (dict(result="some"), dict(result="some", not_printed=[41], note="Paper jam"),
                dict(result="some", not_printed=range(1, 41), note="Paper jam"),
                dict(result="some", not_printed=[1, 2, 3]), dict(result="none", note="jam")):
        assert (await answer(client, h, r["id"], **bad)).status_code == 422, bad
    assert counts(await reload(client, h, d["id"])) == (0, 40, 0, 0)
    a = await answer(client, h, r["id"], "some", [2, 3, 40], "Paper jam")
    assert a.status_code == 200 and [i["position"] for i in a.json()["items"] if i["result"] == "not_printed"] == [2, 3, 40]
    assert counts(await reload(client, h, d["id"])) == (37, 0, 3, 0)
    # The answer is final.
    again = await answer(client, h, r["id"])
    assert again.status_code == 409 and "already recorded" in again.text
    assert (await handover(client, h, r["id"])).status_code == 409
    # The failed ones keep their codes and are next.
    old = {i["values"]["serial"]: i["values"]["code"] for i in a.json()["items"]}
    r2 = await request(client, h, d["id"], 3)
    assert {i["values"]["serial"]: i["values"]["code"] for i in r2["items"]} == {n: old[n] for n in (2, 3, 40)}
    await handover(client, h, r2["id"])
    assert (await answer(client, h, r2["id"], "none", note="No paper")).status_code == 200
    assert counts(await reload(client, h, d["id"])) == (37, 0, 3, 0)


async def test_the_dialog_opens_once_and_only_after_the_record(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 3)
    r = await request(client, h, d["id"], 3)
    for result in ("all", "some"):                                                 # never opened: nothing can have come out
        assert (await answer(client, h, r["id"], result, [1] if result == "some" else [], "Paper jam")).status_code == 409
    page = token()
    assert (await handover(client, h, r["id"], page)).status_code == 200
    assert (await handover(client, h, r["id"], page)).status_code == 200           # the same tab, its answer was lost
    second = await handover(client, h, r["id"])
    assert second.status_code == 409 and "already opened" in second.text
    assert len(await audit("coupon_print.handover", d["id"])) == 1
    assert (await client.post(f"{URL}/print-requests/{r['id']}/handover", headers=h, json={"page_token": "x"})).status_code == 422


async def test_a_print_that_never_opened_can_be_closed(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 5)
    r = await request(client, h, d["id"], 5)
    a = await answer(client, h, r["id"], "none")
    assert a.status_code == 200 and a.json()["note"] == "The print dialog was never opened."
    assert counts(await reload(client, h, d["id"])) == (0, 0, 5, 0)


async def test_a_repeated_request_reserves_once(client, admin_token):
    h, k = _h(admin_token), key()
    d, other = await lot(client, h, 10), await lot(client, h, 10)
    r = await request(client, h, d["id"], 4, k)
    again = await post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 4}, k)
    assert again.status_code == 200 and again.json()["id"] == r["id"]
    assert counts(await reload(client, h, d["id"])) == (0, 4, 6, 0)
    for lot_id, n in ((d["id"], 5), (other["id"], 4)):
        assert (await post(client, h, f"/lots/{lot_id}/print-requests", {"quantity": n}, k)).status_code == 409
    for b in ({"quantity": 0}, {"quantity": 201}, {}, {"quantity": 1, "coupon_ids": [1]}, {"quantity": 1, "reason": "Because"}):
        assert (await post(client, h, f"/lots/{d['id']}/print-requests", b)).status_code == 422, b
    r = await post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 7})
    assert r.status_code == 422 and "Only 6 coupons" in r.text
    assert (await post(client, h, "/lots/999999/print-requests", {"quantity": 1})).status_code == 404


async def test_two_people_print_different_coupons(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 10)
    got = await asyncio.gather(*(post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 5}) for _ in range(3)))
    ok = [r.json() for r in got if r.status_code == 201]
    assert len(ok) == 2 and sorted(r.status_code for r in got) == [201, 201, 422]
    assert sorted(i["values"]["serial"] for r in ok for i in r["items"]) == list(range(1, 11))
    # Two answers to the same print: one counts.
    await handover(client, h, ok[0]["id"])
    two = await asyncio.gather(answer(client, h, ok[0]["id"]), answer(client, h, ok[0]["id"], "none", note="Paper jam"))
    assert sorted(r.status_code for r in two) == [200, 409]


async def test_a_reprint_keeps_the_code_and_the_counts(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 5)
    await printed(client, h, d["id"], 3)
    rows = await coupons(client, h, d["id"])
    path = f"/lots/{d['id']}/print-requests"
    assert (await post(client, h, path, {"coupon_ids": [rows[0]["id"]]})).status_code == 422                       # why?
    assert (await post(client, h, path, {"coupon_ids": [rows[0]["id"]] * 2, "reason": REASON})).status_code == 422
    assert (await post(client, h, path, {"coupon_ids": [rows[4]["id"]], "reason": REASON})).status_code == 409     # not printed
    r = await request(client, h, d["id"], coupon_ids=[rows[1]["id"], rows[0]["id"]], reason="Smudged paper")
    assert r["kind"] == "reprint" and [i["values"]["code"] for i in r["items"]] == [rows[0]["code"], rows[1]["code"]]
    during = await reload(client, h, d["id"])
    assert counts(during) == (3, 0, 2, 0) and [c["waiting"] for c in await coupons(client, h, d["id"])] == [True, True] + [False] * 3
    assert (await post(client, h, path, {"coupon_ids": [rows[0]["id"]], "reason": REASON})).status_code == 409
    busy = await client.post(f"{URL}/{rows[0]['id']}/cancel", headers=h, json={"reason": REASON})
    assert busy.status_code == 409 and "reprint" in busy.text
    await handover(client, h, r["id"])
    assert (await answer(client, h, r["id"], "some", [1], "Smudged again")).status_code == 200
    assert counts(await reload(client, h, d["id"])) == (3, 0, 2, 0)                # it was printed before, so it stays so
    assert [c.print_state for c in await stored(d["id"])] == ["printed"] * 3 + ["unprinted"] * 2


async def test_expired_coupons_are_not_printed(client, admin_token, monkeypatch):
    h = _h(admin_token)
    d = await lot(client, h, 4)
    r = await request(client, h, d["id"], 2)
    monkeypatch.setattr(printing, "business_today", lambda: UNTIL + dt.timedelta(days=1))
    res = await post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 2})
    assert res.status_code == 422 and "expired" in res.text
    assert (await handover(client, h, r["id"])).status_code == 409                 # prepared earlier, opened too late
    assert (await answer(client, h, r["id"], "none")).status_code == 200


# ================================================================= cancelling
async def test_cancel_the_60_that_were_not_printed(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 100)
    await printed(client, h, d["id"], 40)
    for bad in (dict(expected=60, reason="no"), dict(expected=60, reason="     ")):
        assert (await cancel_rest(client, h, d["id"], **bad)).status_code == 422
    stale = await cancel_rest(client, h, d["id"], 100)                             # a page opened before the print
    assert stale.status_code == 409 and "60" in stale.text and counts(await reload(client, h, d["id"])) == (40, 0, 60, 0)
    r = await cancel_rest(client, h, d["id"], 60)
    assert r.status_code == 200 and counts(r.json()) == (40, 0, 0, 60) and r.json()["counts"]["valid"] == 40
    assert r.json()["status"] == "printed" and r.json()["changeable"] == 0
    rows = await stored(d["id"])
    assert len(rows) == 100                                                        # kept as void records, never deleted
    assert all((c.cancelled_at is not None, c.cancel_reason) == ((True, REASON) if c.serial > 40 else (False, "")) for c in rows)
    assert (await cancel_rest(client, h, d["id"], 60)).status_code == 409
    assert (await post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 1})).status_code == 422
    log = await audit("coupon_lot.cancel_remaining", d["id"])
    assert len(log) == 1 and log[0].after == {"lot_no": d["lot_no"], "cancelled": 60, "reason": REASON}
    assert len(await coupons(client, h, d["id"], state="cancelled")) == 60


async def test_cancel_waits_for_the_printer_answer(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 10)
    r = await request(client, h, d["id"], 4)
    shown = await reload(client, h, d["id"])
    assert (shown["changeable"], shown["waiting_answer"]) == (10, False)           # nothing was opened yet
    await handover(client, h, r["id"])
    shown = await reload(client, h, d["id"])
    assert (shown["changeable"], shown["waiting_answer"]) == (6, True)
    res = await cancel_rest(client, h, d["id"], 6)
    assert res.status_code == 409 and "Say what came out" in res.text
    assert (await edit(client, h, d, 6, amount="750")).status_code == 409
    await answer(client, h, r["id"], "none", note="Printer is off")
    # A print whose dialog never opened does not stand in the way: it is closed in the same save.
    r = await request(client, h, d["id"], 4)
    res = await cancel_rest(client, h, d["id"], 10)
    assert res.status_code == 200 and counts(res.json()) == (0, 0, 0, 10) and res.json()["status"] == "cancelled"
    assert (await handover(client, h, r["id"])).status_code == 409                 # that tab can no longer print


async def test_a_refused_cancel_changes_nothing(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 10)
    r = await request(client, h, d["id"], 4)
    assert (await cancel_rest(client, h, d["id"], 6)).status_code == 409           # it would be 10
    assert (await client.get(f"{URL}/print-requests/{r['id']}", headers=h)).json()["state"] == "not_opened"
    assert counts(await reload(client, h, d["id"])) == (0, 4, 6, 0)


async def test_cancel_against_print_at_the_same_moment(client, admin_token):
    h = _h(admin_token)
    for _ in range(3):
        d = await lot(client, h, 10)
        c, p = await asyncio.gather(cancel_rest(client, h, d["id"], 10),
                                    post(client, h, f"/lots/{d['id']}/print-requests", {"quantity": 5}))
        after = counts(await reload(client, h, d["id"]))
        # Cancel first: nothing is left to print. Print first: its dialog never opened, so cancel closes it.
        assert (c.status_code, p.status_code) in ((200, 422), (200, 201)) and after == (0, 0, 0, 10), (c.text, p.text)


async def test_cancel_one_printed_coupon(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 3)
    await printed(client, h, d["id"], 2)
    rows = await coupons(client, h, d["id"])
    url = f"{URL}/{rows[0]['id']}/cancel"
    assert (await client.post(url, headers=h, json={"reason": "x"})).status_code == 422
    r = await client.post(url, headers=h, json={"reason": "Customer lost it"})
    assert r.status_code == 200 and counts(r.json()) == (2, 0, 1, 0)
    assert r.json()["counts"]["cancelled_printed"] == 1 and r.json()["counts"]["valid"] == 1
    assert (await client.post(url, headers=h, json={"reason": "Customer lost it"})).status_code == 409
    r = await client.post(f"{URL}/{rows[2]['id']}/cancel", headers=h, json={"reason": "Not printed"})
    assert r.status_code == 409 and "not been printed" in r.text
    r = await post(client, h, f"/lots/{d['id']}/print-requests", {"coupon_ids": [rows[0]["id"]], "reason": REASON})
    assert r.status_code == 409                                                    # a cancelled coupon is never reprinted
    assert (await audit("coupon.cancel", rows[0]["id"]))[0].after == {
        "lot_no": d["lot_no"], "serial": 1, "reason": "Customer lost it"}
    hist = (await client.get(f"{URL}/{rows[0]['id']}/history", headers=h)).json()
    assert [x["what"] for x in hist] == [f"Generated in lot {d['lot_no']}", "Print requested", "Printed: confirmed", "Cancelled"]
    assert hist[-1]["note"] == "Customer lost it" and all(x["by"] for x in hist)


# ================================================================= editing
async def test_edit_moves_only_the_unprinted_coupons(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 100)
    await printed(client, h, d["id"], 40)
    new_until = (UNTIL + dt.timedelta(days=10)).isoformat()
    r = await edit(client, h, d, 60, amount="750", valid_until=new_until, min_bill="3000", description="New year offer")
    assert r.status_code == 200, r.text
    after = r.json()
    assert [(t["amount"], t["count"], t["version"]) for t in after["terms"]] == [("750.00", 60, 2), ("500.00", 40, 1)]
    assert [(t["version"], t["reason"]) for t in after["terms_history"]] == [(2, REASON), (1, "")]
    rows = await coupons(client, h, d["id"])
    assert {c["amount"] for c in rows[:40]} == {"500.00"} and {c["amount"] for c in rows[40:]} == {"750.00"}
    assert {c["valid_until"] for c in rows[:40]} == {UNTIL.isoformat()}
    assert [c.code for c in await stored(d["id"])] == [c["code"] for c in rows]
    # What is printed next carries the new terms; the paper already out keeps its copy.
    v = (await printed(client, h, d["id"], 1))["items"][0]["values"]
    assert (v["amount"], v["min_bill"], v["valid_until"], v["description"]) == ("750.00", "3000.00", new_until, "New year offer")
    hist = (await client.get(f"{URL}/{rows[40]['id']}/history", headers=h)).json()
    assert [x["what"].split(":")[0] for x in hist][:2] == [f"Generated in lot {d['lot_no']}", "Terms changed"]
    assert len((await client.get(f"{URL}/{rows[0]['id']}/history", headers=h)).json()) == 3
    log = (await audit("coupon_lot.terms", d["id"]))[0]
    assert (log.before["amount"], log.after["amount"], log.after["coupons"], log.after["reason"]) == ("500.00", "750.00", 60, REASON)


async def test_edits_that_are_refused(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 5)
    yesterday = (TODAY - dt.timedelta(days=1)).isoformat()
    for change in ({"amount": "0"}, {"min_bill": "-1"}, {"valid_from": yesterday}, {"valid_until": yesterday},
                   {"reason": "no"}, {}):                                          # {}: nothing was changed
        assert (await edit(client, h, d, 5, **change)).status_code == 422, change
    r = await client.put(f"{URL}/lots/{d['id']}/terms", headers=h, json={
        **{k: v for k, v in body(amount="9").items() if k != "quantity"}, "base_version": 1, "expected_count": 5,
        "reason": REASON, "quantity": 7})
    assert r.status_code == 422                                                    # the quantity never changes
    assert (await edit(client, h, d, 4, amount="750")).status_code == 409          # not the number the user was shown
    assert (await edit(client, h, d, 5, amount="750")).status_code == 200
    r = await edit(client, h, d, 5, amount="800", version=1)                       # a page opened before that edit
    assert r.status_code == 409 and "Reload" in r.text
    await printed(client, h, d["id"], 5)
    r = await edit(client, h, d, 5, amount="800", version=2)
    assert r.status_code == 409 and "0 unprinted" in r.text                        # all printed: nothing may change
    after = await reload(client, h, d["id"])
    assert [t["version"] for t in after["terms_history"]] == [2, 1]


async def test_a_past_start_date_may_stay(client, admin_token, monkeypatch):
    h = _h(admin_token)
    d = await lot(client, h, 2)
    monkeypatch.setattr(changes, "business_today", lambda: TODAY + dt.timedelta(days=3))
    assert (await edit(client, h, d, 2, amount="600")).status_code == 200


async def test_the_office_note_can_always_change(client, admin_token):
    h = _h(admin_token)
    d = await lot(client, h, 2)
    await printed(client, h, d["id"], 2)
    url = f"{URL}/lots/{d['id']}/note"
    r = await client.put(url, headers=h, json={"note": "Given to the Diwali counter"})
    assert r.status_code == 200 and r.json()["note"] == "Given to the Diwali counter"
    await client.put(url, headers=h, json={"note": "Given to the Diwali counter"})
    assert len(await audit("coupon_lot.note", d["id"])) == 1                       # an unchanged note is no change


async def test_a_failure_undoes_the_whole_change(client, admin_token, monkeypatch):
    h = _h(admin_token)
    d = await lot(client, h, 6)
    r = await request(client, h, d["id"], 2)
    before = await reload(client, h, d["id"])

    async def broken(*_a, **_k):
        raise RuntimeError("the last step failed")
    monkeypatch.setattr(changes, "record_audit", broken)
    for call in (cancel_rest(client, h, d["id"], 6), edit(client, h, d, 6, amount="750")):
        with pytest.raises(RuntimeError):
            await call
    monkeypatch.undo()
    monkeypatch.setattr(printing, "record_audit", broken)
    with pytest.raises(RuntimeError):
        await answer(client, h, r["id"], "none")
    monkeypatch.undo()
    assert await reload(client, h, d["id"]) == before
