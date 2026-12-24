"""Invoice formats (owner 2026-12-24): the A4 physical print (pre-printed letterhead or plain paper) and the branded
digital copy share one saved invoice. Settings only: no figure changes, no migration, no new permission. Mirrors
frontend tests/invoiceFormat.test.ts."""
import io
import re

from PIL import Image
from sqlalchemy import select

from app.audit.models import AuditLog
from app.core.database import AsyncSessionLocal
from app.modules.print_settings import catalog
from app.modules.print_settings.models import PrintSetting
from tests.test_inventory_edit import _user
from tests.test_purchase_transaction_type import _h
from tests.test_sales import bill, example, saved

URL = "/api/print-settings/sale_invoice"


def _png(size=(40, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGBA", size, (201, 151, 28, 255)).save(buf, "PNG")
    return buf.getvalue()


async def _cur(client, h):
    r = await client.get(URL, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client, h, settings, version):
    return await client.put(URL, headers=h, json={"base_version": version, "settings": settings})


async def _stored_assets() -> dict:
    async with AsyncSessionLocal() as s:
        row = (await s.execute(select(PrintSetting).where(PrintSetting.document_type == "sale_invoice"))).scalar_one_or_none()
        return dict((row.settings if row else {}).get("assets") or {})


async def test_defaults_are_a4_letterhead_with_the_shop_contact_and_no_storage_keys(client, admin_token):
    h = _h(admin_token)
    out = await _cur(client, h)
    d = out["defaults"]
    assert d["general"]["paper_size"] == "A4" and d["general"]["terms"] == ""
    assert d["physical"] == {"letterhead": True, "top_mm": 45, "bottom_mm": 30, "left_mm": 12, "right_mm": 12}
    assert d["digital"]["heading_line1"] == "SREE MAYURI" and d["digital"]["heading_line2"] == "SILVER JEWELLERY"
    assert d["digital"]["show_watermark"] and 3 <= d["digital"]["watermark_opacity"] <= 40
    assert d["contact"] == {"phone1": "+91 9010329596", "phone2": "+91 8575256789",
                            "email": "sreemayurijewellery@gmail.com",
                            "address": "Manikonda, Puppalguda Road, Opp. Canara Bank, Hyderabad."}
    assert "assets" not in out["settings"] and "assets" not in d                # storage keys are never sent
    assert out["standard_terms"] == catalog.STANDARD_TERMS
    assert catalog.STANDARD_TERMS.count("\n") == 15 and catalog.STANDARD_TERMS.startswith("1. Product Authenticity\n")
    qty = next(c for c in out["catalogue"] if c["key"] == "pcs")
    assert qty == {"key": "pcs", "heading": "Qty", "visible": False, "mandatory": False}
    # The Return Note has no invoice formats.
    rn = (await client.get("/api/print-settings/purchase_return", headers=h)).json()
    assert rn["standard_terms"] == "" and rn["artwork"] == {"heading": False, "watermark": False}


async def test_a4_only_and_the_new_settings_are_validated(client, admin_token):
    h = _h(admin_token)
    cur = await _cur(client, h)
    s = cur["settings"]

    def with_(group, **kw):
        return {**s, group: {**s[group], **kw}}

    for bad in (with_("physical", top_mm=121), with_("physical", bottom_mm=-1), with_("physical", left_mm=4),
                with_("physical", right_mm=41), with_("physical", top_mm=45.5), with_("digital", watermark_opacity=2),
                with_("digital", watermark_opacity=41), with_("contact", email="shop at gmail"),
                with_("contact", phone1="call 9010"), with_("general", paper_size="A3"),
                with_("digital", heading_line1="x" * 61), with_("physical", spare=1)):
        r = await _put(client, h, bad, cur["version"])
        assert r.status_code == 422, (bad, r.text)
    # An older "A5" is read and saved as A4 (owner 2026-12-24: every document is A4, Tag Printing apart).
    r = await _put(client, h, with_("general", paper_size="A5"), cur["version"])
    assert r.status_code == 200, r.text
    assert r.json()["settings"]["general"]["paper_size"] == "A4"
    # Saved settings without the new groups still load: the defaults fill them in.
    legacy = catalog.InvoiceSettings.model_validate({"general": {"paper_size": "A5", "company_name": "X"}})
    assert legacy.general.paper_size == "A4" and legacy.physical.letterhead and legacy.contact.phone1


async def test_terms_are_never_filled_in_by_the_server_and_a_save_is_audited(client, admin_token):
    h = _h(admin_token)
    cur = await _cur(client, h)
    s = {**cur["settings"], "general": {**cur["settings"]["general"], "terms": ""}}
    r = await _put(client, h, s, cur["version"])
    assert r.status_code == 200 and r.json()["settings"]["general"]["terms"] == ""          # stays empty
    v = r.json()["version"]
    s["general"]["terms"] = r.json()["standard_terms"]
    r = await _put(client, h, s, v)
    assert r.status_code == 200 and r.json()["settings"]["general"]["terms"] == catalog.STANDARD_TERMS
    async with AsyncSessionLocal() as db:
        log = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "print_settings")
                                .order_by(AuditLog.id.desc()).limit(1))).scalar_one()
        assert log.before["settings"]["general"]["terms"] == "" and \
            log.after["settings"]["general"]["terms"] == catalog.STANDARD_TERMS
        assert log.after["version"] == v + 1


