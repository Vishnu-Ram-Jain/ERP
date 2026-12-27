"""One HSN list, and changing a wrong code everywhere it applies (owner 2026-12-27): the preview, all or nothing, the bills and
purchases that keep their code, the GST invoice's revisions, and one new GST rate for every code of the goods."""
import datetime as dt
from decimal import Decimal
from itertools import count

import pytest
from sqlalchemy import delete, select, update

from tests._unique import uniq
from tests.gst_register import bill, clock, copy, documents, filing_clock, option, short  # noqa: F401
from tests.test_dealer_ledger import _balance
from tests.test_gst_dealer_silver import dealer_of
from tests.test_purchase_transaction_type import _create, _ctx, _h, _post, cgst_sgst, gm_line, payload
from tests.test_sales import _db, balance, customer, saved, weight_pieces

pytestmark = pytest.mark.asyncio
D = Decimal
REASON = "The accountant named the right code"
_numbers = count(7201)


@pytest.fixture
def h(admin_token):
    return _h(admin_token)


@pytest.fixture
async def codes(client, h):
    """``await codes(rate)``: a code of its own for the test, in the list with this GST rate."""
    made = []

    async def new(rate="3", **kw) -> str:
        code = str(next(_numbers))
        r = await client.post("/api/gst/rates", headers=h, json={"code": code, "kind": "HSN", "description": f"Goods {code}", "rate": rate,
                                                                 "valid_from": "2020-01-01", "reason": "Made up for a test", **kw})
        assert r.status_code == 201, r.text
        made.append(code)
        return code
    new.made = made
    yield new
    from app.modules.gst.models import GstRate
    from app.modules.hsn_codes.models import HsnCode
    await _db(lambda s: s.execute(delete(GstRate).where(GstRate.code.in_(made))))
    await _db(lambda s: s.execute(update(HsnCode).where(HsnCode.hsn_code.in_(made)).values(is_active=False)))


async def listed(client, h, code) -> dict:
    return next(r for r in (await client.get("/api/hsn-codes", headers=h)).json() if r["hsn_code"] == code)


async def goods(client, h, code) -> dict:
    """A category of its own with this code, and what a purchase or a piece in it needs."""
    from app.modules.product_categories.models import ProductCategory
    c, row = await _ctx(client, h), await listed(client, h, code)
    await _db(lambda s: s.execute(update(ProductCategory).where(ProductCategory.id == c["cat"]).values(hsn_id=row["id"])))
    return c


async def look(client, h, old, to, status=200, **kw):
    row = await listed(client, h, old)
    r = await client.post(f"/api/hsn-codes/{row['id']}/change-preview", headers=h, json={"to_code": to, **kw})
    assert r.status_code == status, r.text
    return r.json()


async def change(client, h, old, to, seen=None, status=200, **kw):
    row = await listed(client, h, old)
    seen = seen or (await look(client, h, old, to, **kw))["token"]
    r = await client.post(f"/api/hsn-codes/{row['id']}/change", headers=h, json={"to_code": to, "reason": REASON, "seen": seen, **kw})
    assert r.status_code == status, r.text
    return r.json()


async def bought(client, h, c, day, did, **kw):
    r = await _create(client, h, payload(c, [gm_line(c)], transaction_date=str(day), credit_date=str(day), dealer_id=did, **kw))
    return await _post(client, h, r["id"])


