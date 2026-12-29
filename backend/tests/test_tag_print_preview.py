"""Tag Printing P4a: MRP = the item's Sale Rate, the read-only item preview, and history snapshots.

Owner decisions of 2026-12-17 (superseding Design v5 D1): MRP prints ``products.sale_price`` as
stored, formatted only (``₹``, Indian grouping, two decimals); ``0.00`` prints as ``₹0.00`` (the
billing workflow's "priced at sale" reading of zero does not apply to labels); only NULL ("Not Set")
suppresses it. The preview needs BOTH ``tag_print_settings:manage`` and ``inventory:read`` and
records nothing. The test database is shared by the session, so each test saves its own
configuration first.
"""
import copy
from decimal import Decimal

import pytest

from app.modules.tag_print import labels
from tests._unique import uniq
from tests.test_purchase_transaction_type import _ctx, _h
from tests.test_sales import bill, customer, piece_piece, saved
from tests.test_tag_print_requests import (
    ALL, LOG, PRINT, REPRINT, URL, _configure, _counts, _key, _log_rows, _nontag, _ok, _post, _post_test,
    _product, _snapshot, _sql, _weight,
)
from tests.test_tagging_hardening import _employee
from tests._tag_physical import synthetic_metrics

pytestmark = pytest.mark.asyncio

D = Decimal
MANAGE, INV_READ = "tag_print_settings:manage", "inventory:read"
PREVIEW_KEYS = {"product_id", "tag_number", "status", "printable", "reason", "config_version", "fields", "label"}


@pytest.fixture(autouse=True)
def _synthetic_font_metrics():
    """P5: SYNTHETIC font metrics (not a real font) so the content-fit gate can run."""
    with synthetic_metrics():
        yield


def _preview(client, h, **params):
    return client.get(f"{URL}/preview", headers=h, params=params)


async def _edit_sale_rate(client, h, pid, value: str):
    r = await client.put(f"/api/inventory/{pid}", headers=h,
                         json={"sale_price": value, "reason": "Correcting the Sale Rate"})
    assert r.status_code == 200, r.text


# ================================================================== permissions
async def test_preview_needs_both_permissions(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h)
    [w] = await _weight(client, h)
    assert (await _preview(client, {}, product_id=w)).status_code == 401
    for perms, missing in (([MANAGE], [INV_READ]), ([INV_READ], [MANAGE]), ([PRINT, REPRINT, LOG], [MANAGE, INV_READ]),
                           (["print_settings:manage", "inventory:update"], [MANAGE, INV_READ])):
        _uid, eh = await _employee(client, h, perms)
        r = await _preview(client, eh, product_id=w)
        assert r.status_code == 403, (perms, r.text)
        assert r.json()["code"] == "permission_denied" and r.json()["details"]["missing_permissions"] == missing
        assert str(w) not in r.text and "fields" not in r.json()                 # nothing disclosed
    _uid, both = await _employee(client, h, [MANAGE, INV_READ])
    assert (await _preview(client, both, product_id=w)).status_code == 200
    assert (await _preview(client, h, product_id=w)).status_code == 200            # admin (*)


# ================================================================== contract and lookups
async def test_preview_by_product_id_and_by_tag_number(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h, sale_price=D("10.00"))
    p = await _product(w)
    assert len(p.tag_number) == 8 and p.tag_number.isdigit()                       # a new (P1) Tag Number
    by_id = await _ok(await _preview(client, h, product_id=w), 200)
    assert set(by_id) == PREVIEW_KEYS
    assert (by_id["product_id"], by_id["tag_number"], by_id["status"], by_id["printable"], by_id["reason"],
            by_id["config_version"]) == (w, p.tag_number, "in_stock", True, None, version)
    assert list(by_id["fields"]) == ALL                                            # every field, catalogue order
    assert by_id["fields"]["mrp"] == {"value": "₹10.00", "reason": None}
    assert by_id["fields"]["qr_code"] == by_id["fields"]["tag_number"] == {"value": p.tag_number, "reason": None}
    assert by_id["fields"]["shop_code"] == {"value": "SMJ", "reason": None}
    assert by_id["fields"]["huid"] == {"value": None, "reason": "missing"}
    for tag in (p.tag_number, f"  {p.tag_number} "):                               # the exact lookup's own rules
        assert await _ok(await _preview(client, h, tag_number=tag), 200) == by_id


