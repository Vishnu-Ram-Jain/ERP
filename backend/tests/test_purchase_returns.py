"""Purchase Return (owner-approved design and decisions D1-D9, 2026-12-16).

Example purchase (``gm_line``): 2 pcs, 10 g @ 92.5 -> pure 9.250 g, MC 50 flat, rate 100/g,
Sub Total 975.00; Pure Wt With Mc(Value) leaves 50.00 Cr value and 9.250 g Cr metal.

* Four settlement methods; the debit first reduces what is open on the item's own purchase,
  money and metal separately; the rest is owed by the dealer on the note (no netting with
  other purchases or the opening balance).
* Tagged pieces move in_stock -> returned (and back); untagged goods are counted against the
  line and never become taggable again.
* Partial untagged returns are costed in proportion, the closing one takes the exact remainder.
* Append-only ledger; edit (new version) and cancel until a Receive settles the note.
"""
import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import text, update

from app.core.database import AsyncSessionLocal, engine
from app.modules.inventory.models import Product
from app.modules.purchase_returns.settlement import ItemFigures, item_default_amount, item_metal, method_problem, share
from tests.test_dealer_ledger import _balance, _dealer
from tests.test_dealer_transactions import _outstanding, _reconciles, _save
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import (
    _create, _create_paid, _ctx, _h, _post, _resubmit, gm_line, payload, piece_line,
)
from tests.test_tagging_phase3 import _body, _stored, _tag

pytestmark = pytest.mark.asyncio
D = Decimal
URL = "/api/purchase-returns"


# ------------------------------------------------------------------ helpers
def _key():
    return f"pr-{uuid.uuid4().hex}"


def tagged(pid):
    return {"product_id": pid}


def untagged(line_id, qty, gross=None):
    out = {"purchase_item_id": line_id, "qty": qty}
    if gross is not None:
        out["gross_wt"] = str(gross)
    return out


def block(dealer, items, method="pure", basis=None, amount=None, amount_reason="", remark=""):
    b = {"dealer_id": dealer, "method": method, "items": items, "amount_reason": amount_reason, "remark": remark}
    if basis:
        b["metal_basis"] = basis
    if amount is not None:
        b["settle_amount"] = str(amount)
    return b


async def _return(client, h, blocks, *, reason="Damaged goods", key=None, status=201):
    r = await client.post(URL, headers={**h, "Idempotency-Key": key or _key()},
                          json={"reason": reason, "dealers": blocks})
    if status is None:                                     # raw response (races)
        return r
    assert r.status_code == status, r.text
    return r.json()


async def _one(client, h, dealer, items, **kw):
    status = kw.pop("status", 201)
    out = await _return(client, h, [block(dealer, items, **kw)], status=status)
    return out if status != 201 else out["returns"][0]


async def _amend(client, h, ret, items=None, *, status=200, reason="Corrected the return", **kw):
    body = {"version": ret["version"], "reason": reason, "method": kw.pop("method", ret["method"]),
            "metal_basis": kw.pop("basis", ret["metal_basis"]), "amount_reason": kw.pop("amount_reason", ""),
            "remark": kw.pop("remark", ret["remark"]),
            "items": items if items is not None else _items_of(ret)}
    if "amount" in kw:
        body["settle_amount"] = None if kw["amount"] is None else str(kw.pop("amount"))
    r = await client.put(f"{URL}/{ret['id']}", headers=h, json=body)
    assert r.status_code == status, r.text
    return r.json()


async def _cancel(client, h, ret, *, status=200, reason="Dealer refused the goods"):
    r = await client.post(f"{URL}/{ret['id']}/cancel", headers=h, json={"version": ret["version"], "reason": reason})
    assert r.status_code == status, r.text
    return r.json()


def _items_of(ret):
    out = []
    for it in ret["items"]:
        if it["kind"] == "tagged":
            out.append(tagged(it["product_id"]))
        else:
            out.append(untagged(it["purchase_item_id"], it["qty"], it["gross_wt"] if it["weighted"] else None))
    return out


async def _purchase(client, h, c, dealer, lines=None, **hdr):
    lines = lines or [gm_line(c)]
    return await _post(client, h, (await _create(client, h, payload(c, lines, dealer_id=dealer, **hdr)))["id"])


async def _tag_gm(client, h, p, grams, idx=0):
    r = await _tag(client, h, _body(p, [{"gross_wt": str(g), "sale_mc": "10"} for g in grams], idx))
    assert r.status_code == 201, r.text
    return [x["id"] for x in r.json()["created"]]


async def _tag_pieces(client, h, p, qty, idx=0):
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][idx]["id"],
                               "quantity": qty, "sale_price": "500"})
    assert r.status_code == 201, r.text
    return [x["id"] for x in r.json()["created"]]


async def _entries(return_id):
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT operation, value, metal, reverses_id FROM dealer_ledger_entries "
            "WHERE source_type='purchase_return' AND source_id=:i ORDER BY id"), {"i": return_id})).all()
    return [(r.operation, str(D(str(r.value)).quantize(D("0.01"))), str(D(str(r.metal)).quantize(D("0.001"))),
             r.reverses_id is not None) for r in rows]


