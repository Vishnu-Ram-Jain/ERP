"""Regression tests for defects found in the QA / validation phase (2026-09-30).

Each test pins one verified bug so it can't silently come back.
"""
import asyncio
import uuid

import pytest

from app.modules.inventory.numbering import is_valid_tag_number
from tests._hsn import code_id
from tests._required import dealer_required
from tests._idem import tag_headers
from tests._nontag import nontag_refs
from tests._unique import uniq
from tests import _clock

pytestmark = pytest.mark.asyncio


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _ctx(client, h):
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    run = uniq(5).upper()
    cat_a = (await client.post("/api/product-categories", headers=h,
                               json={"name": f"RG A {run}", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()["id"]
    cat_b = (await client.post("/api/product-categories", headers=h,
                               json={"name": f"RG B {run}", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()["id"]
    sub_a = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"RG SubA {run}", "category_id": cat_a, "product_type_id": types["Silver"], "tag_prefix": "RGA"})).json()["id"]
    sub_b = (await client.post("/api/product-subcategories", headers=h, json={
        "name": f"RG SubB {run}", "category_id": cat_b, "product_type_id": types["Silver"], "tag_prefix": "RGB"})).json()["id"]
    dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    if not dealers:
        await client.post("/api/dealers", headers=h, json={
            "name": "RG Dealer", "short_code": "RGD" + run, "contact_number": "9000000009",
            **await dealer_required(client, h)})
        dealers = (await client.get("/api/dealers?page_size=5", headers=h)).json()["items"]
    sections = (await client.get("/api/product-sections", headers=h)).json()
    return dict(types=types, cat_a=cat_a, cat_b=cat_b, sub_a=sub_a, sub_b=sub_b,
                dealer=dealers[0]["id"], sections=[s["id"] for s in sections])


def _line(c, pcs=10, gross="100", purity="92.5", **kw):
    return {"category_id": c["cat_a"], "subcategory_id": c["sub_a"],
            "section_id": c["sections"][0] if c["sections"] else None, "pcs": pcs, "gross_wt": gross,
            "net_wt": "0", "purity": purity, "calc_type": "Touch in %", "touch_pct": purity,
            # A weight line needs a Rate/Grm to post (ERP-DEV-009).
            "rate_per_gram": "100", **kw}


def _payload(c, lines=None, **hdr):
    return {"invoice_no": f"RG-{uuid.uuid4().hex[:8]}", "dealer_id": c["dealer"], "product_type_id": c["types"]["Silver"],
            "received_type": "Direct Purchase", "txn_type": "Metal", "business_model": "Credit",
            "cr_days": 0, "credit_date": "2026-09-30", "transaction_date": "2026-09-30",
            "txn_adjust_type": "Pure Wt With Mc(Value)",
            "items": lines or [_line(c)], **hdr}


async def _posted(client, h, c, **kw):
    d = (await client.post("/api/purchases", headers=h, json=_payload(c, **kw))).json()
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _tag_body(p, items, **extra):
    return {"receipt_no": p["receipt_no"], "purchase_item_id": p["items"][0]["id"], "items": items, **extra}


async def test_tagging_classification_comes_from_purchase_line(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    purities = (await client.get("/api/metal-rates/purities", headers=h)).json()
    p70 = next(x["id"] for x in purities if x["label"] == "70" and x["product_type"]["id"] == c["types"]["Silver"])
    other_section = c["sections"][1] if len(c["sections"]) > 1 else None
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(
        p, [{"gross_wt": "5", "sale_mc": "10"}], category_id=c["cat_b"], subcategory_id=c["sub_b"],
        product_type_id=c["types"]["Silver Articles"], purity_id=p70, section_id=other_section))
    assert r.status_code == 201, r.text
    pid = r.json()["created"][0]["id"]
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.modules.inventory.models import Product
    async with AsyncSessionLocal() as s:  # the STORED row, not the overlaid view
        prod = (await s.execute(select(Product).where(Product.id == pid))).scalar_one()
        assert (prod.category_id, prod.subcategory_id) == (c["cat_a"], c["sub_a"])
        assert prod.product_type_id == c["types"]["Silver"]
        assert prod.section_id == (c["sections"][0] if c["sections"] else None)
        assert prod.purity_id != p70 and is_valid_tag_number(prod.tag_number)


async def test_tagging_rejects_line_purity_missing_from_master(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, lines=[_line(c, purity="33.3")])
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(p, [{"gross_wt": "5", "sale_mc": "10"}]))
    assert r.status_code == 422 and "Purity master" in r.json()["message"]


@pytest.mark.parametrize("item", [
    {"gross_wt": "0", "sale_mc": "10"}, {"gross_wt": "-2", "sale_mc": "10"}, {"gross_wt": "2", "mc_type": "flat", "sale_mc": "10"},
    {"gross_wt": "2", "wastage_type": "bad", "sale_mc": "10"}, {"gross_wt": "2", "hm_tax_pct": "150", "sale_mc": "10"},
    {"gross_wt": "2", "mc": "-1", "sale_mc": "10"},
])
async def test_tag_weight_details_validated_server_side(client, admin_token, item):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    r = await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(p, [{"gross_wt": "5", "sale_mc": "10"}, item]))
    assert r.status_code == 422, r.text
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] == 0  # whole batch rejected, nothing saved


