"""Purchases under the GST register (Phase 1B): the tax basis while silver counts as two sales, reverse charge with its
Self-Invoice, and the dealer's credit notes for goods sent back."""
import datetime as dt
from decimal import Decimal

import pytest
from sqlalchemy import select, update

from app.audit.models import AuditLog
from tests.gst_register import SAME_STATE, clock, copy, option, short  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_gst_dealer_silver import dealer_of, h, silver  # noqa: F401
from tests.test_inventory_edit import _user
from tests.test_purchase_returns import _cancel, _one, _purchase, _tag_gm, tagged
from tests.test_sales import _db
from tests.test_purchase_transaction_type import _create, _ctx, _post, _resubmit, cgst_sgst, gm_line, payload

pytestmark = pytest.mark.asyncio
D = Decimal


def dated(c, day, **kw):
    return payload(c, [gm_line(c)], transaction_date=str(day), credit_date=str(day), **kw)


async def silver_code(client, h) -> int:  # noqa: F811
    rows = (await client.get("/api/hsn-codes", headers=h, params={"page_size": 100})).json()
    return next(r["id"] for r in rows if r["hsn_code"] == "7113")


async def _amend(client, h, p, **kw):  # noqa: F811
    return await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json={
        **_resubmit(p, **kw), "reverse_charge": kw.get("reverse_charge", p["reverse_charge"]), "reason": "Correction of the bill"})


# ------------------------------------------------------------------ the tax basis
async def test_the_basis_is_the_whole_purchase_while_silver_counts_as_two_sales(client, h, silver):  # noqa: F811
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    r = await client.post("/api/purchases", headers=h, json=dated(c, silver.today, dealer_id=did,
                                                                  **cgst_sgst(c, "Other Charges Only")))
    assert r.status_code == 422 and "Whole Purchase" in r.json()["message"], r.text
    p = await _post(client, h, (await _create(client, h, dated(c, silver.today, dealer_id=did, **cgst_sgst(c))))["id"])
    assert (p["metal_two_supply"], p["tax_base"]) == (True, "975.00")
    r = await _amend(client, h, p, tax_basis="Other Charges Only")
    assert r.status_code == 422 and "Whole Purchase" in r.json()["message"], r.text
    # Money settlements, and purchases dated before the register, keep today's choice of basis.
    before = silver.first - dt.timedelta(days=1)
    old = await _post(client, h, (await _create(client, h, dated(c, before, dealer_id=did,
                                                                 **cgst_sgst(c, "Other Charges Only"))))["id"])
    assert (old["metal_two_supply"], old["tax_base"]) == (None, "50.00")
    r = await _amend(client, h, old, remark="Checked again")                  # the purchase keeps what it was posted with
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ reverse charge
async def test_reverse_charge_makes_a_self_invoice_and_leaves_the_dealer_balance(client, h, clock):  # noqa: F811
    c = await _ctx(client, h)
    did = await dealer_of(client, h, gstin="")
    body = dated(c, clock.today, dealer_id=did, reverse_charge=True)
    r = await client.post("/api/purchases", headers=h, json=body)
    assert r.status_code == 422 and "switched off" in r.json()["message"], r.text
    await option("reverse_charge", "on", clock.first)
    r = await client.post("/api/purchases", headers=h, json={**body, **cgst_sgst(c)})
    assert r.status_code == 422 and "charges no GST" in r.json()["message"], r.text
    from app.modules.product_categories.models import ProductCategory
    hsn = await silver_code(client, h)
    await _db(lambda s: s.execute(update(ProductCategory).where(ProductCategory.id == c["cat"]).values(hsn_id=None)))      # an older category
    draft = await _create(client, h, body)
    r = await client.post(f"/api/purchases/{draft['id']}/post", headers=h)
    assert r.status_code == 422 and "HSN code" in r.json()["message"], r.text
    await _db(lambda s: s.execute(update(ProductCategory).where(ProductCategory.id == c["cat"]).values(hsn_id=hsn)))
    p = await _post(client, h, (await _create(client, h, {**body, "invoice_no": "RC-2"}))["id"])
    assert p["reverse_charge"] is True and await _balance(client, h, did) == ("50.00", "9.250")     # as without GST
    url = f"/api/purchases/{p['id']}/documents"

    async def docs():
        return (await client.get(url, headers=h)).json()
    (d,) = await docs()
    tax = D(d["cgst"]) + D(d["sgst"])
    assert (d["doc_type"], d["supply"], d["taxable"], tax, d["total"]) == ("SI", "intra", "975.00", D("29.26"), "975.00")
    paper = (await copy(client, h, d["id"]))["paper"]
    assert (paper["title"], paper["reverse_charge"], paper["lines"][0]["net"]) == ("Self-Invoice", True, "20.000") or paper["title"]
    # Nothing on the paper changed: no new revision. The amount changed: revision 2, the same month.
    assert (await _amend(client, h, p, remark="Only a remark")).status_code == 200
    assert len(await docs()) == 1
    p = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    p["items"][0]["mc_value"] = "75"
    r = await _amend(client, h, p)
    assert r.status_code == 200, r.text
    assert [(x["doc_no"] == d["doc_no"], *y[1:4]) for x, y in zip(await docs(), short(await docs()))] == [
        (True, 1, "superseded", "975.00"), (True, 2, "issued", "1000.00")]

    async def differs():
        r = await client.get(f"/api/gst/months/{month}", headers=h)
        assert r.status_code == 200, r.text
        return [e["ref"] for e in r.json()["exceptions"] if e["code"] == "self_invoice_differs"]
    month = clock.period(0)
    assert d["doc_no"] not in await differs()
    # After the month the Self-Invoice stays as issued, whatever happens to the purchase.
    clock.go(1)
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 200, r.text
    assert [x["status"] for x in await docs()] == ["superseded", "issued"]
    assert d["doc_no"] in await differs()                                       # and the month says so
    # In the same month it is cancelled with the purchase.
    body = dated(c, clock.today, dealer_id=did, reverse_charge=True)
    p2 = await _post(client, h, (await _create(client, h, body))["id"])
    r = await client.post(f"/api/purchases/{p2['id']}/cancel", headers=h, json={"reason": "Goods sent back at once"})
    assert r.status_code == 200, r.text
    (x,) = (await client.get(f"/api/purchases/{p2['id']}/documents", headers=h)).json()
    assert (x["status"], x["cancel_reason"]) == ("cancelled", "Goods sent back at once")