async def _status(pid):
    return (await _stored(pid)).status


async def _lot(client, h, p, **params):
    r = await client.get(f"{URL}/lot", headers=h, params={"receipt_no": p["receipt_no"], **params})
    assert r.status_code == 200, r.text
    return r.json()


async def _setup(client, admin_token, **dealer_kw):
    h = _h(admin_token)
    c = await _ctx(client, h)
    return h, c, await _dealer(client, h, **dealer_kw)


def _figures(ret):
    return (ret["settle_metal"], ret["settle_amount"], ret["applied_value"], ret["applied_metal"],
            ret["due_value"], ret["due_metal"])


# ------------------------------------------------------------------ pure rules
async def test_the_owners_method_examples():
    """Gross 20, pure 18.5, MC 200, Purchase Value 1,865."""
    it = ItemFigures(True, D("20"), D("18.5"), D("200"), D("1865"))
    assert (item_metal(it, "gross", None), item_default_amount(it, "gross")) == (D("20.000"), D("0.00"))
    assert (item_metal(it, "pure", None), item_default_amount(it, "pure")) == (D("18.500"), D("0.00"))
    assert (item_metal(it, "value", None), item_default_amount(it, "value")) == (D("0.000"), D("1865.00"))
    assert (item_metal(it, "metal_value", "gross"), item_default_amount(it, "metal_value")) == (D("20.000"),
                                                                                                D("200.00"))
    assert (item_metal(it, "metal_value", "pure"), item_default_amount(it, "metal_value")) == (D("18.500"),
                                                                                               D("200.00"))


async def test_weightless_items_cannot_use_gross_or_pure_and_bring_their_value_to_metal_value():
    piece = ItemFigures(False, D("0"), D("0"), D("0"), D("1000"))
    weighed = ItemFigures(True, D("10"), D("9.25"), D("50"), D("975"))
    for method in ("gross", "pure"):
        assert "priced per piece" in method_problem([weighed, piece], method, None)
    assert method_problem([weighed, piece], "metal_value", None).startswith("Metal + Value: choose")
    assert method_problem([weighed, piece], "metal_value", "pure") is None
    # Weighed item: its MC; weightless item: its Purchase Value (no MC counted twice).
    assert [item_default_amount(i, "metal_value") for i in (weighed, piece)] == [D("50.00"), D("1000.00")]
    assert item_metal(piece, "metal_value", "gross") == D("0.000")


async def test_share_is_exact_and_deterministic():
    assert share(D("100"), [D("1"), D("1"), D("1")]) == [D("33.34"), D("33.33"), D("33.33")]
    assert sum(share(D("1000.01"), [D("975"), D("50"), D("0")])) == D("1000.01")
    assert share(D("10"), [D("0"), D("0")]) == [D("5.00"), D("5.00")]          # all defaults zero
    assert share(D("0"), [D("5"), D("7")]) == [D("0.00"), D("0.00")]
    assert share(D("0.01"), [D("1"), D("3")]) == [D("0.00"), D("0.01")]       # remainder to the largest


# ------------------------------------------------------------------ the four methods, ledger, allocation
@pytest.mark.parametrize("method,basis,expected,balance", [
    # settle metal, amount, applied value, applied metal, due value, due metal; balance after
    ("pure", None, ("9.250", "0.00", "0.00", "9.250", "0.00", "0.000"), ("50.00", "0.000")),
    ("gross", None, ("10.000", "0.00", "0.00", "9.250", "0.00", "0.750"), ("50.00", "-0.750")),
    ("value", None, ("0.000", "975.00", "50.00", "0.000", "925.00", "0.000"), ("-925.00", "9.250")),
    ("metal_value", "gross", ("10.000", "50.00", "50.00", "9.250", "0.00", "0.750"), ("0.00", "-0.750")),
    ("metal_value", "pure", ("9.250", "50.00", "50.00", "9.250", "0.00", "0.000"), ("0.00", "0.000")),
])
async def test_untagged_lot_return_by_each_method(client, admin_token, method, basis, expected, balance):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    line = p["items"][0]["id"]
    ret = await _one(client, h, dealer, [untagged(line, 2, "10")], method=method, basis=basis)
    assert _figures(ret) == expected
    assert (ret["status"], ret["version"], ret["total_pcs"], ret["purchase_value"]) == ("active", 1, 2, "975.00")
    assert ret["return_no"].startswith("PR2627")
    assert (ret["ledger_value"], ret["ledger_metal"]) == (f"{-D(expected[1]):.2f}", f"{-D(expected[0]):.3f}")
    assert await _balance(client, h, dealer) == balance
    # One ledger entry per application row; they add up to the return's ledger movement.
    entries = await _entries(ret["id"])
    assert sum(D(e[1]) for e in entries) == D(ret["ledger_value"])
    assert sum(D(e[2]) for e in entries) == D(ret["ledger_metal"])
    o = await _outstanding(client, h, dealer)
    assert _reconciles(o)
    rows = {r["target"]: r for r in o["rows"]}
    if "purchase" in rows:          # a purchase with nothing left open is not listed
        assert rows["purchase"]["returned_value"] == f"{-D(expected[2]):.2f}"
        assert rows["purchase"]["returned_metal"] == f"{-D(expected[3]):.3f}"
    else:
        assert (expected[2], expected[3]) == ("50.00", "9.250")
    if D(expected[4]) or D(expected[5]):
        assert (rows["purchase_return"]["remaining_value"], rows["purchase_return"]["remaining_metal"]) == \
            (f"{-D(expected[4]):.2f}", f"{-D(expected[5]):.3f}")
    else:
        assert "purchase_return" not in rows