async def test_concurrent_tagging_never_over_tags(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, lines=[_line(c, pcs=5, gross="50")])
    body = _tag_body(p, [{"gross_wt": "5", "sale_mc": "10"}, {"gross_wt": "5", "sale_mc": "10"}])
    rs = await asyncio.gather(*[client.post("/api/inventory/tag", headers=tag_headers(h), json=body) for _ in range(6)])
    codes = sorted(r.status_code for r in rs)
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert st["tagged_qty"] <= 5, codes
    assert set(codes) <= {201, 409}, codes
    assert st["tagged_qty"] == 2 * codes.count(201)


async def test_concurrent_posting_issues_unique_receipts(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    drafts = [(await client.post("/api/purchases", headers=h, json=_payload(c))).json() for _ in range(6)]
    rs = await asyncio.gather(*[client.post(f"/api/purchases/{d['id']}/post", headers=h) for d in drafts])
    assert [r.status_code for r in rs] == [200] * 6, [r.text for r in rs if r.status_code != 200]
    receipts = [r.json()["receipt_no"] for r in rs]
    assert len(set(receipts)) == 6


@pytest.mark.parametrize("over,needle", [
    ({"items": "purity"}, "Purity"), ({"credit_date": None}, "Credit Date")])
async def test_posting_requires_purity_and_credit_date(client, admin_token, over, needle):
    h = _h(admin_token)
    c = await _ctx(client, h)
    kw = {"lines": [_line(c, purity="0")]} if over.get("items") else {}
    body = _payload(c, **kw)
    if "credit_date" in over:
        body["credit_date"] = None
    d = (await client.post("/api/purchases", headers=h, json=body)).json()
    r = await client.post(f"/api/purchases/{d['id']}/post", headers=h)
    assert r.status_code == 422 and needle in r.json()["message"]


async def test_subcategory_must_belong_to_category(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=_payload(c, lines=[_line(c, subcategory_id=c["sub_b"])]))
    assert r.status_code == 422 and "does not belong" in r.json()["message"]


async def test_deleted_dealer_short_code_is_clean_conflict(client, admin_token):
    h = _h(admin_token)
    code = "DEL" + uniq(5).upper()
    body = {"name": "Gone", "short_code": code, "contact_number": "9000000010", **await dealer_required(client, h)}
    d = (await client.post("/api/dealers", headers=h, json=body)).json()
    assert (await client.delete(f"/api/dealers/{d['id']}", headers=h)).status_code == 204
    r = await client.post("/api/dealers", headers=h, json=body)
    assert r.status_code == 409 and "deleted dealer" in r.json()["message"]


# Address is optional since Phase 3 (item 6): test_customer_mobile.py::test_address_is_optional.
@pytest.mark.parametrize("field", ["name", "mobile"])  # pincode optional since 2026-12-22
async def test_customer_mandatory_fields_reject_blank(client, admin_token, field):
    h = _h(admin_token)
    body = {"name": "Blank Test", "mobile": "9000000011", "address": "X", "pincode": "500089", field: "   "}
    assert (await client.post("/api/customers", headers=h, json=body)).status_code == 422


@pytest.mark.parametrize("field", ["type_id", "metal_type_id", "enroll_date"])
async def test_dealer_mandatory_fields(client, admin_token, field):
    h = _h(admin_token)
    body = {"name": "M", "short_code": "MND" + uniq(4), "contact_number": "9",
            **await dealer_required(client, h)}
    body.pop(field)
    assert (await client.post("/api/dealers", headers=h, json=body)).status_code == 422


@pytest.mark.parametrize("path", ["/api/inventory", "/api/purchases", "/api/customers", "/api/dealers"])
async def test_list_paging_never_500(client, admin_token, path):
    h = _h(admin_token)
    assert (await client.get(f"{path}?page=2&page_size=50", headers=h)).status_code == 200
    # Page sizes go up to 2000 since ERP-DEV-015.
    assert (await client.get(f"{path}?page=1&page_size=2000", headers=h)).status_code == 200
    assert (await client.get(f"{path}?page=1&page_size=2001", headers=h)).status_code == 422


# --- UAT phase (2026-10-04): voided tags stay traceable, never stock, never reused ---

async def test_voided_tag_is_traceable_read_only_and_never_reused(client, admin_token):
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    created = (await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(
        p, [{"gross_wt": "5", "sale_mc": "10"}, {"gross_wt": "6", "sale_mc": "10"}]))).json()["created"]
    victim, keeper = created[0], created[1]
    tag = victim["tag_number"]

    r = await client.delete(f"/api/inventory/{victim['id']}?reason=Wrong piece weighed", headers=h)
    assert r.status_code == 204

    # Find the Asset still finds it, clearly VOIDED, with who/when/why.
    a = await client.get(f"/api/inventory/asset/{tag}", headers=h)
    assert a.status_code == 200, a.text
    a = a.json()
    assert a["status"] == "voided" and a["void_reason"] == "Wrong piece weighed"
    assert a["voided_by_name"] and a["voided_at"]
    assert a["purchase_item_id"] == p["items"][0]["id"] and a["receipt_number"] == p["receipt_no"]

    # Read-only and terminal: no edit, no image, no second void.
    assert (await client.put(f"/api/inventory/{victim['id']}", headers=h, json={})).status_code == 409
    assert (await client.patch(f"/api/inventory/{victim['id']}", headers=h, json={})).status_code == 409
    again = await client.delete(f"/api/inventory/{victim['id']}?reason=Second attempt", headers=h)
    assert again.status_code == 409 and "voided" in again.json()["message"]

    # Not stock: absent from the inventory list, and no longer counted as Tagged.
    rows = (await client.get(f"/api/inventory?search={tag}", headers=h)).json()["items"]
    assert rows == []
    st = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()
    assert (st["tagged_qty"], st["pending_qty"]) == (1, 9)

    # The Tag Number is never reused — neither by re-tagging nor by a direct entry.
    retag = (await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(
        p, [{"gross_wt": "5", "sale_mc": "10"}]))).json()["created"][0]
    assert retag["tag_number"] != tag
    # A direct entry cannot choose a Tag Number at all (the counter issues every number).
    dup = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Reuse", "gross_wt": "1", "tag_number": tag})
    assert dup.status_code == 422 and "tag_number" in dup.json()["details"]["field_errors"], dup.text
    fresh = await client.post("/api/inventory", headers=h, json={**await nontag_refs(client, h), "name": "Reuse", "gross_wt": "1"})
    assert fresh.status_code == 201 and fresh.json()["tag_number"] not in (tag, retag["tag_number"]), fresh.text
    kept = (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()
    assert (kept["id"], kept["tag_number"], kept["status"]) == (victim["id"], tag, "voided")

    # A voided piece does not block cancelling the purchase, and stays voided after it.
    r = await client.post(f"/api/purchases/{p['id']}/cancel", headers=h, json={"reason": "Dealer took goods back"})
    assert r.status_code == 200, r.text
    assert (await client.get(f"/api/inventory/asset/{tag}", headers=h)).json()["status"] == "voided"
    assert (await client.get(f"/api/inventory/asset/{keeper['tag_number']}", headers=h)).json()["status"] == "reversed"


async def test_api_timestamps_carry_a_utc_offset(client, admin_token):
    """SQLite returned naive UTC timestamps that went out without an offset, so the
    browser showed them as local time (IST displayed 5h30 behind)."""
    import datetime as dt

    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c)
    detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    for field in ("posted_at", "updated_at"):
        parsed = dt.datetime.fromisoformat(detail[field])
        assert parsed.utcoffset() == dt.timedelta(0), (field, detail[field])
        assert abs(_clock.now() - parsed) < dt.timedelta(minutes=5)
    piece = (await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(
        p, [{"gross_wt": "5", "sale_mc": "10"}]))).json()["created"][0]
    await client.delete(f"/api/inventory/{piece['id']}?reason=Offset check", headers=h)
    a = (await client.get(f"/api/inventory/asset/{piece['tag_number']}", headers=h)).json()
    assert dt.datetime.fromisoformat(a["voided_at"]).utcoffset() == dt.timedelta(0)


