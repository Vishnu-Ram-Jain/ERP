"""DEF-01 — Non-Tag Entry validation (approved business rules).

Mandatory: Product Type, Category, Subcategory, Purity, Section, Gross Wt (> 0).
Net Wt = Gross - Less must stay between 0 and Gross Wt. Optional: Dealer, Product Label.
Every refusal is a 422 with ``details.field_errors`` and creates no inventory record.
"""
import pytest
from sqlalchemy import text

from app.core.database import engine
from tests._nontag import nontag_refs

pytestmark = pytest.mark.asyncio


def _h(t):
    return {"Authorization": f"Bearer {t}"}


async def _product_count() -> int:
    async with engine.connect() as conn:
        return (await conn.execute(text("SELECT COUNT(*) FROM products"))).scalar_one()


async def _valid(client, h, **over):
    return {**await nontag_refs(client, h), "name": "NT validation", "gross_wt": "4.5", "pcs": 1, **over}


async def _refused(client, h, body, field):
    before = await _product_count()
    r = await client.post("/api/inventory", headers=h, json=body)
    assert r.status_code == 422, r.text
    j = r.json()
    assert j["code"] == "validation_error" and field in j["details"]["field_errors"], j
    assert await _product_count() == before          # nothing created
    return j


@pytest.mark.parametrize("field", ["product_type_id", "category_id", "subcategory_id", "purity_id", "section_id"])
async def test_every_mandatory_reference_is_required(client, admin_token, field):
    h = _h(admin_token)
    body = await _valid(client, h)
    body.pop(field)
    j = await _refused(client, h, body, field)
    assert "is required" in j["details"]["field_errors"][field]


@pytest.mark.parametrize("gross", [None, "0", "0.000", "-1", "-0.001"])
async def test_gross_weight_is_required_and_positive(client, admin_token, gross):
    h = _h(admin_token)
    body = await _valid(client, h)
    if gross is None:
        body.pop("gross_wt")
    else:
        body["gross_wt"] = gross
    j = await _refused(client, h, body, "gross_wt")
    assert "greater than 0" in j["details"]["field_errors"]["gross_wt"]


@pytest.mark.parametrize("less, words", [("5", "more than Gross Wt"), ("-0.5", "negative")])
async def test_invalid_net_weight_is_refused(client, admin_token, less, words):
    h = _h(admin_token)
    j = await _refused(client, h, await _valid(client, h, gross_wt="4.5", less_wt=less), "less_wt")
    assert words in j["details"]["field_errors"]["less_wt"]


async def test_empty_request_reports_every_mandatory_field(client, admin_token):
    h = _h(admin_token)
    j = await _refused(client, h, {}, "gross_wt")
    assert set(j["details"]["field_errors"]) == {
        "product_type_id", "category_id", "subcategory_id", "purity_id", "section_id", "gross_wt",
        "sale_mc"}  # Sale MC required on a direct entry since Phase 3 (2026-12-09)


async def test_valid_entry_with_optional_fields_omitted(client, admin_token):
    h = _h(admin_token)
    body = await _valid(client, h, gross_wt="4.5", less_wt="0.5")
    assert "dealer_id" not in body and "product_label_id" not in body
    r = await client.post("/api/inventory", headers=h, json=body)
    assert r.status_code == 201, r.text
    a = r.json()
    assert (float(a["gross_wt"]), a["net_wt"], a["transaction_type"], a["receipt_number"]) == (4.5, "4.000", None, "")
    assert a["dealer"] is None and a["product_label"] is None


async def test_net_weight_equal_to_zero_is_allowed(client, admin_token):
    """Less Wt equal to Gross Wt keeps Net Wt at 0 — the limit of the existing rule."""
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json=await _valid(client, h, gross_wt="2", less_wt="2"))
    assert r.status_code == 201, r.text
    assert r.json()["net_wt"] == "0.000"


async def test_subcategory_must_belong_to_the_category(client, admin_token):
    h = _h(admin_token)
    base = await _valid(client, h)
    subs = (await client.get("/api/product-subcategories", headers=h)).json()
    other = next(s for s in subs if s.get("category") and s["category"]["id"] != base["category_id"])
    j = await _refused(client, h, {**base, "subcategory_id": other["id"]}, "subcategory_id")
    assert "does not belong" in j["details"]["field_errors"]["subcategory_id"]


async def test_receipt_number_is_still_refused_first(client, admin_token):
    h = _h(admin_token)
    r = await client.post("/api/inventory", headers=h, json=await _valid(client, h, receipt_number="M2627RMO0001"))
    assert r.status_code == 422 and "Purchase ID" in r.json()["message"]   # Phase 3 wording


async def test_users_without_inventory_create_still_get_403_not_validation(client, admin_token):
    from tests.test_tagging_hardening import _employee
    h = _h(admin_token)
    _uid, eh = await _employee(client, h, ["inventory:read"])
    r = await client.post("/api/inventory", headers=eh, json={})
    assert r.status_code == 403 and r.json()["code"] == "permission_denied"