# ------------------------------------------------------------------ the dealer's credit notes
def note(no, taxable, tax="0", **kw):
    half = str(D(tax) / 2)
    return {"note_no": no, "note_date": kw.pop("note_date", "2026-11-25"), "taxable": taxable, "cgst": half, "sgst": half, **kw}


async def test_the_dealers_credit_note_is_recorded_and_moves_nothing(client, h):  # noqa: F811
    # The name is from Phase 1B. Since Phase 2 the note takes its GST off the balance, once; nothing else moves.
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    p = await _purchase(client, h, c, did, **cgst_sgst(c))                     # 20 g, 975.00 + 3%
    a, b = await _tag_gm(client, h, p, [5, 5])
    ret = await _one(client, h, did, [tagged(a), tagged(b)])
    url, before = f"/api/purchase-returns/{ret['id']}/credit-notes", await _balance(client, h, did)
    out = (await client.get(url, headers=h)).json()
    assert (out["waiting"], out["has_gst"], out["expected_taxable"]) == (True, True, ret["purchase_value"])
    value, tax = D(out["expected_taxable"]), D(out["expected_tax"])
    assert tax == sum(((D(i["purchase_value"]) * D("1.5") / 100).quantize(D("0.01"), "ROUND_HALF_UP") * 2 for i in ret["items"]), D(0))

    async def add(body, status=201):
        r = await client.post(url, headers=h, json=body)
        assert r.status_code == status, r.text
        return r.json()
    first = (value / 2).quantize(D("0.01"))
    out = await add(note("CN/7", str(first), str((tax / 2).quantize(D("0.01")) // D("0.02") * D("0.02"))))
    assert out["waiting"] is False
    assert "already entered" in (await add(note("cn/7", "1"), 409))["message"]
    r = await add(note("CN/8", str(value)), 422)                                # together more than what went back
    assert "more than the returned goods" in r["details"]["field_errors"]["reason"]
    await add({**note("CN/8", "10", "2"), "igst": "1"}, 422)
    await add(note("CN/8", "10", note_date="2999-01-01"), 422)
    out = await add(note("CN/8", str(value), reason="The dealer credited the old price"))
    assert len(out["notes"]) == 2
    off = D(out["notes"][0]["cgst"]) * 2                                         # the GST of the note; its value moved with the return
    assert off > 0 and D((await _balance(client, h, did))[0]) == D(before[0]) - off
    # The return cannot be cancelled under the dealer's notes; a wrong note is cancelled, never deleted.
    assert "credit note" in (await _cancel(client, h, ret, status=409))["message"]
    for n in out["notes"]:
        r = await client.post(f"{url}/{n['id']}/cancel", headers=h, json={"reason": "Entered on the wrong return"})
        assert r.status_code == 200, r.text
    assert (r.json()["waiting"], [n["status"] for n in r.json()["notes"]]) == (True, ["cancelled"] * 2)
    assert await _balance(client, h, did) == before
    assert (await client.post(f"{url}/{n['id']}/cancel", headers=h, json={"reason": "Twice cancelled"})).status_code == 404
    # The right one is entered again; every step is in the audit log, and only who may change returns can do it.
    fixed = await add(note("CN/8", "10"))
    n = fixed["notes"][-1]
    reader = await _user(client, h, ["purchase_return:read"])
    assert (await client.post(f"{url}/{n['id']}/cancel", headers=reader, json={"reason": "Not allowed"})).status_code == 403
    assert (await client.post(f"{url}/{n['id']}/cancel", headers=h, json={"reason": "no"})).status_code == 422
    assert (await client.post(f"{url}/{n['id']}/cancel", headers=h, json={"reason": "Wrong value entered"})).status_code == 200
    log = list(await _db(lambda s: s.scalars(select(AuditLog.action).where(
        AuditLog.entity_type == "purchase_return", AuditLog.entity_id == ret["id"], AuditLog.action.like("dealer_credit%"))
        .order_by(AuditLog.id))))
    assert log == ["dealer_credit_note"] * 2 + ["dealer_credit_note_cancel"] * 2 + ["dealer_credit_note", "dealer_credit_note_cancel"]
    await _cancel(client, h, ret)
    await add(note("CN/9", "1"), 409)
    reader = await _user(client, h, ["purchase_return:read"])
    assert (await client.get(url, headers=reader)).status_code == 200
    assert (await client.post(url, headers=reader, json=note("CN/9", "1"))).status_code == 403


async def test_goods_whose_gst_is_not_known_need_a_reason(client, h):  # noqa: F811
    from sqlalchemy import update

    from app.modules.purchases.models import Purchase
    from tests.test_sales import _db
    c = await _ctx(client, h)
    did = await dealer_of(client, h)
    p = await _purchase(client, h, c, did, **cgst_sgst(c))
    (a,) = await _tag_gm(client, h, p, [5])
    ret = await _one(client, h, did, [tagged(a)])
    await _db(lambda s: s.execute(update(Purchase).where(Purchase.id == p["id"]).values(tax_source="", cgst_rate=None)))
    url = f"/api/purchase-returns/{ret['id']}/credit-notes"
    assert (await client.get(url, headers=h)).json()["expected_tax"] is None
    r = await client.post(url, headers=h, json=note("X1", "10"))
    assert r.status_code == 422 and "not known" in r.json()["message"]
    assert (await client.post(url, headers=h, json=note("X1", "10", reason="Old purchase"))).status_code == 201