async def test_receipt_lines_expose_rate_units_for_piece_defaults(client, admin_token):
    """The tagging dialog seeds each piece from the purchase line; it needs each rate's
    unit, since a 'flat' MC is a lot total and must not become a per-gram MC.

    (Since Transaction Type, a line is priced EITHER by weight OR per piece, so the MC
    and the Piece Rate are exposed from a gm line and a Piece line respectively.)"""
    h = _h(admin_token)
    c = await _ctx(client, h)
    p = await _posted(client, h, c, lines=[
        _line(c, mc_value="1500", mc_units="flat"),
        _line(c, gross="0", purity="0", touch_pct="0", transaction_type="piece", rate_per_gram="0",
              piece_rate="40", piece_rate_units="flat"),
    ])
    lines = (await client.get(f"/api/inventory/receipt/{p['receipt_no']}", headers=h)).json()["lines"]
    assert (lines[0]["mc_units"], lines[0]["mc_value"]) == ("flat", "1500.00")
    assert (lines[1]["piece_rate_units"], lines[1]["piece_rate"]) == ("flat", "40.00")


async def test_tagged_piece_floor_follows_its_section(client, admin_token):
    """Floor was left blank on tagged pieces although the section sits on a floor."""
    from tests.test_purchase_lifecycle import _amend_body

    h = _h(admin_token)
    c = await _ctx(client, h)
    sections = {s["id"]: s for s in (await client.get("/api/product-sections", headers=h)).json()}
    floors = {f["label"]: f["id"] for f in (await client.get("/api/lookups/floor", headers=h)).json()}
    s_ground = await client.post("/api/product-sections", headers=h,
                                 json={"name": f"RG Ground {uniq(4)}", "floor_id": floors["Ground Floor"]})
    s_first = await client.post("/api/product-sections", headers=h,
                                json={"name": f"RG First {uniq(4)}", "floor_id": floors["First Floor"]})
    assert s_ground.status_code == 201 and s_first.status_code == 201, (s_ground.text, s_first.text)
    g, f = s_ground.json()["id"], s_first.json()["id"]
    assert g not in sections
    p = await _posted(client, h, c, lines=[_line(c, section_id=g)])
    piece = (await client.post("/api/inventory/tag", headers=tag_headers(h), json=_tag_body(
        p, [{"gross_wt": "5", "sale_mc": "10"}]))).json()["created"][0]
    a = (await client.get(f"/api/inventory/{piece['id']}", headers=h)).json()
    assert a["floor"]["id"] == floors["Ground Floor"] and a["section"]["id"] == g

    detail = (await client.get(f"/api/purchases/{p['id']}", headers=h)).json()
    body = _amend_body(detail, reason="Moved to first floor display")
    body["items"][0]["section_id"] = f
    r = await client.put(f"/api/purchases/{p['id']}/amend", headers=h, json=body)
    assert r.status_code == 200, r.text
    a = (await client.get(f"/api/inventory/{piece['id']}", headers=h)).json()
    assert a["section"]["id"] == f and a["floor"]["id"] == floors["First Floor"]