async def test_agreed_amount_needs_a_reason_and_is_never_on_gross_or_pure(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    line = p["items"][0]["id"]
    r = await _one(client, h, dealer, [untagged(line, 2, "10")], method="value", amount="900", status=422)
    assert "reason" in r["message"]
    r = await _one(client, h, dealer, [untagged(line, 2, "10")], method="pure", amount="10", status=422)
    assert "metal only" in r["message"]
    ret = await _one(client, h, dealer, [untagged(line, 2, "10")], method="value", amount="900",
                     amount_reason="Agreed discount with dealer")
    assert (ret["default_amount"], ret["settle_amount"], ret["amount_reason"]) == ("975.00", "900.00",
                                                                                  "Agreed discount with dealer")
    assert (ret["applied_value"], ret["due_value"]) == ("50.00", "850.00")


async def test_no_netting_with_the_opening_balance_or_another_purchase(client, admin_token):
    """D3/D4: the dealer's opening Credit and another open purchase are left alone."""
    h, c, dealer = await _setup(client, admin_token, credit_value="10000")
    p1 = await _purchase(client, h, c, dealer)
    await _purchase(client, h, c, dealer)
    ret = await _one(client, h, dealer, [untagged(p1["items"][0]["id"], 2, "10")], method="value")
    assert (ret["applied_value"], ret["due_value"]) == ("50.00", "925.00")
    o = await _outstanding(client, h, dealer)
    assert _reconciles(o)
    by_ref = {(r["target"], r["purchase_id"]): r for r in o["rows"]}
    assert by_ref[("opening", None)]["remaining_value"] == "10000.00"
    assert [r["remaining_value"] for r in o["rows"] if r["target"] == "purchase"] == ["0.00", "50.00"]


async def test_one_submission_covers_several_dealers_atomically(client, admin_token):
    h, c, d1 = await _setup(client, admin_token)
    d2 = await _dealer(client, h)
    p1 = await _purchase(client, h, c, d1)
    p2 = await _purchase(client, h, c, d2)
    (a,) = await _tag_gm(client, h, p1, ["5"])
    out = await _return(client, h, [block(d1, [tagged(a)], method="pure"),
                                    block(d2, [untagged(p2["items"][0]["id"], 2, "10")], method="gross")])
    assert [r["dealer_id"] for r in out["returns"]] == [d1, d2]
    assert len({r["batch_id"] for r in out["returns"]}) == 1
    assert int(out["returns"][1]["return_no"][-4:]) == int(out["returns"][0]["return_no"][-4:]) + 1
    assert await _status(a) == "returned"
    # A bad block refuses the whole submission.
    (b,) = await _tag_gm(client, h, p1, ["5"])
    bad = await _return(client, h, [block(d1, [tagged(b)]), block(d2, [untagged(p2["items"][0]["id"], 1, "1")])],
                        status=422)
    assert "dealers.1" in str(bad["details"])
    assert await _status(b) == "in_stock"


async def test_idempotent_submission(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    key = _key()
    body = [block(dealer, [untagged(p["items"][0]["id"], 1, "4")])]
    first = await _return(client, h, body, key=key)
    again = await client.post(URL, headers={**h, "Idempotency-Key": key}, json={"reason": "Damaged goods",
                                                                                 "dealers": body})
    assert again.status_code == 201 and again.headers.get("Idempotent-Replayed") == "true"
    assert again.json()["batch_id"] == first["batch_id"]
    other = await client.post(URL, headers={**h, "Idempotency-Key": key}, json={"reason": "Other reason",
                                                                                 "dealers": body})
    assert other.status_code == 409
    assert (await client.post(URL, headers=h, json={"reason": "Damaged goods", "dealers": body})).status_code == 422


# ------------------------------------------------------------------ tagged pieces and eligibility
async def test_tagged_piece_moves_to_returned_and_cannot_be_sold_or_returned_twice(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    a, b = await _tag_gm(client, h, p, ["6", "4"])
    assert (await _stored(a)).purchase_value == D("585.00")
    tag_a = (await _stored(a)).tag_number
    scan = await client.get(f"{URL}/piece", headers=h, params={"tag": tag_a})
    assert scan.status_code == 200 and scan.json()["purchase_value"] == "585.00"
    ret = await _one(client, h, dealer, [tagged(a)], method="metal_value", basis="pure")
    # The piece's own weights and Purchase Value (D1): pure 6 x 0.925, MC share 30 (MC flat 50 on 10 g).
    item = ret["items"][0]
    assert (item["gross_wt"], item["pure_wt"], item["purchase_value"]) == ("6.000", "5.550", "585.00")
    assert item["snapshot"]["tag_number"] == tag_a and item["snapshot"]["receipt_no"] == p["receipt_no"]
    assert await _status(a) == "returned"
    again = await client.get(f"{URL}/piece", headers=h, params={"tag": tag_a})
    assert again.status_code == 422 and ret["return_no"] in again.json()["message"]
    dup = await _one(client, h, dealer, [tagged(a)], status=422)
    assert "already returned" in dup["message"]
    twice = await _one(client, h, dealer, [tagged(b), tagged(b)], status=422)
    assert "twice" in twice["message"]
    # The piece keeps its Tag Number, line and value.
    s = await _stored(a)
    assert (s.tag_number, s.purchase_item_id, s.purchase_value) == (tag_a, p["items"][0]["id"], D("585.00"))


async def test_sold_or_other_dealers_pieces_are_refused(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    other = await _dealer(client, h)
    p = await _purchase(client, h, c, dealer)
    a, b = await _tag_gm(client, h, p, ["5", "5"])
    async with AsyncSessionLocal() as s:
        await s.execute(update(Product).where(Product.id == a).values(status="sold"))
        await s.commit()
    r = await _one(client, h, dealer, [tagged(a)], status=422)
    assert "sold" in r["message"]
    r = await _one(client, h, other, [tagged(b)], status=422)
    assert "another dealer" in r["message"]



async def test_historical_purchase_return_is_a_receivable_and_never_reduces_the_opening(client, admin_token):
    """D3: a purchase posted before the ledger has no reliable link to the opening balance, so
    its whole debit is owed by the dealer on the note; the opening balance never changes."""
    h, c, dealer = await _setup(client, admin_token, credit_value="1000")
    p = await _post(client, h, (await _create_paid(client, h, payload(c, [gm_line(c)], dealer_id=dealer,
                                                                      business_model="Cash and Carry")))["id"])
    (a,) = await _tag_gm(client, h, p, ["5"])
    async with engine.begin() as conn:                      # as a purchase posted before the ledger
        await conn.execute(text("UPDATE purchase_payments SET is_deleted=true WHERE purchase_id=:i"), {"i": p["id"]})
        await conn.execute(text("UPDATE purchases SET calc_version=NULL, bill_value_by='Net Weight & Value', "
                                "business_model='Credit' WHERE id=:i"), {"i": p["id"]})
    ret = await _one(client, h, dealer, [tagged(a)])
    assert (ret["settle_metal"], ret["applied_value"], ret["applied_metal"]) == ("4.625", "0.00", "0.000")
    assert [(x["target"], x["metal"]) for x in ret["applications"]] == [("return", "4.625")]
    assert (ret["due_value"], ret["due_metal"]) == ("0.00", "4.625")
    assert await _balance(client, h, dealer) == ("1000.00", "-4.625")
    async with engine.connect() as conn:
        opening = (await conn.execute(text("SELECT credit_value, credit_metal FROM dealers WHERE id=:i"),
                                      {"i": dealer})).one()
    assert (D(str(opening[0])), D(str(opening[1]))) == (D("1000"), D("0"))

async def test_lot_with_tagged_untagged_and_partial_returns_reconciles_cost(client, admin_token):
    """D5: 3 pcs / 10 g: tag 3.333 g, return 3.333 g untagged, then the last 3.334 g: every
    paisa of the 975.00 Sub Total is placed once; nothing is left unallocated."""
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])
    line = p["items"][0]["id"]
    (a,) = await _tag_gm(client, h, p, ["3.333"])
    assert (await _stored(a)).purchase_value == D("324.97")
    r1 = await _one(client, h, dealer, [untagged(line, 1, "3.333")])
    assert r1["items"][0]["purchase_value"] == "324.97"
    r2 = await _one(client, h, dealer, [untagged(line, 1, "3.334")])
    assert r2["items"][0]["purchase_value"] == "325.06" and r2["items"][0]["cost_discrepancy"] is None
    (ln,) = (await _lot(client, h, p))["lines"]
    assert (ln["tagged_value"], ln["untagged_returned_value"], ln["unallocated_value"]) == ("324.97", "650.03", "0.00")
    assert (ln["pending_qty"], ln["pending_g_wt"], ln["returned_untagged_qty"]) == (0, "0.000", 2)
    # Returned goods can never be tagged.
    r = await _tag(client, h, _body(p, [{"gross_wt": "1", "sale_mc": "10"}]))
    assert r.status_code in (409, 422), r.text


async def test_untagged_return_then_tagging_does_not_allocate_cost_twice(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])
    line = p["items"][0]["id"]
    r1 = await _one(client, h, dealer, [untagged(line, 1, "3.333")])
    assert r1["items"][0]["purchase_value"] == "324.97"
    a, b = await _tag_gm(client, h, p, ["3.333", "3.334"])
    values = [(await _stored(x)).purchase_value for x in (a, b)]
    assert values == [D("324.97"), D("325.06")]
    assert sum(values) + D("324.97") == D("975.00")
    (ln,) = (await _lot(client, h, p))["lines"]
    assert ln["unallocated_value"] == "0.00"
    # Cancel the partial return: its goods are pending again, the pieces in stock are re-sequenced
    # (sold or returned pieces never are), and tagging the rest places the last paisa exactly.
    await _cancel(client, h, r1)
    (ln,) = (await _lot(client, h, p))["lines"]
    assert (ln["pending_qty"], ln["pending_g_wt"], ln["unallocated_value"]) == (1, "3.333", "324.97")
    (c3,) = await _tag_gm(client, h, p, ["3.333"])
    values = [(await _stored(x)).purchase_value for x in (a, b, c3)]
    assert sum(values) == D("975.00")
    assert (await _lot(client, h, p))["lines"][0]["unallocated_value"] == "0.00"



async def test_restored_tagged_pieces_are_resequenced_on_cancel_and_edit(client, admin_token):
    """D5 with restored pieces: a piece that was out on a return while the line's sequence
    changed comes back in stock at its re-sequenced value (the existing costing.recalc_line,
    in-stock pieces only, audited), so the line still adds up exactly to its Sub Total."""
    h, c, dealer = await _setup(client, admin_token)
    for how in ("cancel", "edit"):
        p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])          # 10 g, Sub Total 975.00
        line = p["items"][0]["id"]
        (a,) = await _tag_gm(client, h, p, ["3.002"])
        r1 = await _one(client, h, dealer, [untagged(line, 1, "3.001")], method="value")
        (b,) = await _tag_gm(client, h, p, ["3.997"])
        assert [(await _stored(x)).purchase_value for x in (a, b)] == [D("292.70"), D("389.71")]
        r2 = await _one(client, h, dealer, [tagged(b)], method="value")
        await _cancel(client, h, r1)                       # B is out: kept at 389.71 meanwhile
        assert (await _stored(b)).purchase_value == D("389.71")
        if how == "cancel":
            await _cancel(client, h, r2)
        else:                                              # the edit swaps B for the untagged goods
            r2 = await _amend(client, h, r2, [untagged(line, 1, "3.001")])
        stored = await _stored(b)
        assert (stored.status, stored.purchase_value) == ("in_stock", D("389.70")), how
        if how == "cancel":
            (rest,) = await _tag_gm(client, h, p, ["3.001"])
            third = (await _stored(rest)).purchase_value
        else:
            third = D(r2["items"][0]["purchase_value"])
        assert D("292.70") + D("389.70") + third == D("975.00"), (how, third)
        assert (await _lot(client, h, p))["lines"][0]["unallocated_value"] == "0.00"