@pytest.mark.parametrize("legacy", ["SILV-925-{n}", "ITM-PC-{n}", "old manual tag {n}"])
async def test_preview_by_historical_tag_number(client, admin_token, legacy):
    h = _h(admin_token)
    await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h)
    import uuid
    tag = legacy.format(n=f"{uuid.uuid4().int % 10**6:06d}")
    await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=tag, i=w)
    body = await _ok(await _preview(client, h, tag_number=tag.lower()), 200)
    assert body["product_id"] == w and body["tag_number"] == tag
    assert body["fields"]["qr_code"]["value"] == tag and body["label"]["values"]["qr_code"] == tag


async def test_preview_parameter_rules_and_missing_items(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h)
    [w] = await _weight(client, h)
    tag = (await _product(w)).tag_number
    for params in ({}, {"product_id": w, "tag_number": tag}, {"tag_number": "   "}, {"tag_number": ""},
                   {"product_id": w, "tag_number": ""}):
        r = await _preview(client, h, **params)
        assert r.status_code == 422, (params, r.text)
        assert r.json()["details"]["field_errors"]["tag_number"] == "Give exactly one of product_id or tag_number."
    for bad in (0, -3, "abc"):
        assert (await _preview(client, h, product_id=bad)).status_code == 422
    r = await _preview(client, h, product_id=99999999)
    assert r.status_code == 404 and r.json()["message"] == "Inventory item 99999999 does not exist."
    r = await _preview(client, h, tag_number="NO-SUCH-TAG-42")
    assert r.status_code == 404 and "NO-SUCH-TAG-42" in r.json()["message"]


async def test_preview_of_sold_voided_and_reversed_items_is_read_only_and_not_printable(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h, enable=ALL)
    sold, voided, reversed_ = await _weight(client, h, 3, sale_price=D("75.50"))
    await saved(client, h, bill(await customer(client, h), [sold]))
    assert (await client.delete(f"/api/inventory/{voided}?reason=Entered by mistake", headers=h)).status_code == 204
    # Only the preview's display of a reversed item is tested here (the status a purchase cancellation sets).
    await _sql("UPDATE products SET status = 'reversed' WHERE id = :i", i=reversed_)
    for pid, status, why in ((sold, "sold", "has been sold"), (voided, "voided", "was voided"),
                             (reversed_, "reversed", "purchase was cancelled")):
        tag = (await _product(pid)).tag_number
        for params in ({"product_id": pid}, {"tag_number": tag}):
            body = await _ok(await _preview(client, h, **params), 200)
            assert (body["status"], body["printable"]) == (status, False) and why in body["reason"]
            assert body["fields"]["mrp"] == {"value": "₹75.50", "reason": None}   # values shown for inspection
            assert body["label"]["values"]["mrp"] == "₹75.50"
        r = await _post(client, h, [pid], (await _ok(await _preview(client, h, product_id=pid), 200))["config_version"])
        assert r.status_code == 422 and r.json()["code"] == "labels_not_printable"   # printing still refused


# ------------------------------------------------------------------ Tag Number lookup, deleted items included
async def _soft_delete(pid):
    """An item deleted without being voided (older data; no current workflow does this to a tagged item)."""
    await _sql("UPDATE products SET is_deleted = :d, deleted_at = CURRENT_TIMESTAMP WHERE id = :i", d=True, i=pid)


async def _make(client, h, state: str, sale_rate, tag: str | None):
    [pid] = await _weight(client, h)
    await _sql("UPDATE products SET sale_price = :v WHERE id = :i", v=sale_rate, i=pid)
    if tag is not None:
        await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=tag, i=pid)
    if state == "voided":
        assert (await client.delete(f"/api/inventory/{pid}?reason=Entered by mistake", headers=h)).status_code == 204
    elif state == "deleted":
        await _soft_delete(pid)
    p = await _product(pid)
    return pid, p.tag_number