# --- UAT phase: account security ---------------------------------------------------

async def _staff_login(client, h, perms, name="UAT Staff"):
    from tests._required import employee_required

    run = uniq(6)
    branch = (await client.get("/api/branches", headers=h)).json()[0]["id"]
    emp = await client.post("/api/employees", headers=h, json={
        "name": f"{name} {run}", "contact_number": "9000000123", "branch_id": branch,
        "default_branch_id": branch, **await employee_required(client, h)})
    assert emp.status_code == 201, emp.text
    roles = {r["name"]: r["id"] for r in (await client.get("/api/rbac/roles", headers=h)).json()}
    u = await client.post("/api/rbac/users", headers=h, json={
        "username": f"u{run}", "password": "secret123", "role_id": roles["Employee"],
        "employee_id": emp.json()["id"], "permission_codes": perms})
    assert u.status_code == 201, u.text
    tok = (await client.post("/api/auth/login", data={"username": f"u{run}", "password": "secret123"})).json()
    refresh = dict(client.cookies)                              # the long token is only in the cookie of that login
    return dict(user_id=u.json()["id"], emp_id=emp.json()["id"], username=f"u{run}", roles=roles,
                access=tok["access_token"], refresh=refresh)


async def test_user_manager_cannot_escalate_to_admin(client, admin_token):
    h = _h(admin_token)
    um = await _staff_login(client, h, ["user:manage", "customer:read"])
    uh = _h(um["access"])
    r = await client.put(f"/api/rbac/users/{um['user_id']}", headers=uh, json={"role_id": um["roles"]["Admin"]})
    assert r.status_code == 403
    r = await client.put(f"/api/rbac/users/{um['user_id']}", headers=uh, json={"permission_codes": ["purchase:amend"]})
    assert r.status_code == 403 and "purchase:amend" in r.json()["message"]
    r = await client.post("/api/rbac/users", headers=uh, json={
        "username": f"x{uniq(6)}", "password": "secret123", "role_id": um["roles"]["Admin"]})
    assert r.status_code == 403
    # ...but can still create staff with permissions they hold
    r = await client.post("/api/rbac/users", headers=uh, json={
        "username": f"y{uniq(6)}", "password": "secret123", "role_id": um["roles"]["Employee"],
        "permission_codes": ["customer:read"]})
    assert r.status_code == 201, r.text
    me = (await client.get("/api/auth/me", headers=uh)).json()
    assert me["is_superuser"] is False