async def test_untagged_limits_and_weight_rules(client, admin_token):
    """D7: never 0 pieces with weight left, or pieces with no weight left."""
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])
    line = p["items"][0]["id"]
    await _tag_gm(client, h, p, ["4"])
    for items, text_ in (([untagged(line, 3, "6")], "only 2 untagged piece"),
                         ([untagged(line, 1, "6.5")], "only 6.000 g"),
                         ([untagged(line, 2, "5")], "with no piece"),
                         ([untagged(line, 1, "6")], "with no weight"),
                         ([untagged(line, 1)], "enter the gross weight")):
        r = await _one(client, h, dealer, items, status=422)
        assert text_ in r["message"], r["message"]


async def test_piece_line_return_by_value_and_mixed_block(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [piece_line(c, pcs=4, rate="250"), gm_line(c)])
    piece_ln, gm_ln = p["items"][0]["id"], p["items"][1]["id"]
    r = await _one(client, h, dealer, [untagged(piece_ln, 1)], method="gross", status=422)
    assert "priced per piece" in r["message"]
    r = await _one(client, h, dealer, [untagged(piece_ln, 1, "1")], status=422)
    assert "only the quantity" in r["message"]
    ret = await _one(client, h, dealer, [untagged(piece_ln, 2), untagged(gm_ln, 2, "10")], method="metal_value",
                     basis="pure")
    # Weightless: its Purchase Value 500; weighed: its MC 50 -> default 550; metal 9.250 g.
    assert (ret["default_amount"], ret["settle_amount"], ret["settle_metal"]) == ("550.00", "550.00", "9.250")
    assert [i["settle_value"] for i in ret["items"]] == ["500.00", "50.00"]