_STATES = {"live": ("in_stock", True, None), "voided": ("voided", False, "was voided"),
           "deleted": ("deleted", False, "has been deleted")}
_RATES = {"zero": ("0.00", {"value": "₹0.00", "reason": None}),
          "positive": ("1234567.50", {"value": "₹12,34,567.50", "reason": None}),
          "null": (None, {"value": None, "reason": "not_set"})}


@pytest.mark.parametrize("fmt", ["new", "historical"])
@pytest.mark.parametrize("rate", list(_RATES))
@pytest.mark.parametrize("state", list(_STATES))
async def test_preview_by_tag_number_finds_live_voided_and_soft_deleted_items(client, admin_token, state, rate, fmt):
    h = _h(admin_token)
    await _configure(client, h, enable=ALL)
    import uuid
    legacy = None if fmt == "new" else f"SILV-925-{state[:3].upper()}{uuid.uuid4().int % 10**6:06d}"
    value, mrp = _RATES[rate]
    pid, tag = await _make(client, h, state, value, legacy)
    if fmt == "new":
        assert len(tag) == 8 and tag.isdigit()
    status, printable, why = _STATES[state]
    for typed in (tag, tag.lower(), f"  {tag}  "):                                 # the exact-match rule
        body = await _ok(await _preview(client, h, tag_number=typed), 200)
        assert (body["product_id"], body["tag_number"], body["status"], body["printable"]) == (pid, tag, status, printable)
        assert (body["reason"] is None) if printable else (why in body["reason"])
        assert body["fields"]["mrp"] == mrp
        assert body["fields"]["qr_code"]["value"] == body["fields"]["tag_number"]["value"] == tag
        assert body["label"]["values"].get("mrp") == mrp["value"]
        assert body["label"]["suppressed"].get("mrp") == mrp["reason"]
        assert await _ok(await _preview(client, h, product_id=pid), 200) == body     # same item either way


async def test_soft_deleted_items_stay_hidden_from_find_the_asset_and_cannot_be_printed(client, admin_token):
    """The preview's wider lookup changes no other lookup."""
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    pid, tag = await _make(client, h, "deleted", "10.00", None)
    vid, vtag = await _make(client, h, "voided", "10.00", None)
    assert (await _ok(await _preview(client, h, tag_number=tag), 200))["status"] == "deleted"
    assert (await client.get(f"/api/inventory/asset/{tag}", headers=h)).status_code == 404        # unchanged
    assert (await client.get(f"/api/inventory/asset/{vtag}", headers=h)).status_code == 200       # unchanged
    assert (await client.get(f"{URL}/candidates", headers=h, params={"tag_number": tag})).status_code == 404
    r = await _post(client, h, [pid], version)
    assert r.status_code == 422 and r.json()["code"] == "labels_not_printable"
    assert "has been deleted" in r.json()["message"]


async def test_preview_tag_number_misses_and_letter_case_ambiguity(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h)
    import uuid
    r = await _preview(client, h, tag_number="NO-SUCH-TAG-42")
    assert r.status_code == 404 and r.json()["message"] == "No inventory item found for Tag 'NO-SUCH-TAG-42'"
    r = await _preview(client, h, tag_number="10000007")                          # wrong check digit, as Find the Asset
    assert r.status_code == 404 and "check digit does not match" in r.json()["message"]
    base = f"old-tag-{uniq(6)}"
    deleted, _ = await _make(client, h, "deleted", "5.00", base.upper())
    live, _ = await _make(client, h, "live", "7.00", base)
    assert (await _ok(await _preview(client, h, tag_number=base.upper()), 200))["product_id"] == deleted
    assert (await _ok(await _preview(client, h, tag_number=f" {base} "), 200))["product_id"] == live
    r = await _preview(client, h, tag_number=base.capitalize())                  # matches both, neither exactly
    assert r.status_code == 422 and r.json()["code"] == "tag_number_ambiguous"
    assert sorted(r.json()["details"]["product_ids"]) == sorted([deleted, live])