async def purchase(client, h, p) -> dict:
    return (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()


def but_the_code(p: dict) -> dict:
    """A purchase without its codes and its history."""
    return {**{k: v for k, v in p.items() if k not in ("items", "updated_at", "updated_by", "amendments", "amendment_count", "last_amended_at",
                                                      "last_amended_by", "row_version", "version")},
            "items": [{k: v for k, v in i.items() if k not in ("hsn", "hsn_id")} for i in p["items"]]}


async def line_codes(client, h, document_id) -> list[str]:
    d = await copy(client, h, document_id)
    return [x["hsn"] for x in (d["paper"]["lines"] if d["paper"] else d["invoice"]["lines"])]


# ------------------------------------------------------------------ the whole change
async def test_a_wrong_code_is_corrected_everywhere_at_once(client, h, clock, codes):  # noqa: F811
    from app.audit.models import AuditLog
    from app.modules.purchases.models import PurchaseChangeLog
    wrong, right = await codes(), str(next(_numbers))                       # the right one is not in the list yet
    codes.made.append(right)
    c = await goods(client, h, wrong)
    did, cust = await dealer_of(client, h), await customer(client, h)
    a, b, x, _ = await weight_pieces(client, h, c, 4)
    earlier = await saved(client, h, bill(cust, [a]))                       # a month that has ended
    clock.go(1)
    p = await bought(client, h, c, clock.today, did, **cgst_sgst(c))
    draft = await _create(client, h, payload(c, [gm_line(c)], dealer_id=did, invoice_no="D-1"))
    now = await saved(client, h, bill(cust, [b]))
    gift = f"Box {uniq(5)}"
    r = await client.post("/api/gst/gift-items", headers=h, json={"name": gift, "hsn_code": wrong, "gst_rate": "3", "usual_cost": "5"})
    assert r.status_code == 201, r.text
    p, owed, due = await purchase(client, h, p), await _balance(client, h, did), await balance(client, h, cust)

    # The preview says what changes and what stays, and writes nothing.
    seen = await look(client, h, wrong, right, description="Jewellery, right code")
    assert (seen["from_code"], seen["to_code"], seen["to_name"], seen["new_code"], seen["gst_rate"]) == (
        wrong, right, "Jewellery, right code", True, "3.000")
    assert len(seen["categories"]) == 1 and (seen["in_stock"], seen["gift_items"], seen["drafts"]) == (2, [gift], 1)
    assert p["receipt_no"] in [x["ref"] for x in seen["purchases"]] and [x["ref"] for x in seen["bills"]] == [now["bill_no"]]
    assert (seen["revisions"], seen["left_total"]) == (1, 1) and "earlier months" in seen["left"][0]["ref"]
    assert (await listed(client, h, wrong))["is_active"] and await purchase(client, h, p) == p

    body = {"to_code": right, "description": "Jewellery, right code"}
    hid = (await listed(client, h, wrong))["id"]
    for bad in ({**body, "seen": seen["token"]}, {**body, "seen": seen["token"], "reason": "x"}):                      # the reason is needed
        assert (await client.post(f"/api/hsn-codes/{hid}/change", headers=h, json=bad)).status_code == 422
    await change(client, h, wrong, right, seen["token"], description="Jewellery, right code")

    old, new = await listed(client, h, wrong), await listed(client, h, right)
    assert (old["is_active"], old["note"], old["categories"]) == (False, f"Replaced by {right}", [])
    assert (new["is_active"], new["gst_rate"], len(new["categories"])) == (True, "3.000", 1)
    # Purchases: another code, the same figures and the same saved tax; the change is in their own history.
    after = await purchase(client, h, p)
    assert [i["hsn"]["label"] for i in after["items"]] == [right] and but_the_code(after) == but_the_code(p)
    assert (await purchase(client, h, draft))["items"][0]["hsn"]["label"] == right
    logs = await _db(lambda s: _all(s, select(PurchaseChangeLog).where(PurchaseChangeLog.purchase_id == p["id"])))
    assert [(g.field, g.reason) for g in logs if g.field != "status"] == [("hsn_id", REASON)]
    assert await _balance(client, h, did) == owed and await balance(client, h, cust) == due
    # This month's bill: the invoice is issued again with the same number and amounts; the first one is kept with its code.
    docs = await documents(client, h, now["id"])
    assert [(d["revision_no"], d["status"], d["doc_no"], d["total"]) for d in docs] == [
        (1, "superseded", now["bill_no"], now["bill_total"]), (2, "issued", now["bill_no"], now["bill_total"])]
    assert [await line_codes(client, h, d["id"]) for d in docs] == [[wrong], [right]]
    # The earlier month's bill keeps its code, and its invoice its only revision.
    kept = await documents(client, h, earlier["id"])
    assert short(kept) == [("INV", 1, "issued", *short(kept)[0][3:])] and await line_codes(client, h, kept[0]["id"]) == [wrong]
    assert (await client.get(f"/api/sales/{earlier['id']}", headers=h)).json()["items"][0]["hsn_code"] == wrong
    # Stock and gifts follow.
    assert (await saved(client, h, bill(cust, [x])))["items"][0]["hsn_code"] == right
    gifts = (await client.get("/api/gst/gift-items", headers=h)).json()
    assert next(g["hsn_code"] for g in gifts if g["name"] == gift) == right
    log = (await _db(lambda s: _all(s, select(AuditLog).where(AuditLog.entity_type == "hsn_code", AuditLog.entity_id == hid,
                                                              AuditLog.action == "correct"))))[-1]
    assert (log.before["hsn_code"], log.after["hsn_code"], log.after["reason"]) == (wrong, right, REASON) and log.actor_user_id
    assert {p["id"], draft["id"]} < set(log.after["purchases"]) and log.after["bills"] == [now["id"]]
    assert "is switched off" in (await look(client, h, wrong, right, status=409))["message"]


async def _all(s, q):
    return list((await s.execute(q)).scalars())


# ------------------------------------------------------------------ what stays as it is
async def test_purchases_of_a_filed_month_and_returned_goods_keep_their_code(client, h, filing_clock, codes):  # noqa: F811
    from tests.test_gst_returns import file, review
    from tests.test_purchase_returns import _one, untagged
    clock, wrong, right = filing_clock, await codes(), await codes()  # noqa: F811
    c, did = await goods(client, h, wrong), await dealer_of(client, h)
    filed = await bought(client, h, c, clock.today, did, **cgst_sgst(c))
    clock.go(1)
    back = await bought(client, h, c, clock.today, did, invoice_no="B-2", **cgst_sgst(c))
    ret = await _one(client, h, did, [untagged(back["items"][0]["id"], 1, "5")], method="value")
    free = await bought(client, h, c, clock.today, did, invoice_no="B-3", **cgst_sgst(c))
    p0 = clock.period(0)
    await review(client, h, p0)
    assert "reviewed or filed" in str((await look(client, h, wrong, right))["left"])                 # a reviewed month already
    await file(client, h, p0)
    seen = await look(client, h, wrong, right)
    assert [x["ref"] for x in seen["purchases"]] == [free["receipt_no"]]
    assert {x["ref"]: x["note"] for x in seen["left"]} == {
        filed["receipt_no"]: f"The GST month {p0} is reviewed or filed", back["receipt_no"]: f"Goods of this line are on {ret['return_no']}"}
    before = [await purchase(client, h, x) for x in (filed, back)]
    await change(client, h, wrong, right, seen["token"])
    assert [await purchase(client, h, x) for x in (filed, back)] == before                             # untouched in every field
    assert (await purchase(client, h, free))["items"][0]["hsn"]["label"] == right


async def test_a_self_invoice_is_issued_again_only_in_its_own_month(client, h, clock, codes):  # noqa: F811
    await option("reverse_charge", "on", clock.first)
    first, second, third = [await codes() for _ in range(3)]
    c, did = await goods(client, h, first), await dealer_of(client, h, gstin="")
    p = await bought(client, h, c, clock.today, did, reverse_charge=True)

    async def docs():
        rows = (await client.get(f"/api/purchases/{p['id']}/documents", headers=h)).json()
        return [(d["revision_no"], d["status"], d["total"], (await line_codes(client, h, d["id"]))[0]) for d in rows]
    await change(client, h, first, second)
    issued = await docs()
    assert issued == [(1, "superseded", "975.00", first), (2, "issued", "975.00", second)]
    clock.go(1)
    seen = await look(client, h, second, third)
    assert seen["purchases"] == [] and seen["left"][0]["note"] == "Its Self-Invoice belongs to a month that has ended"
    await change(client, h, second, third, seen["token"])
    assert await docs() == issued and (await purchase(client, h, p))["items"][0]["hsn"]["label"] == second


async def test_a_change_after_the_preview_stops_everything(client, h, clock, codes):  # noqa: F811
    wrong, right = await codes(), await codes()
    c, cust = await goods(client, h, wrong), await customer(client, h)
    a, b = await weight_pieces(client, h, c, 2)
    seen = (await look(client, h, wrong, right))["token"]
    s = await saved(client, h, bill(cust, [a]))
    assert "changed since the preview" in (await change(client, h, wrong, right, seen, 409))["message"]
    row = await listed(client, h, wrong)
    assert row["is_active"] and len(row["categories"]) == 1 and len(await documents(client, h, s["id"])) == 1
    # An error in the last step undoes every step before it.
    seen = (await look(client, h, wrong, right))["token"]
    from app.core.exceptions import ConflictError
    from app.modules.hsn_codes import correct

    async def broken(*a, **k):
        raise ConflictError("Broken on purpose")
    kept = correct._bill
    correct._bill = broken
    try:
        assert "Broken" in (await change(client, h, wrong, right, seen, 409))["message"]
    finally:
        correct._bill = kept
    assert await listed(client, h, wrong) == row and (await listed(client, h, right))["categories"] == []
    await change(client, h, wrong, right)
    assert (await saved(client, h, bill(cust, [b])))["items"][0]["hsn_code"] == right


async def test_only_one_category_is_moved_to_another_code(client, h, clock, codes):  # noqa: F811
    """The code is right for the rest; the category's own purchases and bills follow it."""
    here, there = await codes(), await codes()
    c, d = await goods(client, h, here), await goods(client, h, here)
    did, cust = await dealer_of(client, h), await customer(client, h)
    p, q = [await bought(client, h, x, clock.today, did, invoice_no=f"I-{n}", **cgst_sgst(x)) for n, x in enumerate((c, d))]
    (a,), (b,) = await weight_pieces(client, h, c, 1), await weight_pieces(client, h, d, 1)
    s = await saved(client, h, bill(cust, [a, b]))
    seen = await look(client, h, here, there, category_id=c["cat"])
    assert (len(seen["categories"]), seen["bills_total"], seen["gift_items"]) == (1, 1, [])
    assert p["receipt_no"] in str(seen["purchases"]) and q["receipt_no"] not in str(seen["purchases"])
    await change(client, h, here, there, seen["token"], category_id=c["cat"])
    assert [(await purchase(client, h, x))["items"][0]["hsn"]["label"] for x in (p, q)] == [there, here]
    assert [i["hsn_code"] for i in (await client.get(f"/api/sales/{s['id']}", headers=h)).json()["items"]] == [there, here]
    rows = [await listed(client, h, x) for x in (here, there)]
    assert [(r["is_active"], len(r["categories"])) for r in rows] == [(True, 1), (True, 1)]
    assert (await look(client, h, here, there, status=404, category_id=c["cat"]))["message"].endswith(f"the code {here}.")


async def _move(category, hsn_id) -> None:
    from app.modules.product_categories.models import ProductCategory
    await _db(lambda s: s.execute(update(ProductCategory).where(ProductCategory.id == category).values(hsn_id=hsn_id)))


async def test_old_records_get_the_code_of_their_own_category(client, h, clock, codes):  # noqa: F811
    """Owner 2026-12-28: links, coins and frames all had the wrong code once. Coins have their own code by now, so an old
    record of a coin gets that one, never the code entered for the links. Without a usable code nothing is guessed."""
    wrong, right, coins, five = await codes(), await codes(), await codes(), await codes("5")
    c, coin, bare, dear = [await goods(client, h, wrong) for _ in range(4)]
    did, cust = await dealer_of(client, h), await customer(client, h)
    r = await _create(client, h, payload(c, [gm_line(c), gm_line(coin)], transaction_date=str(clock.today), credit_date=str(clock.today),
                                         dealer_id=did, invoice_no="OWN-CODE-1", **cgst_sgst(c)))
    mixed = await purchase(client, h, await _post(client, h, r["id"]))
    only = await bought(client, h, coin, clock.today, did, invoice_no="OWN-CODE-2", **cgst_sgst(c))
    none = await bought(client, h, bare, clock.today, did, invoice_no="OWN-CODE-3", **cgst_sgst(c))
    other = await bought(client, h, dear, clock.today, did, invoice_no="OWN-CODE-4", **cgst_sgst(c))
    (a,), (b,), (x,) = [await weight_pieces(client, h, k, 1) for k in (c, coin, bare)]
    s, t = await saved(client, h, bill(cust, [a, b])), await saved(client, h, bill(cust, [x]))
    await _move(coin["cat"], (await listed(client, h, coins))["id"])
    await _move(bare["cat"], None)
    await _move(dear["cat"], (await listed(client, h, five))["id"])

    mixed = await purchase(client, h, mixed)
    seen = await look(client, h, wrong, right)
    assert len(seen["categories"]) == 1 and len(seen["others"]) == 1 and seen["others"][0].endswith(f": {coins}")
    notes = {x["ref"]: x["note"] for x in seen["purchases"]}
    assert notes[mixed["receipt_no"]] == ", ".join(sorted((right, coins))) and notes[only["receipt_no"]] == coins
    unclear = {x["ref"]: x["note"] for x in seen["unclear"]}
    assert "no HSN code in use" in unclear[none["receipt_no"]] and "no HSN code in use" in unclear[t["bill_no"]]
    assert "another GST rate" in unclear[other["receipt_no"]]
    assert not {none["receipt_no"], other["receipt_no"]} & set(notes)
    await change(client, h, wrong, right, seen["token"])

    async def of(p):
        return [i["hsn"]["label"] for i in (await purchase(client, h, p))["items"]]
    after = await purchase(client, h, mixed)
    assert await of(mixed) == [right, coins] and but_the_code(after) == but_the_code(mixed)
    assert (await of(only), await of(none), await of(other)) == ([coins], [wrong], [wrong])
    docs = await documents(client, h, s["id"])
    assert [(d["revision_no"], d["status"], await line_codes(client, h, d["id"])) for d in docs] == [
        (1, "superseded", [wrong, wrong]), (2, "issued", [right, coins])]
    assert len(await documents(client, h, t["id"])) == 1
    row = await listed(client, h, wrong)
    assert row["is_active"] and row["categories"] == []                    # still on: two lines wait for their category

    # The categories are put right, and the same change does the rest.
    await _move(bare["cat"], (await listed(client, h, coins))["id"])
    await _move(dear["cat"], (await listed(client, h, right))["id"])
    seen = await look(client, h, wrong, right)
    assert seen["unclear_total"] == 0
    await change(client, h, wrong, right, seen["token"])
    assert (await of(none), await of(other), await of(mixed)) == ([coins], [right], [right, coins])
    assert await line_codes(client, h, (await documents(client, h, t["id"]))[-1]["id"]) == [coins]
    assert not (await listed(client, h, wrong))["is_active"]


async def test_a_code_is_never_corrected_to_one_with_another_rate(client, h, codes):
    here, five, later = await codes(), await codes("5"), await codes()
    for to, text in ((five, "has 5% GST"), (here, "already"), ("998311", "services"), ("711319", "4 digits")):
        r = await look(client, h, here, to, status=422)
        assert text in r["message"], r
    # The same rate today, another one from next month on.
    from app.common.dates import business_today
    r = await client.post("/api/gst/rates", headers=h, json={
        "code": later, "kind": "HSN", "description": "Goods", "rate": "5", "valid_from": str(business_today() + dt.timedelta(days=40)), "reason": "New law"})
    assert r.status_code == 201, r.text
    assert "same GST rate" in (await look(client, h, here, later, status=422))["message"]
    # 7106 and 7112 belong to the silver of the dealers.
    assert "silver given to" in (await look(client, h, "7106", here, status=409))["message"]


# ------------------------------------------------------------------ a new GST rate, entered once
async def test_a_new_rate_is_entered_once_for_all_goods(client, h, codes):
    """A bill has one GST rate: every goods code with it changes together, with the tax rows of bills and purchases."""
    from app.common.dates import business_today
    from app.modules.gst.models import GstRate
    from app.modules.taxes.models import Tax
    here, own = await codes(), await codes("5")                              # one with a rate of its own is left alone
    day = business_today() + dt.timedelta(days=3)
    tax_ids = {t["id"] for t in (await client.get("/api/taxes", headers=h)).json()}
    rate_ids = {r["id"] for r in (await client.get("/api/gst/rates", headers=h)).json()}

    async def post(status=200, **kw):
        r = await client.post("/api/gst/rates/change", headers=h, json={
            "group": "goods", "rate": "4", "valid_from": str(day), "reason": "The Council changed it", "reference": "1/2027", **kw})
        assert r.status_code == status, r.text
        return r.json()

    async def on(when) -> dict:
        rows = (await client.get("/api/gst/rates", headers=h)).json()
        return {r["code"]: D(r["rate"]) for r in rows if r["valid_from"] <= str(when) and (r["valid_to"] or "9999") >= str(when)}
    try:
        assert "already" in (await post(422, rate="3"))["message"]
        await post(422, valid_from=str(business_today() - dt.timedelta(days=1)))
        assert await on(day) == await on(business_today())
        await post()
        before, after = await on(business_today()), await on(day)
        assert {c for c in after if after[c] != before[c]} >= {"7113", "7114", "7118", "7106", "7112", here}
        assert after["7113"] == 4 and after[own] == 5 and after["9987"] == before["9987"] == 18
        # What bills and purchases are calculated with follows by itself; the comparison agrees on both days.
        for when in (business_today(), day):
            rows = (await client.get(f"/api/gst/comparison?on={when}", headers=h)).json()
            assert {r["result"] for r in rows if r["code"] in ("7113", "9987")} == {"same"}, when
    finally:
        await _db(lambda s: s.execute(delete(GstRate).where(GstRate.id.not_in(rate_ids))))
        await _db(lambda s: s.execute(update(GstRate).where(GstRate.id.in_(rate_ids), GstRate.valid_to == day - dt.timedelta(days=1)).values(valid_to=None)))
        await _db(lambda s: s.execute(delete(Tax).where(Tax.id.not_in(tax_ids))))
        await _db(lambda s: s.execute(update(Tax).where(Tax.id.in_(tax_ids), Tax.valid_to == day - dt.timedelta(days=1)).values(valid_to=None)))