# ------------------------------------------------------------------ edit and cancel
async def test_edit_reverses_and_reposts_and_restores_pieces(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    a, b = await _tag_gm(client, h, p, ["6", "4"])
    ret = await _one(client, h, dealer, [tagged(a)], method="pure")
    assert await _entries(ret["id"]) == [("pr_post", "0.00", "-5.550", False)]
    ret2 = await _amend(client, h, ret, [tagged(b)], method="gross")
    assert (ret2["version"], ret2["settle_metal"], ret2["return_no"]) == (2, "4.000", ret["return_no"])
    assert [e[0] for e in await _entries(ret["id"])] == ["pr_post", "pr_amend_rev", "pr_amend"]
    assert (await _status(a), await _status(b)) == ("in_stock", "returned")
    assert await _balance(client, h, dealer) == ("50.00", "5.250")
    stale = await _amend(client, h, ret, [tagged(a)], status=409)
    assert "version 2" in stale["message"]
    assert _reconciles(await _outstanding(client, h, dealer))
    done = await _cancel(client, h, ret2)
    assert done["status"] == "cancelled"
    assert await _status(b) == "in_stock"
    assert await _balance(client, h, dealer) == ("50.00", "9.250")
    assert [e[0] for e in await _entries(ret["id"])][-1] == "pr_cancel_rev"
    assert (await _cancel(client, h, done, status=409))["message"].endswith("cannot be cancelled again.")
    # After the cancellation the piece can be returned again.
    await _one(client, h, dealer, [tagged(b)])


async def test_edit_untagged_quantity_recosts_and_frees_goods(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=3)])
    line = p["items"][0]["id"]
    ret = await _one(client, h, dealer, [untagged(line, 2, "6.666")], method="value")
    assert ret["purchase_value"] == "649.94"
    ret2 = await _amend(client, h, ret, [untagged(line, 1, "3.333")])
    assert (ret2["purchase_value"], ret2["settle_amount"]) == ("324.97", "324.97")
    (ln,) = (await _lot(client, h, p))["lines"]
    assert (ln["pending_qty"], ln["pending_g_wt"]) == (2, "6.667")
    await _cancel(client, h, ret2)
    (ln,) = (await _lot(client, h, p))["lines"]
    assert (ln["pending_qty"], ln["returned_untagged_qty"]) == (3, 0)


