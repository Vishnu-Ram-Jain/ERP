"""Received Metal Details: Category, Subcategory and Section are required on every line to
post or amend a purchase (lifecycle.line_classification_problems).

A draft may be saved incomplete. The Subcategory must belong to the Category. The only
exception is a historical tagged line: its Category and Subcategory are locked once pieces are
tagged, so a missing one that can never be filled is not reported. Section is never locked and
is always required. Nothing here changes a calculation, the ledger or inventory.
"""

import pytest
from sqlalchemy import text

from app.core.database import AsyncSessionLocal, engine
from tests._hsn import code_id
from tests._unique import uniq
from tests.test_purchase_lifecycle import _SUBCATEGORY, _amend_body, _h, _line, _payload, _posted, _refs, _tag
from tests.test_purchase_terminal_state import _snapshot

pytestmark = pytest.mark.asyncio

MASTER_HINT = "has no subcategories: add one under Products > Master Data > Subcategory"


async def _ctx(client, h):
    """Two categories with their own subcategory, a section, and two complete lines."""
    _, _, cats, sections = await _refs(client, h)
    with_sub = [c["id"] for c in cats if c["id"] in _SUBCATEGORY]
    assert len(with_sub) >= 2, "the seed must provide two categories that have a subcategory"
    cat_a, cat_b = with_sub[:2]
    return cat_a, cat_b, sections[0]["id"]


async def _draft(client, h, lines):
    r = await client.post("/api/purchases", headers=h, json=await _payload(client, h, lines))
    assert r.status_code == 201, r.text
    return r.json()


async def _post(client, h, pid):
    return await client.post(f"/api/purchases/{pid}/post", headers=h)


async def _amend(client, h, posted, body):
    return await client.put(f"/api/purchases/{posted['id']}/amend", headers=h, json=body)


async def _set_line(item_id: int, **cols):
    """Simulate a line stored before the rule (direct SQL, as historical data would be)."""
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    async with engine.begin() as conn:
        await conn.execute(text(f"UPDATE purchase_items SET {sets} WHERE id = :i"), {**cols, "i": item_id})


async def _detail(client, h, pid):
    return (await client.get(f"/api/purchases/{pid}", headers=h)).json()