async def test_the_preview_lookup_never_allocates_a_tag_number():
    import ast
    from app.modules.tag_print import printing
    tree = ast.parse(open(printing.__file__, encoding="utf-8").read())
    used = {f"{n.value.id}.{n.attr}" for n in ast.walk(tree)
            if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "numbering"}
    assert used == {"numbering.lookup_miss_message"}


async def test_preview_uses_the_saved_template_for_its_label_and_works_before_measurements(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, disable=["mrp", "shop_code"], measured=False)
    [w] = await _weight(client, h, sale_price=D("12.00"))
    body = await _ok(await _preview(client, h, product_id=w), 200)
    assert body["config_version"] == version
    assert "mrp" not in body["label"]["values"] and "mrp" not in body["label"]["suppressed"]   # switched off
    assert body["fields"]["mrp"] == {"value": "₹12.00", "reason": None}           # but the item's value is known
    assert "shop_code" not in body["label"]["values"]


# ================================================================== MRP mapping through the API
async def test_zero_and_null_sale_rate_in_preview_and_print(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    zero, null = await _weight(client, h, 2)                                      # Sale Rate 0.00 (priced at sale)
    await _sql("UPDATE products SET sale_price = NULL WHERE id = :i", i=null)     # "Not Set"
    assert (await _product(zero)).sale_price == D("0.00") and (await _product(null)).sale_price is None
    z = await _ok(await _preview(client, h, product_id=zero), 200)
    n = await _ok(await _preview(client, h, product_id=null), 200)
    assert z["fields"]["mrp"] == {"value": "₹0.00", "reason": None} and z["label"]["values"]["mrp"] == "₹0.00"
    assert "mrp" not in z["label"]["suppressed"]
    assert n["fields"]["mrp"] == {"value": None, "reason": "not_set"}
    assert "mrp" not in n["label"]["values"] and n["label"]["suppressed"]["mrp"] == "not_set"
    body = await _ok(await _post(client, h, [zero, null], version))
    by_id = {lb["product_id"]: lb for lb in body["labels"]}
    assert by_id[zero]["values"]["mrp"] == "₹0.00" and "mrp" not in by_id[zero]["suppressed"]
    assert "mrp" not in by_id[null]["values"] and by_id[null]["suppressed"]["mrp"] == "not_set"


async def test_each_item_in_a_batch_prints_its_own_sale_rate(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    a, b, c = await _weight(client, h, 3)
    for pid, value in ((a, "10.00"), (b, "0.00"), (c, "1234567.50")):
        await _sql("UPDATE products SET sale_price = :v WHERE id = :i", v=value, i=pid)
    pc = await piece_piece(client, h, await _ctx(client, h), price="650")         # Piece line: Sale Piece Price
    nt = await _nontag(client, h, sale_price="45.25", pcs=4, gross_wt="9.5")      # Non-Tag Entry, Pcs 4
    body = await _ok(await _post(client, h, [a, b, c, pc, nt], version))
    assert {lb["product_id"]: lb["values"]["mrp"] for lb in body["labels"]} == {
        a: "₹10.00", b: "₹0.00", c: "₹12,34,567.50", pc: "₹650.00", nt: "₹45.25"}   # never multiplied


# ================================================================== preview / print parity
async def test_preview_and_print_return_identical_label_data(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    zero, ten, null, legacy = await _weight(client, h, 4)
    await _sql("UPDATE products SET sale_price = 10 WHERE id = :i", i=ten)
    await _sql("UPDATE products SET sale_price = NULL WHERE id = :i", i=null)
    await _sql("UPDATE products SET tag_number = :t WHERE id = :i", t=f"SILV-925-P4A{legacy}", i=legacy)
    pc = await piece_piece(client, h, await _ctx(client, h))
    nt = await _nontag(client, h, gross_wt="2", less_wt="2", pcs=3, huid="HU4A01", name="Parity ring")
    ids = [zero, ten, null, legacy, pc, nt]
    previews = {pid: await _ok(await _preview(client, h, product_id=pid), 200) for pid in ids}
    body = await _ok(await _post(client, h, ids, version))
    for label in body["labels"]:
        pv = previews[label["product_id"]]
        assert pv["config_version"] == body["config_version"] and pv["tag_number"] == label["tag_number"]
        assert pv["label"] == {"values": label["values"], "suppressed": label["suppressed"]}
        assert list(pv["label"]["values"]) == list(label["values"])               # same order too
        for key, value in label["values"].items():                                # and the all-fields view agrees
            assert pv["fields"][key] == {"value": value, "reason": None}
        for key, reason in label["suppressed"].items():
            assert pv["fields"][key] == {"value": None, "reason": reason}
        assert label["values"]["qr_code"] == label["tag_number"]
    # Partly switched-off template: still identical for what is switched on.
    version2 = await _configure(client, h, disable=["mrp", "pcs", "subproduct"], enable=["huid"])
    pv = await _ok(await _preview(client, h, product_id=nt), 200)
    [label] = (await _ok(await _post(client, h, [nt], version2)))["labels"]
    assert pv["label"] == {"values": label["values"], "suppressed": label["suppressed"]}


# ================================================================== read-only guarantee
async def test_preview_writes_nothing_and_uses_no_key(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h, sale_price=D("10.00"))
    tag = (await _product(w)).tag_number
    await _sql("UPDATE products SET sale_price = NULL WHERE id = :i", i=w)
    before, counts = await _snapshot(), await _counts()
    key = _key()
    for params in ({"product_id": w}, {"tag_number": tag}, {"product_id": 99999999}, {}):
        await client.get(f"{URL}/preview", headers={**h, "Idempotency-Key": key}, params=params)
    assert await _snapshot() == before and await _counts() == counts              # no request, log, audit, item change
    assert (await _product(w)).sale_price is None                                 # NULL stays NULL
    assert (await client.get(f"{URL}/config", headers=h)).json()["version"] == version
    r = await _post(client, h, [w], version, key=key)                            # the key was never consumed
    assert r.status_code == 201 and r.json()["replayed"] is False


# ================================================================== history snapshots
async def test_history_keeps_the_mrp_printed_at_request_time(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h, sale_price=D("10.00"))
    tag = (await _product(w)).tag_number
    first = await _ok(await _post(client, h, [w], version))
    assert first["labels"][0]["values"]["mrp"] == "₹10.00"
    await _edit_sale_rate(client, h, w, "25")
    assert (await _product(w)).sale_price == D("25.00")
    detail = (await client.get(f"{URL}/requests/{first['request_id']}", headers=h)).json()
    assert detail["labels"][0]["values"]["mrp"] == "₹10.00"                       # the snapshot, not today's rate
    assert (await _ok(await _preview(client, h, product_id=w), 200))["fields"]["mrp"]["value"] == "₹25.00"
    second = await _ok(await _post(client, h, [w], version, reason="Sale Rate corrected"))
    assert second["labels"][0]["action"] == "reprint" and second["labels"][0]["values"]["mrp"] == "₹25.00"
    log = (await client.get(f"{URL}/log", headers=h, params={"tag_number": tag})).json()
    assert [(i["request_id"], i["action"], i["values"]["mrp"]) for i in log["items"]] == [
        (second["request_id"], "reprint", "₹25.00"), (first["request_id"], "print", "₹10.00")]
    detail = (await client.get(f"{URL}/requests/{first['request_id']}", headers=h)).json()
    assert detail["labels"][0]["values"] == first["labels"][0]["values"]          # still reconstructable


async def test_a_zero_sale_rate_is_kept_as_mrp_zero_in_history(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h)                                                # Sale Rate 0.00
    body = await _ok(await _post(client, h, [w], version))
    log = (await client.get(f"{URL}/log", headers=h, params={"product_id": w})).json()
    assert log["items"][0]["values"]["mrp"] == "₹0.00" and "mrp" not in log["items"][0]["suppressed"]
    detail = (await client.get(f"{URL}/requests/{body['request_id']}", headers=h)).json()
    assert detail["labels"][0]["values"]["mrp"] == "₹0.00"


async def test_history_recorded_before_p4a_keeps_its_no_source_mrp(client, admin_token, monkeypatch):
    """A row recorded by the P4 rule (MRP always ``no_source``) is shown exactly as recorded; a later
    reprint records the Sale Rate in a new row and leaves the old one untouched."""
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    [w] = await _weight(client, h, sale_price=D("10.00"))
    with monkeypatch.context() as m:                                              # the P4 rule, as it was
        m.setattr(labels, "_mrp", lambda p: (None, labels.NO_SOURCE))
        old = await _ok(await _post(client, h, [w], version))
    assert old["labels"][0]["suppressed"]["mrp"] == "no_source" and "mrp" not in old["labels"][0]["values"]
    old_log = (await client.get(f"{URL}/log", headers=h, params={"product_id": w})).json()["items"]
    new = await _ok(await _post(client, h, [w], version))
    assert new["labels"][0]["values"]["mrp"] == "₹10.00"
    log = (await client.get(f"{URL}/log", headers=h, params={"product_id": w})).json()["items"]
    assert log[1] == old_log[0]                                                   # unchanged, MRP still no_source
    assert log[1]["suppressed"]["mrp"] == "no_source" and log[0]["values"]["mrp"] == "₹10.00"
    detail = (await client.get(f"{URL}/requests/{old['request_id']}", headers=h)).json()
    assert detail["labels"][0]["suppressed"]["mrp"] == "no_source"
    assert await _log_rows(w) == [("print", old["request_id"]), ("reprint", new["request_id"])]


PRICE_KEYS = {"mrp", "sale_price", "sale_rate", "price"}


def _sale_price_leaks(body: dict, price: str) -> list[str]:
    """Where a sale price shows in a print response: (1) any printed label value carrying its digits
    ("321" of "321.00", in any format: 321, 321.00, ₹321.00) or a rupee sign; (2) any price field
    (``mrp``, ``sale_price``, ``sale_rate``, ``price``) anywhere with a value, except the suppression
    reasons under ``suppressed``. Identifiers, hashes and timestamps are not label content and are
    not looked at, so a random hex id that happens to contain "321" is not a leak."""
    digits = price.split(".")[0]
    leaks = []
    for n, label in enumerate(body.get("labels") or []):
        for field, text in (label.get("values") or {}).items():
            if text is not None and (digits in str(text) or "₹" in str(text)):
                leaks.append(f"labels[{n}].values.{field}")

    def walk(x, path):
        if isinstance(x, dict):
            for key, value in x.items():
                here = f"{path}.{key}" if path else key
                if (key in PRICE_KEYS and value is not None and not isinstance(value, (dict, list))
                        and ".suppressed" not in f".{path}"):
                    leaks.append(here)
                walk(value, here)
        elif isinstance(x, list):
            for i, value in enumerate(x):
                walk(value, f"{path}[{i}]")
    walk(body, "")
    return leaks


async def test_the_test_label_never_carries_a_sale_rate(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h, enable=ALL)
    await _weight(client, h, sale_price=D("321.00"))
    r = await _post_test(client, h, version)
    body = await _ok(r)
    [label] = body["labels"]
    assert label["suppressed"]["mrp"] == "test_label" and "mrp" not in label["values"]
    # No rupee sign anywhere (identifiers and hashes never hold one), and the Sale Rate is in no label
    # value and no price field.
    assert "₹" not in r.text
    assert _sale_price_leaks(body, "321.00") == []

    # The check itself, on this very response. An unrelated identifier containing "321" is not a leak:
    noisy = copy.deepcopy(body)
    noisy["request_id"] = "524d22243932179fb1173df214"
    noisy["labels"][0]["qr_hash"] = "0321" * 16
    assert _sale_price_leaks(noisy, "321.00") == []
    # ... but the Sale Rate on the test label is, wherever and however it is printed:
    for field, text in (("mrp", "₹321.00"), ("product", "Ring 321.00"), ("item_name", "321")):
        leaked = copy.deepcopy(body)
        leaked["labels"][0]["values"][field] = text
        assert f"labels[0].values.{field}" in _sale_price_leaks(leaked, "321.00")
    priced = copy.deepcopy(body)
    priced["labels"][0]["sale_price"] = "321.00"
    assert _sale_price_leaks(priced, "321.00") == ["labels[0].sale_price"]