async def test_remark_only_edit_keeps_the_version(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    ret = await _one(client, h, dealer, [untagged(p["items"][0]["id"], 1, "4")])
    out = await _amend(client, h, ret, remark="Sent with courier")
    assert (out["version"], out["remark"]) == (1, "Sent with courier")
    assert len(await _entries(ret["id"])) == 1
    nothing = await _amend(client, h, out, status=422)
    assert "Nothing to save" in nothing["message"]


async def test_receive_settles_the_note_and_then_blocks_changes(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    ret = await _one(client, h, dealer, [untagged(p["items"][0]["id"], 2, "10")], method="value")
    assert ret["due_value"] == "925.00"
    o = await _outstanding(client, h, dealer)
    (row,) = [r for r in o["rows"] if r["target"] == "purchase_return"]
    assert (row["ref"], row["purchase_return_id"], row["remaining_value"]) == (ret["return_no"], ret["id"], "-925.00")
    pay = await _save(client, h, dealer, [{"target": "purchase_return", "purchase_return_id": ret["id"],
                                           "value_by_money": "925"}], direction="pay", status=422)
    assert "Receive" in pay["message"]
    t = await _save(client, h, dealer, [{"target": "purchase_return", "purchase_return_id": ret["id"],
                                         "value_by_money": "400"}], direction="receive",
                    payments=[{"mode": "Cash", "amount": "400", "reference": ""}])
    assert t["current"]["allocations"][0]["ref"] == ret["return_no"]
    detail = (await client.get(f"{URL}/{ret['id']}", headers=h)).json()
    assert (detail["dealer_settled_value"], detail["settled_by"]) == ("400.00", [t["txn_no"]])
    blocked = await _cancel(client, h, detail, status=409)
    assert t["txn_no"] in blocked["message"]
    blocked = await _amend(client, h, detail, method="gross", status=409)
    assert t["txn_no"] in blocked["message"]
    ok = await _amend(client, h, detail, remark="Balance to be received next week")
    assert ok["remark"] == "Balance to be received next week"
    over = await _save(client, h, dealer, [{"target": "purchase_return", "purchase_return_id": ret["id"],
                                            "value_by_money": "600"}], direction="receive",
                       payments=[{"mode": "Cash", "amount": "600", "reference": ""}], status=422)
    assert over["code"] == "validation_error"
    o = await _outstanding(client, h, dealer)
    assert _reconciles(o)
    # Cancelling the Receive releases the note.
    r = await client.post(f"/api/dealer-transactions/{t['id']}/cancel", headers=h,
                          json={"version": t["version"], "reason": "Entered by mistake"})
    assert r.status_code == 200, r.text
    detail = (await client.get(f"{URL}/{ret['id']}", headers=h)).json()
    assert detail["dealer_settled_value"] == "0.00"
    await _cancel(client, h, detail)
    assert _reconciles(await _outstanding(client, h, dealer))



async def test_amending_the_receive_off_the_note_releases_it(client, admin_token):
    """While an active Receive settles the note, no item, money or metal change; once the
    Receive is amended to settle something else, the note can be edited and cancelled."""
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer, [gm_line(c, pcs=4)])
    line = p["items"][0]["id"]
    ra = await _one(client, h, dealer, [untagged(line, 2, "5")], method="value")
    rb = await _one(client, h, dealer, [untagged(line, 2, "5")], method="value")
    t = await _save(client, h, dealer, [{"target": "purchase_return", "purchase_return_id": ra["id"],
                                         "value_by_money": "100"}], direction="receive",
                    payments=[{"mode": "Cash", "amount": "100", "reference": ""}])
    for kw in ({"items": [untagged(line, 1, "2.5")]}, {"amount": "300", "amount_reason": "Agreed with dealer"},
               {"method": "gross"}):
        items = kw.pop("items", None)
        blocked = await _amend(client, h, ra, items, status=409, **kw)
        assert t["txn_no"] in blocked["message"], kw
    r = await client.put(f"/api/dealer-transactions/{t['id']}", headers=h, json={
        "version": 1, "reason": "Received against the other note", "remark": "",
        "allocations": [{"target": "purchase_return", "purchase_return_id": rb["id"], "value_by_money": "100"}],
        "payments": [{"mode": "Cash", "amount": "100", "reference": ""}]})
    assert r.status_code == 200, r.text
    assert (await _cancel(client, h, rb, status=409))["message"].count(t["txn_no"]) == 1
    ra = await _amend(client, h, ra, [untagged(line, 1, "2.5")])
    assert ra["version"] == 2
    await _cancel(client, h, ra)
    assert _reconciles(await _outstanding(client, h, dealer))

async def test_a_later_pay_on_the_purchase_does_not_block_reversing_the_return(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    ret = await _one(client, h, dealer, [untagged(p["items"][0]["id"], 1, "5")], method="pure")
    assert (ret["applied_metal"], ret["due_metal"]) == ("4.625", "0.000")
    # Pay what is left of the purchase (50.00 and 4.625 g), then cancel the return.
    await _save(client, h, dealer, [{"target": "purchase", "purchase_id": p["id"], "value_by_money": "50",
                                     "metal_by_metal": "4.625"}], direction="pay",
                payments=[{"mode": "Cash", "amount": "50", "reference": ""}],
                metals=[{"gross_wt": "4.630", "purity_pct": "99.9"}], rate="100")
    await _cancel(client, h, ret)
    o = await _outstanding(client, h, dealer)
    assert _reconciles(o)
    (row,) = [r for r in o["rows"] if r["target"] == "purchase"]
    assert (row["remaining_value"], row["remaining_metal"]) == ("0.00", "4.625")


# ------------------------------------------------------------------ purchase safeguards
async def test_purchase_with_returned_goods_cannot_be_cancelled_or_changed(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    ret = await _one(client, h, dealer, [untagged(p["items"][0]["id"], 1, "4")])
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Wrong dealer chosen"})
    assert r.status_code == 409 and ret["return_no"] in r.json()["message"]
    body = _resubmit(p, reason="Correct the rate per gram")
    body["items"][0]["rate_per_gram"] = "110"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 409 and "only its remark" in r.json()["message"]
    body = _resubmit(p, reason="Add a note to the line")
    body["items"][0]["remark"] = "Two pieces returned"
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    await _cancel(client, h, ret)
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Wrong dealer chosen"})
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ concurrency
async def test_two_returns_racing_for_one_piece_return_it_once(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    (a,) = await _tag_gm(client, h, p, ["5"])
    body = {"reason": "Damaged goods", "dealers": [block(dealer, [tagged(a)])]}
    rs = await asyncio.gather(*[client.post(URL, headers={**h, "Idempotency-Key": _key()}, json=body)
                                for _ in range(2)])
    assert sorted(r.status_code for r in rs) in ([201, 409], [201, 422]), [r.text for r in rs]
    assert len(await _entries(next(r for r in rs if r.status_code == 201).json()["returns"][0]["id"])) == 1


@pytest.mark.parametrize("rival", ["sale", "tagging", "amendment"])
async def test_a_return_racing_a_sale_tagging_or_purchase_amendment_stays_consistent(client, admin_token, rival):
    """Whichever request wins, the other is refused or works on what the first left: a piece is
    never both sold and returned, goods are never both tagged and returned, and a return never
    stands on purchase figures that an amendment changed under it."""
    from tests.test_sales import bill, customer, save, weight_pieces
    h, c, dealer = await _setup(client, admin_token)
    if rival == "sale":
        (a,) = await weight_pieces(client, h, c)
        dealer = (await client.get(f"{URL}/piece", headers=h, params={"tag": (await _stored(a)).tag_number})).json()["dealer_id"]
        cust = await customer(client, h)
        ret, other = await asyncio.gather(_return(client, h, [block(dealer, [tagged(a)])], status=None),
                                          save(client, h, bill(cust, [a])))
    else:
        p = await _purchase(client, h, c, dealer)
        line = p["items"][0]["id"]
        if rival == "tagging":
            ret, other = await asyncio.gather(
                _return(client, h, [block(dealer, [untagged(line, 2, "10")])], status=None),
                _tag(client, h, _body(p, [{"gross_wt": "5", "sale_mc": "10"}])))
        else:
            (a,) = await _tag_gm(client, h, p, ["5"])
            detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
            detail["items"][0]["rate_per_gram"] = "110"
            ret, other = await asyncio.gather(
                _return(client, h, [block(dealer, [tagged(a)], method="value")], status=None),
                _amend_purchase_raw(client, h, detail))
    ok = [r for r in (ret, other) if r.status_code in (200, 201)]
    assert len(ok) >= 1, (ret.text, other.text)
    if rival in ("sale", "tagging"):                       # exactly one may win
        assert len(ok) == 1, (ret.text, other.text)
        assert other.status_code in (200, 201, 409, 422, 503) and ret.status_code in (201, 409, 422, 503)
    if rival == "sale":
        status = (await _stored(a)).status
        assert status == ("returned" if ret.status_code == 201 else "sold")
    if rival == "tagging":
        (ln,) = (await _lot(client, h, p))["lines"]
        assert ln["tagged_qty"] + ln["returned_untagged_qty"] + ln["pending_qty"] == 2
    if rival == "amendment" and ret.status_code == 201 and other.status_code == 200:
        # Both worked only if the amendment came first: the return then carries the new rate.
        item = ret.json()["returns"][0]["items"][0]
        assert D(str(item["snapshot"]["rate_per_gram"])) == D("110")
        assert D(item["purchase_value"]) == (await _stored(a)).purchase_value


async def _amend_purchase_raw(client, h, detail):
    from tests.test_purchase_transaction_type import _resubmit as resubmit
    body = resubmit(detail)
    body["items"][0]["rate_per_gram"] = detail["items"][0]["rate_per_gram"]
    body["reason"] = "Rate corrected by the dealer"
    return await client.put(f"/api/purchases/{detail['id']}/amend", headers=h, json=body)


# ------------------------------------------------------------------ list, permissions, print
async def test_list_filters_and_totals_over_active_returns(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    p = await _purchase(client, h, c, dealer)
    (a,) = await _tag_gm(client, h, p, ["5"])
    r1 = await _one(client, h, dealer, [tagged(a)], method="gross")
    r2 = await _one(client, h, dealer, [untagged(p["items"][0]["id"], 1, "5")], method="value")
    await _cancel(client, h, r2)
    tag = (await _stored(a)).tag_number
    for params, ids in (({"dealer_id": dealer}, {r1["id"], r2["id"]}),
                        ({"dealer_id": dealer, "status": "cancelled"}, {r2["id"]}),
                        ({"tag_number": tag}, {r1["id"]}),
                        ({"receipt_no": p["receipt_no"]}, {r1["id"], r2["id"]}),
                        ({"dealer_id": dealer, "method": "value"}, {r2["id"]}),
                        ({"return_no": r1["return_no"]}, {r1["id"]})):
        out = (await client.get(URL, headers=h, params={"page_size": 200, **params})).json()
        assert {x["id"] for x in out["items"]} == ids, params
    out = (await client.get(URL, headers=h, params={"dealer_id": dealer})).json()
    assert (out["summary"]["count"], out["summary"]["gross_wt"], out["summary"]["settle_metal"]) == (1, "5.000", "5.000")
    assert out["items"][0]["receipt_nos"] == p["receipt_no"]


async def test_permissions_and_print_settings(client, admin_token):
    h, c, dealer = await _setup(client, admin_token)
    reader = await _user(client, h, ["purchase_return:read"])
    assert (await client.get(URL, headers=reader)).status_code == 200
    assert (await client.get("/api/print-settings/purchase_return", headers=reader)).status_code == 200
    r = await client.post(URL, headers={**reader, "Idempotency-Key": _key()},
                          json={"reason": "Damaged goods", "dealers": [block(dealer, [tagged(1)])]})
    assert r.status_code == 403
    clerk = await _user(client, h, ["sale:read"])
    assert (await client.get(URL, headers=clerk)).status_code == 403
    assert (await client.get("/api/print-settings/purchase_return", headers=clerk)).status_code == 403
    cur = (await client.get("/api/print-settings/purchase_return", headers=h)).json()
    assert cur["settings"]["general"]["title"] == "Purchase Return Note"
    assert {"settle_value", "settle_metal", "purchase_value"} <= {x["key"] for x in cur["catalogue"]}
    bad = await client.put("/api/print-settings/purchase_return", headers=h, json={
        "base_version": cur["version"], "settings": {**cur["settings"], "columns": [
            {"key": "settle_value", "heading": "Amount", "visible": False}]}})
    assert bad.status_code == 422
    new = {**cur["settings"], "general": {**cur["settings"]["general"], "paper_size": "A5"}}
    ok = await client.put("/api/print-settings/purchase_return", headers=h,
                          json={"base_version": cur["version"], "settings": new})
    # Owner 2026-12-24: A4 only (Tag Printing apart); an older "A5" is read and saved as A4.
    assert ok.status_code == 200 and ok.json()["settings"]["general"]["paper_size"] == "A4"
    # The sale invoice settings are separate.
    inv = (await client.get("/api/print-settings/sale_invoice", headers=h)).json()
    assert "title" not in inv["settings"]["general"]
    assert (await client.get("/api/print-settings/other", headers=h)).status_code == 404