async def test_admin_cannot_lock_themselves_out(client, admin_token):
    h = _h(admin_token)
    me = (await client.get("/api/auth/me", headers=h)).json()
    r = await client.put(f"/api/rbac/users/{me['id']}", headers=h, json={"is_active": False})
    assert r.status_code == 422
    roles = {x["name"]: x["id"] for x in (await client.get("/api/rbac/roles", headers=h)).json()}
    r = await client.put(f"/api/rbac/users/{me['id']}", headers=h, json={"role_id": roles["Employee"]})
    assert r.status_code == 422
    assert (await client.get("/api/auth/me", headers=h)).status_code == 200


async def test_deactivating_employee_blocks_their_login(client, admin_token):
    h = _h(admin_token)
    s = await _staff_login(client, h, ["customer:read"])
    assert (await client.get("/api/customers", headers=_h(s["access"]))).status_code == 200
    await client.patch(f"/api/employees/{s['emp_id']}/active", headers=h, json={"is_active": False})
    assert (await client.get("/api/customers", headers=_h(s["access"]))).status_code == 401
    client.cookies.update(s["refresh"])
    assert (await client.post("/api/auth/refresh")).status_code == 401
    r = await client.post("/api/auth/login", data={"username": s["username"], "password": "secret123"})
    assert r.status_code == 403
    await client.patch(f"/api/employees/{s['emp_id']}/active", headers=h, json={"is_active": True})
    r = await client.post("/api/auth/login", data={"username": s["username"], "password": "secret123"})
    assert r.status_code == 200


async def test_customer_referral_numbers_cannot_be_negative(client, admin_token):
    """The form blocks negatives (min 0) but the API accepted them."""
    h = _h(admin_token)
    base = {"name": "Neg Ref", "mobile": "9000077777", "address": "Manikonda", "pincode": "500089"}
    for field, val in (("referral_count", -1), ("referral_points", "-5"), ("referral_value", "-0.01")):
        r = await client.post("/api/customers", headers=h, json={**base, field: val})
        assert r.status_code == 422, (field, r.text)
    ok = await client.post("/api/customers", headers=h, json={**base, "referral_count": 2, "referral_points": "10"})
    assert ok.status_code == 201
