"""Editing inventory assets (ERP-DEV-033, owner 2026-12-09).

Supersedes "tagged inventory is read-only". An asset in stock is edited with a reason by a
user with inventory:update. Tag Number, Purchase ID, purchase line, Dealer, status and
creation details never change. A weight piece's Gross Wt stays within its purchase line
(zero tolerance, checked under the purchase lock). Calculated values follow the tagging /
Non-Tag Entry rules. The purchase, its payments and the dealer ledger never change. Every
edit is in the asset's Change History; a refused edit changes and records nothing.
"""
import asyncio
import uuid
from decimal import Decimal

import pytest

from app.modules.inventory import editing
from tests._nontag import nontag_refs
from tests.test_purchase_transaction_type import _ctx, _h, _resubmit, gm_line, piece_line
from tests.test_tagging_phase3 import _body, _make_historical, _posted, _second_class, _stored, _tag

pytestmark = pytest.mark.asyncio

REASON = "Correcting the tag details"


async def _edit(client, h, pid, **fields):
    fields.setdefault("reason", REASON)
    return await client.put(f"/api/inventory/{pid}", headers=h, json=fields)


async def _tag_one(client, h, c, gross="4", lines=None, **item):
    p = await _posted(client, h, c, lines or [gm_line(c, pcs=2, gross="10")])
    r = await _tag(client, h, _body(p, [{"gross_wt": gross, "mc": "10", "sale_mc": "12", **item}]))
    assert r.status_code == 201, r.text
    return p, r.json()["created"][0]