async def test_artwork_upload_is_managed_kept_by_saves_and_never_set_by_a_request(client, admin_token):
    h = _h(admin_token)
    clerk = await _user(client, h, ["sale:read"])
    try:
        assert (await client.get(f"{URL}/artwork/heading", headers=clerk)).status_code == 404       # none yet
        r = await client.post(f"{URL}/artwork/heading", headers=clerk, files={"file": ("h.png", _png(), "image/png")})
        assert r.status_code == 403
        assert (await client.post(f"{URL}/artwork/stamp", headers=h,
                                  files={"file": ("h.png", _png(), "image/png")})).status_code == 404
        assert (await client.post(f"{URL}/artwork/heading", headers=h,
                                  files={"file": ("h.txt", b"not an image", "text/plain")})).status_code == 415

        r = await client.post(f"{URL}/artwork/heading", headers=h, files={"file": ("h.png", _png((1600, 400)), "image/png")})
        assert r.status_code == 200, r.text
        assert r.json()["artwork"] == {"heading": True, "watermark": False} and "assets" not in r.json()["settings"]
        img = await client.get(f"{URL}/artwork/heading", headers=clerk)             # printing may read it
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"
        assert Image.open(io.BytesIO(img.content)).size == (1600, 400)                # kept at its own resolution
        assert (await client.get(f"{URL}/artwork/heading")).status_code == 401
        keys = await _stored_assets()
        assert re.fullmatch(r"print_artwork/0/[0-9a-f]{32}\.png", keys["heading"])

        # A save keeps the stored keys, whatever it sends.
        cur = await _cur(client, h)
        forged = {**cur["settings"], "assets": {"heading": "print_logos/0/" + "a" * 32 + ".png",
                                                "watermark": "print_artwork/0/" + "b" * 32 + ".png"}}
        r = await _put(client, h, forged, cur["version"])
        assert r.status_code in (200, 422), r.text
        assert await _stored_assets() == keys
        cur = await _cur(client, h)
        r = await _put(client, h, cur["settings"], cur["version"])
        assert r.status_code == 200 and r.json()["artwork"]["heading"] and await _stored_assets() == keys

        # The invoice says which images exist (the bill's figures are unaffected).
        _, w, _, cust = await example(client, h)
        sale = await saved(client, h, bill(cust, [w]))
        inv = (await client.get(f"/api/sales/{sale['id']}/invoice", headers=h)).json()
        assert inv["has_heading_artwork"] is True and inv["has_watermark"] is False and "assets" not in inv["settings"]
        assert inv["invoice"]["bill_total"] == sale["bill_total"]

        async with AsyncSessionLocal() as db:
            log = (await db.execute(select(AuditLog).where(AuditLog.entity_type == "print_settings",
                                                           AuditLog.action == "artwork")
                                    .order_by(AuditLog.id.desc()).limit(1))).scalar_one()
            assert log.before == {"heading": False} and log.after["heading"] is True
    finally:
        for kind in ("heading", "watermark"):
            r = await client.delete(f"{URL}/artwork/{kind}", headers=h)
            assert r.status_code == 200
    assert (await _cur(client, h))["artwork"] == {"heading": False, "watermark": False}
    assert (await client.delete(f"{URL}/artwork/heading", headers=clerk)).status_code == 403


async def test_invoice_carries_the_saved_time_in_shop_time(client, admin_token):
    h = _h(admin_token)
    _, w, _, cust = await example(client, h)
    sale = await saved(client, h, bill(cust, [w]))
    inv = (await client.get(f"/api/sales/{sale['id']}/invoice", headers=h)).json()["invoice"]
    assert re.fullmatch(r"(1[0-2]|[1-9]):[0-5]\d (AM|PM)", inv["bill_time"]), inv["bill_time"]


def test_saved_time_is_shop_time():
    import datetime as dt

    from app.modules.sales.invoice import _saved_at
    utc = dt.datetime(2026, 12, 20, 7, 57, tzinfo=dt.timezone.utc)                  # 13:27 IST
    assert _saved_at(utc) == "1:27 PM"
    assert _saved_at(utc.replace(tzinfo=None)) == "1:27 PM"                          # stored naive = UTC
    assert _saved_at(dt.datetime(2026, 12, 20, 18, 35, tzinfo=dt.timezone.utc)) == "12:05 AM"
    assert _saved_at(None) == ""
