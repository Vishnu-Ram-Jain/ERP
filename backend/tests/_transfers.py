"""Stock Transfers through the API, for the tests of two branches."""
import uuid
from decimal import Decimal as D

from tests._branches import at

URL = "/api/stock-transfers"
REASON = "Checked twice in both branches"


async def post(client, h, path="", body=None, *, key=None, status=(200, 201)):
    r = await client.post(URL + path, headers={**h, "Idempotency-Key": key or uuid.uuid4().hex}, json=body)
    assert r.status_code in (status if isinstance(status, tuple) else (status,)), (path, r.status_code, r.text)
    return r.json()


def piece(tag):
    return {"kind": "piece", "tag_number": tag}


def loose(line_id, pieces, weight="0", **kw):
    return {"kind": "untagged", "purchase_item_id": line_id, "pieces": pieces, "weight": str(weight), **kw}


def silver(grams):
    return {"kind": "metal", "weight": str(grams)}


async def draft(client, h, to, *lines, **kw):
    return await post(client, h, "", {"to_branch_id": to, "lines": list(lines), **kw})


async def send(client, h, to, *lines, **kw):
    return await dispatch(client, h, await draft(client, h, to, *lines, **kw))


async def dispatch(client, h, t, **kw):
    return await post(client, h, f"/{t['id']}/dispatch", {"version": t["version"]}, **kw)


async def arrive(client, h, t, *lines, back=False, **kw):
    """``lines``: (line id, pieces, weight), or nothing for everything as sent."""
    rows = [{"line_id": i, "pieces": p, "weight": None if w is None else str(w)} for i, p, w in lines] or [
        {"line_id": ln["id"], "pieces": ln["left_pcs"] if ln["kind"] == "untagged" else 0,
         "weight": ln["left_wt"] if ln["kind"] in ("untagged", "metal") and D(ln["left_wt"]) else None}
        for ln in t["lines"] if ln["left_pcs"] or D(ln["left_wt"])]
    return await post(client, h, f"/{t['id']}/{'return' if back else 'receive'}", {"version": t["version"], "lines": rows}, **kw)


async def call_back(client, h, t, **kw):
    return await post(client, h, f"/{t['id']}/call-back", {"version": t["version"], "reason": REASON}, **kw)


async def settle(client, h, t, how, *line_ids, **kw):
    """``how``: difference, write-off or found."""
    return await post(client, h, f"/{t['id']}/{how}", {"version": t["version"], "reason": REASON,
                                                       "line_ids": list(line_ids) or [ln["id"] for ln in t["lines"]]}, **kw)


async def problems(client, h) -> list:
    r = await client.get(f"{URL}/check", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["problems"]


async def untagged_at(client, h, branch, purchase, line=0) -> tuple[int, D]:
    """(pieces, grams) still to tag there."""
    r = await client.get(f"/api/inventory/receipt/{purchase['receipt_no']}", headers=at(h, branch))
    assert r.status_code == 200, r.text
    ln = r.json()["lines"][line]
    return ln["pending_qty"], D(ln["pending_g_wt"])
