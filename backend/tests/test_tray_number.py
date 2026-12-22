"""Tray Number (owner 2026-12-22, item 11): one optional, free (letters and digits) field per piece.

Given at tagging (per piece, or once for the tagging), on a Non-Tag Entry and in Asset Edit; shared
by many pieces; changing it changes nothing else and is recorded in the asset history. It is never
part of the Tag Number.
"""
import pytest

from tests._nontag import nontag_refs
from tests.test_inventory_edit import _edit, _history
from tests.test_purchase_transaction_type import _ctx, _h, gm_line, piece_line
from tests.test_tagging_phase3 import _asset, _body, _posted, _tag

pytestmark = pytest.mark.asyncio


async def _list(client, h, **params):
    r = await client.get("/api/inventory", headers=h, params={"page_size": 100, **params})
    assert r.status_code == 200, r.text
    return r.json()


async def test_tray_at_tagging_shared_and_with_leading_zeroes(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=3, gross="12")])
    item = {"mc": "10", "sale_mc": "12"}
    r = await _tag(client, h, _body(p, [{"gross_wt": "4", **item}, {"gross_wt": "4", "tray_no": "T9", **item},
                                        {"gross_wt": "4", "tray_no": "", **item}], tray_no="007"))
    assert r.status_code == 201, r.text
    ids = [x["id"] for x in r.json()["created"]]
    trays = [(await _asset(client, h, i))["tray_no"] for i in ids]
    assert trays == ["007", "T9", ""]                      # the tagging's tray, a piece's own, and none
    for i in ids:
        a = await _asset(client, h, i)
        assert "007" not in a["tag_number"] and "T9" not in a["tag_number"]
    # Piece lines: one tray for the pieces of the tagging.
    q = await _posted(client, h, c, [piece_line(c, pcs=2, rate="100")])
    r = await _tag(client, h, {"receipt_no": q["receipt_no"], "purchase_item_id": q["items"][0]["id"], "quantity": 2,
                               "sale_price": "500", "tray_no": "007"})
    assert r.status_code == 201, r.text
    rows = (await _list(client, h, f_tray_no="007"))["items"]
    assert {x["id"] for x in rows} >= set(ids[:1]) | {x["id"] for x in r.json()["created"]}
    assert all(x["tray_no"] == "007" for x in rows)
    for d in ("asc", "desc"):
        assert (await client.get("/api/inventory", headers=h, params={"sort_by": "tray_no", "sort_dir": d})).status_code == 200


async def test_a_tray_is_letters_and_digits_with_single_hyphens(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="4")])
    for bad in ("-T1", "T1-", "T--1", "A 1", "0/2", "x" * 31):
        r = await _tag(client, h, _body(p, [{"gross_wt": "4", "mc": "10", "sale_mc": "12", "tray_no": bad}]))
        assert r.status_code == 422 and "Tray Number" in r.text, r.text
    r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Direct",
                                                             "gross_wt": "2", "tray_no": " B12 "})
    assert r.status_code == 201 and r.json()["tray_no"] == "B12", r.text
    for good in ("T-1", "RING-01", "A-12"):
        r = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Direct",
                                                                 "gross_wt": "2", "tray_no": good})
        assert r.status_code == 201 and r.json()["tray_no"] == good, r.text


async def test_changing_the_tray_changes_nothing_else_and_is_in_the_history(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [gm_line(c, pcs=1, gross="4")])
    pid = (await _tag(client, h, _body(p, [{"gross_wt": "4", "mc": "10", "sale_mc": "12"}]))).json()["created"][0]["id"]
    before = await _asset(client, h, pid)
    r = await _edit(client, h, pid, tray_no="02")
    assert r.status_code == 200, r.text
    after = await _asset(client, h, pid)
    skip = {"tray_no", "updated_at", "updated_by", "reason_for_edit", "updated_by_name", "edited_at"}
    assert {k: v for k, v in after.items() if k not in skip} == {k: v for k, v in before.items() if k not in skip}
    assert after["tray_no"] == "02"
    edit = [e for e in await _history(client, h, pid) if e["action"] == "edit"][0]
    assert (edit["before"]["tray_no"], edit["after"]["tray_no"]) == ("", "02")
    assert (await _edit(client, h, pid, tray_no="0/2")).status_code == 422