# ------------------------------------------------------------------ drafts and posting
async def test_incomplete_lines_save_as_a_draft_but_cannot_be_posted(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    draft = await _draft(client, h, [
        _line(cat_a, section),                                                   # complete
        _line(None, None, subcategory_id=None),                                  # nothing chosen
        _line(cat_a, None),                                                      # Section missing
    ])
    assert draft["status"] == "draft"
    r = await _post(client, h, draft["id"])
    assert r.status_code == 422, r.text
    msg = r.json()["message"]
    assert msg.startswith("Cannot post this purchase:")
    for needle in ("Line 2: Category is required", "Line 2: Subcategory is required",
                   "Line 2: Section is required", "Line 3: Section is required"):
        assert needle in msg
    assert "Line 1:" not in msg and "Line 3: Category" not in msg and "Line 3: Subcategory" not in msg
    after = await _detail(client, h, draft["id"])
    assert after["status"] == "draft" and after["receipt_no"] is None


@pytest.mark.parametrize("field,label", [
    ("category_id", "Category"), ("subcategory_id", "Subcategory"), ("section_id", "Section")])
async def test_each_field_is_required_and_filling_it_allows_posting(client, admin_token, field, label):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    second = _line(cat_a, section, **{field: None})
    if field == "category_id":
        second["subcategory_id"] = None  # a Subcategory needs its Category
    draft = await _draft(client, h, [_line(cat_a, section), second])
    r = await _post(client, h, draft["id"])
    assert r.status_code == 422 and f"Line 2: {label} is required" in r.json()["message"], r.text
    # Fill it in and save the draft again: now it posts.
    payload = await _payload(client, h, [_line(cat_a, section), _line(cat_a, section)])
    payload["invoice_no"] = draft["invoice_no"]
    payload["items"] = [{**p, "id": it["id"]} for p, it in zip(payload["items"], draft["items"])]
    u = await client.put(f"/api/purchases/{draft['id']}", headers=h, json=payload)
    assert u.status_code == 200, u.text
    r = await _post(client, h, draft["id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "posted" and r.json()["receipt_no"]


async def test_direct_api_post_is_refused_the_same_way(client, admin_token):
    h = _h(admin_token)
    _, _, section = await _ctx(client, h)
    draft = await _draft(client, h, [_line(None, section, subcategory_id=None)])
    r = await _post(client, h, draft["id"])
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    assert "Line 1: Category is required" in r.json()["message"]
    assert "Line 1: Subcategory is required" in r.json()["message"]


async def test_category_without_subcategories_points_to_the_master_and_creates_nothing(client, admin_token):
    h = _h(admin_token)
    types = {t["name"]: t["id"] for t in (await client.get("/api/product-types", headers=h)).json()}
    lonely = (await client.post("/api/product-categories", headers=h, json={
        "name": f"NO SUB {uniq(6).upper()}", "product_type_id": types["Silver"], "hsn_id": await code_id(client, h)})).json()
    subs_before = (await client.get("/api/product-subcategories", headers=h)).json()
    assert not any(s.get("category") is None for s in subs_before), "a free subcategory would fit every Category"
    _, _, section = await _ctx(client, h)
    draft = await _draft(client, h, [_line(lonely["id"], section, subcategory_id=None)])
    r = await _post(client, h, draft["id"])
    assert r.status_code == 422, r.text
    assert (f"Line 1: Subcategory is required (Category '{lonely['name']}' {MASTER_HINT})"
            in r.json()["message"])
    # No master data is created automatically.
    assert (await client.get("/api/product-subcategories", headers=h)).json() == subs_before


# ------------------------------------------------------------------ Category / Subcategory relationship
async def test_a_subcategory_of_another_category_is_refused_on_save(client, admin_token):
    h = _h(admin_token)
    cat_a, cat_b, section = await _ctx(client, h)
    r = await client.post("/api/purchases", headers=h, json=await _payload(client, h, [
        _line(cat_a, section), _line(cat_b, section, subcategory_id=_SUBCATEGORY[cat_a])]))
    assert r.status_code == 422 and "does not belong to the selected Category" in r.json()["message"], r.text


async def test_a_mismatched_pair_stored_on_a_draft_cannot_be_posted(client, admin_token):
    h = _h(admin_token)
    cat_a, cat_b, section = await _ctx(client, h)
    draft = await _draft(client, h, [_line(cat_a, section), _line(cat_a, section)])
    await _set_line(draft["items"][1]["id"], subcategory_id=_SUBCATEGORY[cat_b])  # e.g. master data moved
    r = await _post(client, h, draft["id"])
    assert r.status_code == 422, r.text
    assert "Line 2: Subcategory '" in r.json()["message"]
    assert "does not belong to the selected Category" in r.json()["message"]


# ------------------------------------------------------------------ amendments
@pytest.mark.parametrize("field,label", [("subcategory_id", "Subcategory"), ("section_id", "Section")])
async def test_amendment_cannot_clear_a_required_field(client, admin_token, field, label):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section), _line(cat_a, section)]))
    before = await _snapshot(posted["id"])
    body = _amend_body(posted)
    body["items"][1][field] = None
    r = await _amend(client, h, posted, body)
    assert r.status_code == 422, r.text
    assert r.json()["message"].startswith("Cannot amend this purchase:")
    assert f"Line 2: {label} is required" in r.json()["message"]
    assert await _snapshot(posted["id"]) == before  # nothing changed, nothing logged


async def test_a_new_line_added_by_an_amendment_must_be_complete(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section)]))
    body = _amend_body(posted)
    body["items"].append(_line(cat_a, None, pcs=2, gross="20"))
    r = await _amend(client, h, posted, body)
    assert r.status_code == 422 and "Line 2: Section is required" in r.json()["message"], r.text
    body["items"][-1]["section_id"] = section
    r = await _amend(client, h, posted, body)
    assert r.status_code == 200, r.text
    assert len(r.json()["items"]) == 2