async def _receipt(client, h, p):
    return (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()


async def _history(client, h, pid):
    r = await client.get(f"/api/inventory/{pid}/history", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _user(client, h, codes):
    roles = (await client.get("/api/rbac/roles", headers=h)).json()
    emp = next(r for r in roles if r["name"] == "Employee")
    uname = f"ie{uuid.uuid4().hex[:8]}"
    r = await client.post("/api/rbac/users", headers=h, json={
        "username": uname, "password": "Passw0rd123", "full_name": "Edit Tester",
        "role_id": emp["id"], "permission_codes": codes})
    assert r.status_code == 201, r.text
    tok = (await client.post("/api/auth/login", data={"username": uname, "password": "Passw0rd123"})).json()
    return _h(tok["access_token"])


# --- an eligible weight piece ------------------------------------------------------------

async def test_a_weight_piece_is_edited_and_recalculated(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p, a = await _tag_one(client, h, c, gross="4")
    cat, sub, sec = await _second_class(client, h, c, "EDT")
    before = await _stored(a["id"])
    r = await _edit(client, h, a["id"], category_id=cat, subcategory_id=sub, section_id=sec,
                    gross_wt="5.5", sale_mc="30", sale_mc_type="/gm", sale_wastage="2",
                    sale_wastage_type="/gm", sale_price="150", name="Edited ring", huid="AB12CD")
    assert r.status_code == 200, r.text
    after = await _stored(a["id"])
    # The Tag Number never changes, even with a new Subcategory (its prefix stays).
    assert after.tag_number == before.tag_number == a["tag_number"]
    assert (after.category_id, after.subcategory_id, after.section_id) == (cat, sub, sec)
    # Recalculated with the tagging rules: net = gross, pure = net x 92.5 %, MC x net.
    assert (after.gross_wt, after.net_wt, after.avail_wt) == (Decimal("5.500"),) * 3
    assert after.pure_wt == Decimal("5.088")  # 5.5 x 0.925 = 5.0875 -> 5.088 (as tagging)
    # Purchase MC from the line (owner 2026-12-12): 50 flat on 10 g, shared by the new weight.
    assert (after.mc, after.mc_type, after.net_mc) == (Decimal("27.50"), "/pcs", Decimal("27.50"))
    assert (after.sale_mc, after.sale_mc_type, after.net_sale_mc) == (Decimal("30.00"), "/gm", Decimal("165.00"))
    assert (after.sale_wastage, after.sale_wastage_type) == (Decimal("2.000"), "/gm")
    # Total Amount of a weight piece = its Sale Rate (Sales Stage 2).
    assert (after.total_amount, after.sale_price) == (Decimal("150.00"), Decimal("150.00"))
    assert (after.name, after.huid, after.reason_for_edit) == ("Edited ring", "AB12CD", REASON)
    # The purchase line is not changed; its tagged weight follows the piece.
    st = await _receipt(client, h, p)
    assert st["lines"][0]["category_id"] == c["cat"] and st["tagged_g_wt"] == "5.500"
    assert r.json()["category"]["id"] == cat  # the detail shows the piece's own Category
    edit = [e for e in await _history(client, h, a["id"]) if e["action"] == "edit"][0]
    assert edit["after"]["category_id"].endswith(f"(#{cat})")  # shown by name, with its id


async def test_editing_never_touches_the_purchase_or_the_dealer_balance(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p, a = await _tag_one(client, h, c, gross="4")
    purchase_before = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    dealer_before = (await client.get(f"/api/dealers/{c['dealer']}", headers=h)).json()
    r = await _edit(client, h, a["id"], gross_wt="6", sale_mc="120", sale_price="500")
    assert r.status_code == 200, r.text
    purchase_after = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    dealer_after = (await client.get(f"/api/dealers/{c['dealer']}", headers=h)).json()
    for k in ("pay_amount", "bill_value", "total_with_tax", "settle_pure_wt", "status"):
        assert purchase_after[k] == purchase_before[k], k
    assert purchase_after["items"][0]["gross_wt"] == purchase_before["items"][0]["gross_wt"]
    assert purchase_after["items"][0]["mc_value"] == purchase_before["items"][0]["mc_value"]
    assert (dealer_after["balance_value"], dealer_after["balance_metal"]) == (
        dealer_before["balance_value"], dealer_before["balance_metal"])


# --- weight reconciliation ---------------------------------------------------------------

async def test_gross_weight_up_to_the_line_and_down_frees_weight(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p, a = await _tag_one(client, h, c, gross="4")
    other = await _tag(client, h, _body(p, [{"gross_wt": "3", "sale_mc": "5"}]))
    assert other.status_code == 201
    # Line 10.000 g; the other piece holds 3.000 g, so this one may go up to 7.000 g exactly.
    over = await _edit(client, h, a["id"], gross_wt="7.001")
    assert over.status_code == 409 and over.json()["code"] == "tag_weight_exceeded", over.text
    assert "Only 7.000 g is available" in over.json()["message"]
    assert (await _stored(a["id"])).gross_wt == Decimal("4.000")
    assert (await _edit(client, h, a["id"], gross_wt="7")).status_code == 200
    assert (await _receipt(client, h, p))["pending_g_wt"] == "0.000"
    # A decrease makes that weight available for tagging again.
    assert (await _edit(client, h, a["id"], gross_wt="2.5")).status_code == 200
    st = await _receipt(client, h, p)
    assert (st["tagged_g_wt"], st["pending_g_wt"], st["pending_qty"]) == ("5.500", "4.500", 0)


async def test_an_edit_and_a_tagging_cannot_together_exceed_the_line(client, admin_token, monkeypatch):
    """The edit (4 -> 9 g) holds the purchase lock; tagging 2 g more must wait and then see
    only 1 g left on the 10 g line."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p, a = await _tag_one(client, h, c, gross="4", lines=[gm_line(c, pcs=3, gross="10")])
    orig = editing.lock_row
    holding, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    async def gated(session, model, row_id, column="updated_by"):
        await orig(session, model, row_id, column)
        if not calls:
            calls.append("edit")
            holding.set()
            await release.wait()

    monkeypatch.setattr(editing, "lock_row", gated)
    e = asyncio.create_task(_edit(client, h, a["id"], gross_wt="9"))
    await asyncio.wait_for(holding.wait(), 10)
    t = asyncio.create_task(_tag(client, h, _body(p, [{"gross_wt": "2", "sale_mc": "5"}])))
    await asyncio.sleep(0.6)
    assert not t.done(), "tagging ran while the edit held the purchase lock"
    release.set()
    re_, rt = await asyncio.wait_for(asyncio.gather(e, t), 20)
    assert re_.status_code == 200, re_.text
    assert rt.status_code == 409 and rt.json()["code"] == "tag_weight_exceeded", rt.text
    st = await _receipt(client, h, p)
    assert (st["tagged_qty"], st["tagged_g_wt"]) == (1, "9.000")


# --- validation and locked fields --------------------------------------------------------

@pytest.mark.parametrize("reason", [None, "", "   ", "abcd"])
async def test_a_reason_is_required(client, admin_token, reason):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    body = {"name": "No reason"} if reason is None else {"name": "No reason", "reason": reason}
    r = await client.put(f"/api/inventory/{a['id']}", headers=h, json=body)
    assert r.status_code == 422 and "reason" in r.json()["details"]["field_errors"], r.text
    assert (await _stored(a["id"])).name != "No reason"


async def test_the_subcategory_must_belong_to_the_category(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    _cat, sub, _sec = await _second_class(client, h, c, "MIS")
    r = await _edit(client, h, a["id"], subcategory_id=sub)  # still the line's Category
    assert r.status_code == 422 and "does not belong" in r.json()["details"]["field_errors"]["subcategory_id"]


@pytest.mark.parametrize("field,value", [
    ("tag_number", "NEW-TAG"), ("receipt_number", "Y2627XXX999"), ("purchase_item_id", 999999),
    ("dealer_id", 999999), ("status", "voided"), ("inward_date", "2020-01-01"),
])
async def test_locked_fields_cannot_change(client, admin_token, field, value):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    before = await _stored(a["id"])
    r = await _edit(client, h, a["id"], name="Moved", **{field: value})
    assert r.status_code == 422 and field in r.json()["details"]["field_errors"], r.text
    after = await _stored(a["id"])
    assert (after.name, after.tag_number, after.purchase_item_id, after.dealer_id) == (
        before.name, before.tag_number, before.purchase_item_id, before.dealer_id)
    # Sending a locked field with its current value is harmless.
    same = await _edit(client, h, a["id"], name="Kept", tag_number=before.tag_number)
    assert same.status_code == 200, same.text


@pytest.mark.parametrize("field,value", [
    ("product_type_id", 999999), ("purchase_rate", "1"), ("pcs", 2), ("less_wt", "1"),
    ("net_mc", "1"), ("total_amount", "1"), ("purchase_order_number", "X"),
])
async def test_purchase_figures_of_a_tagged_piece_cannot_change(client, admin_token, field, value):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    r = await _edit(client, h, a["id"], **{field: value})
    assert r.status_code == 422 and field in r.json()["details"]["field_errors"], r.text


async def test_a_tagged_piece_has_separate_mc_types_and_needs_a_sale_mc(client, admin_token):
    """Owner 2026-12-12: the Purchase MC Type comes from the purchase line (locked); the Sale
    MC has its own Sale MC Type."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    assert (await _edit(client, h, a["id"], mc_type="/gm")).status_code == 422
    assert (await _edit(client, h, a["id"], sale_mc="0")).status_code == 422
    r = await _edit(client, h, a["id"], sale_mc_type="/pcs", sale_mc="55")
    assert r.status_code == 200, r.text
    s = await _stored(a["id"])
    assert (s.mc_type, s.net_mc, s.sale_mc_type, s.net_sale_mc) == ("/pcs", Decimal("20.00"), "/pcs", Decimal("55.00"))


async def test_a_piece_without_sale_mc_stays_viewable_and_needs_one_to_be_edited(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    await _make_historical(a["id"])
    assert (await client.get(f"/api/inventory/{a['id']}", headers=h)).status_code == 200
    r = await _edit(client, h, a["id"], name="Legacy ring")
    assert r.status_code == 422 and "sale_mc" in r.json()["details"]["field_errors"]
    assert (await _edit(client, h, a["id"], name="Legacy ring", sale_mc="9")).status_code == 200


async def test_nothing_changed_is_refused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c, gross="4")
    r = await _edit(client, h, a["id"], gross_wt="4.000", sale_mc="12")
    assert r.status_code == 422 and "Nothing to save" in r.json()["message"]


# --- Piece-Rate pieces and the Piece Rate amendment -------------------------------------

async def test_a_piece_rate_piece_edits_its_sale_piece_price_but_has_no_weight(client, admin_token):
    """Sales Stage 2: the Purchase Piece Price (Piece Rate) comes from the purchase and is
    read-only; the Sale Piece Price is edited (> 0)."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [piece_line(c, pcs=4, rate="250")])
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 1, "sale_price": "500"})
    pid = r.json()["created"][0]["id"]
    for field, value in (("gross_wt", "5"), ("sale_mc", "10"), ("purity_id", 1), ("mc", "3"),
                         ("pcs_rate", "300"), ("sale_price", "0")):
        bad = await _edit(client, h, pid, **{field: value})
        assert bad.status_code == 422 and field in bad.json()["details"]["field_errors"], bad.text
    ok = await _edit(client, h, pid, sale_price="650")
    assert ok.status_code == 200, ok.text
    s = await _stored(pid)
    assert (s.pcs_rate, s.total_amount, s.sale_price, s.purchase_value, s.gross_wt, s.net_mc) == (
        Decimal("250.00"), Decimal("250.00"), Decimal("650.00"), Decimal("250.00"),
        Decimal("0.000"), Decimal("0.00"))


async def test_a_piece_rate_amendment_rerates_pieces_still_on_the_old_rate(client, admin_token):
    """ERP-DEV-033 3d, with Sales Stage 2: the amendment re-rates the Purchase Piece Price
    and Purchase Value of the in-stock pieces, each with an audit entry (old -> new); the
    Sale Piece Price is never touched."""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, [piece_line(c, pcs=4, rate="250")])
    r = await _tag(client, h, {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "quantity": 2, "sale_price": "500"})
    first, second = [x["id"] for x in r.json()["created"]]
    assert (await _edit(client, h, first, sale_price="420")).status_code == 200
    body = _resubmit(p, reason="Dealer corrected the piece rate")
    body["items"][0]["piece_rate"] = "275"
    am = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert am.status_code == 200, am.text
    a, b = await _stored(first), await _stored(second)
    assert (a.pcs_rate, a.purchase_value, a.sale_price) == (Decimal("275.00"), Decimal("275.00"), Decimal("420.00"))
    assert (b.pcs_rate, b.purchase_value, b.sale_price) == (Decimal("275.00"), Decimal("275.00"), Decimal("500.00"))
    hist = await _history(client, h, second)
    rerate = [e for e in hist if e["action"] == "purchase_rate_amend"]
    assert rerate and (rerate[0]["before"]["pcs_rate"], rerate[0]["after"]["pcs_rate"]) == ("250.00", "275.00")
    cost = [e for e in hist if e["action"] == "purchase_value_amend"]
    assert cost and (cost[0]["before"]["purchase_value"], cost[0]["after"]["purchase_value"]) == ("250.00", "275.00")


# --- eligibility, permissions, history and rollback --------------------------------------

async def test_voided_and_reversed_assets_cannot_be_edited(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, voided = await _tag_one(client, h, c)
    assert (await client.delete(f"/api/inventory/{voided['id']}?reason=Tagged twice", headers=h)).status_code == 204
    r = await _edit(client, h, voided["id"], name="Back")
    assert r.status_code == 409 and "voided" in r.json()["message"]
    p2, reversed_ = await _tag_one(client, h, c)
    cancel = await client.post(f"/api/purchases/{p2['id']}/cancel", headers=h, json={"reason": "Wrong dealer bill"})
    assert cancel.status_code == 200, cancel.text
    r = await _edit(client, h, reversed_["id"], name="Back")
    assert r.status_code == 409 and "reversed" in r.json()["message"]


async def test_editing_needs_inventory_update(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c)
    reader = await _user(client, h, ["inventory:read"])
    assert (await _edit(client, reader, a["id"], name="Nope")).status_code == 403
    assert (await _history(client, reader, a["id"])) is not None  # history needs only read
    editor = await _user(client, h, ["inventory:read", "inventory:update"])
    assert (await _edit(client, editor, a["id"], name="Granted")).status_code == 200


async def test_every_edit_is_in_the_change_history(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c, gross="4")
    editor = await _user(client, h, ["inventory:read", "inventory:update"])
    assert (await _edit(client, editor, a["id"], gross_wt="5", name="Fixed")).status_code == 200
    edits = [e for e in await _history(client, h, a["id"]) if e["action"] == "edit"]
    assert len(edits) == 1
    e = edits[0]
    assert e["actor_name"] == "Edit Tester" and e["created_at"]
    assert e["before"]["tag"] == a["tag_number"]
    assert (e["before"]["gross_wt"], e["after"]["gross_wt"]) == ("4.000", "5.000")
    assert e["after"]["name"] == "Fixed" and e["after"]["reason"] == REASON
    # Recalculated from the line (50 flat on 10 g, shared by weight).
    assert e["before"]["net_mc"] == "20.00" and e["after"]["net_mc"] == "25.00"


async def test_a_refused_edit_changes_and_records_nothing(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _p, a = await _tag_one(client, h, c, gross="4")
    before = await _history(client, h, a["id"])
    # A valid change together with an invalid one: nothing is saved.
    r = await _edit(client, h, a["id"], name="Half saved", gross_wt="50")
    assert r.status_code == 409
    r = await _edit(client, h, a["id"], name="Half saved", category_id=999999)
    assert r.status_code == 422
    assert (await _stored(a["id"])).name != "Half saved"
    assert await _history(client, h, a["id"]) == before


# --- direct entries (Non-Tag Entry) -------------------------------------------------------

async def test_a_direct_entry_is_edited_with_the_non_tag_rules(client, admin_token):
    h = _h(admin_token)
    refs = await nontag_refs(client, h)
    a = (await client.post("/api/inventory", headers=h, json={
        **refs, "name": "Direct", "gross_wt": "10", "less_wt": "1", "mc_type": "/gm"})).json()
    bad = await _edit(client, h, a["id"], less_wt="11")
    assert bad.status_code == 422 and "less_wt" in bad.json()["details"]["field_errors"]
    r = await _edit(client, h, a["id"], less_wt="2", sale_mc="5", net_mc="77", total_amount="900", pcs=2)
    assert r.status_code == 200, r.text
    s = await _stored(a["id"])
    assert (s.net_wt, s.avail_wt, s.net_sale_mc) == (Decimal("8.000"), Decimal("8.000"), Decimal("40.00"))
    assert (s.net_mc, s.total_amount, s.pcs) == (Decimal("77.00"), Decimal("900.00"), 2)
    # A "%" Sale MC (its own type since 2026-12-12): the amount stays unknown before the sale.
    assert (await _edit(client, h, a["id"], sale_mc_type="%", sale_mc="12")).status_code == 200
    assert (await _stored(a["id"])).net_sale_mc == Decimal("0")


# --- specifications from the master data (owner 2026-12-29) --------------------------------

async def _spec(client, h, **kw):
    r = await client.post("/api/product-specifications", headers=h, json=kw)
    assert r.status_code == 201, r.text
    return r.json()


async def test_specifications_are_chosen_from_the_entries_that_fit_and_stay_on_the_piece(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    _, x = await _tag_one(client, h, c)
    piece = (await client.get(f"/api/inventory/{x['id']}", headers=h)).json()
    group = dict(product_type_id=piece["product_type"]["id"], category_id=c["cat"], subcategory_id=c["sub"])
    word = uuid.uuid4().hex[:6]
    size = await _spec(client, h, **group, name=f"Size {word}", value="5")
    await _spec(client, h, **{**group, "subcategory_id": None}, name=f"Category {word}", value="A")
    await _spec(client, h, product_type_id=group["product_type_id"], name=f"Type {word}", value="B")
    other_cat, other_sub, _ = await _second_class(client, h, c, "SPX")
    await _spec(client, h, **{**group, "category_id": other_cat, "subcategory_id": other_sub}, name=f"Other {word}", value="C")
    await _spec(client, h, **group, name=f"Old {word}", value="D", is_active=False)

    async def offered(who=h):
        r = await client.get("/api/product-specifications/options", headers=who, params=group)
        assert r.status_code == 200, r.text
        return {s["name"].split()[0] for s in r.json() if word in s["name"]}
    assert await offered() == await offered(await _user(client, h, ["inventory:read", "inventory:update"])) == {"Size", "Category", "Type"}
    want = [{"name": size["name"], "value": "5"}]
    r = await _edit(client, h, x["id"], specifications=want)
    assert r.status_code == 200 and r.json()["specifications"] == want, r.text
    for wrong in ({"name": f"Other {word}", "value": "C"}, {"name": f"Old {word}", "value": "D"}, {"name": size["name"], "value": "6"}):
        r = await _edit(client, h, x["id"], specifications=[*want, wrong])
        assert r.status_code == 422 and "Master Data" in r.json()["details"]["field_errors"]["specifications"], r.text
    # the entry changes or goes: the piece keeps what it has, also when something is added
    r = await client.put(f"/api/product-specifications/{size['id']}", headers=h, json={**group, "name": size["name"], "value": "9", "is_active": False})
    assert r.status_code == 200, r.text
    more = [*want, {"name": f"Type {word}", "value": "B"}]
    r = await _edit(client, h, x["id"], specifications=more, brand="Silvix")
    assert r.status_code == 200 and r.json()["specifications"] == more, r.text
    r = await _edit(client, h, x["id"], specifications=[more[1]])
    assert r.status_code == 200 and r.json()["specifications"] == [more[1]]
    assert (await _edit(client, h, x["id"], specifications=more)).status_code == 422             # taken off, it cannot come back