async def test_an_old_untagged_line_missing_a_field_must_be_completed_to_amend(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section), _line(cat_a, section)]))
    await _set_line(posted["items"][1]["id"], subcategory_id=None)  # posted before the rule
    detail = await _detail(client, h, posted["id"])
    body = _amend_body(detail, remark="Unrelated correction")
    r = await _amend(client, h, detail, body)
    assert r.status_code == 422 and "Line 2: Subcategory is required" in r.json()["message"], r.text
    body["items"][1]["subcategory_id"] = _SUBCATEGORY[cat_a]  # editable: it can be fixed
    r = await _amend(client, h, detail, body)
    assert r.status_code == 200, r.text


# ------------------------------------------------------------------ historical tagged lines
async def test_historical_tagged_line_missing_a_locked_field_can_still_be_amended(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section), _line(cat_a, section)]))
    await _tag(client, h, posted, 0, 1)
    # Line 1 was posted before the rule without a Subcategory (and Category), then tagged.
    await _set_line(posted["items"][0]["id"], category_id=None, subcategory_id=None)
    detail = await _detail(client, h, posted["id"])
    assert detail["items"][0]["locked_fields"] == ["category_id", "subcategory_id", "transaction_type"]
    r = await _amend(client, h, detail, _amend_body(detail, remark="Unrelated correction"))
    assert r.status_code == 200, r.text
    after = r.json()["items"][0]
    assert after["category"] is None and after["subcategory"] is None  # kept exactly as recorded


async def test_historical_tagged_line_still_needs_its_section(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section)]))
    await _tag(client, h, posted, 0, 1)
    await _set_line(posted["items"][0]["id"], subcategory_id=None, section_id=None)
    detail = await _detail(client, h, posted["id"])
    body = _amend_body(detail, remark="Unrelated correction")
    r = await _amend(client, h, detail, body)
    assert r.status_code == 422, r.text
    msg = r.json()["message"]
    assert "Line 1: Section is required" in msg and "Subcategory is required" not in msg
    body["items"][0]["section_id"] = section  # Section is never locked: it can be filled
    r = await _amend(client, h, detail, body)
    assert r.status_code == 200, r.text


async def test_the_exception_never_covers_a_change_to_a_locked_field(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section)]))
    await _tag(client, h, posted, 0, 1)
    await _set_line(posted["items"][0]["id"], subcategory_id=None)
    detail = await _detail(client, h, posted["id"])
    body = _amend_body(detail)
    body["items"][0]["subcategory_id"] = _SUBCATEGORY[cat_a]  # still locked: no change allowed
    r = await _amend(client, h, detail, body)
    assert r.status_code == 409 and "Subcategory cannot change" in r.json()["message"], r.text


async def test_historical_tagged_mismatched_pair_does_not_block_an_amendment(client, admin_token):
    h = _h(admin_token)
    cat_a, cat_b, section = await _ctx(client, h)
    posted = await _posted(client, h, await _payload(client, h, [_line(cat_a, section), _line(cat_a, section)]))
    await _tag(client, h, posted, 0, 1)
    await _set_line(posted["items"][0]["id"], subcategory_id=_SUBCATEGORY[cat_b])  # locked, cannot be fixed
    detail = await _detail(client, h, posted["id"])
    r = await _amend(client, h, detail, _amend_body(detail, remark="Unrelated correction"))
    assert r.status_code == 200, r.text
    # The same mismatch on the untagged (editable) line is refused.
    await _set_line(posted["items"][1]["id"], subcategory_id=_SUBCATEGORY[cat_b])
    detail = await _detail(client, h, posted["id"])
    r = await _amend(client, h, detail, _amend_body(detail, remark="Another correction"))
    assert r.status_code == 422 and "Line 2: Subcategory '" in r.json()["message"], r.text


async def test_the_rule_changes_no_figures_or_ledger(client, admin_token):
    h = _h(admin_token)
    cat_a, _, section = await _ctx(client, h)
    draft = await _draft(client, h, [_line(cat_a, section), _line(cat_a, None)])
    refused = await _post(client, h, draft["id"])
    assert refused.status_code == 422
    async with AsyncSessionLocal() as s:
        entries = (await s.execute(text(
            "SELECT COUNT(*) FROM dealer_ledger_entries WHERE source_type = 'purchase' AND source_id = :i"),
            {"i": draft["id"]})).scalar_one()
    assert entries == 0
    same = await _detail(client, h, draft["id"])
    for k in ("total_cost_value", "total_with_tax", "pay_amount", "settle_pure_wt"):
        assert same[k] == draft[k]
