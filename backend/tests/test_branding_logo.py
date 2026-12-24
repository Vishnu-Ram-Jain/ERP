"""Mayuri 360 branding (owner 2026-12-24, D1): the sign-in page shows the Bill Print Configuration logo before anyone
signs in. Only that image is open: no settings, no other document's logo, no file names."""
import io

from PIL import Image

from tests.test_purchase_transaction_type import _h


def _png(colour: str) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (6, 4), colour).save(buf, "PNG")
    return buf.getvalue()


async def test_branding_logo_is_open_and_only_the_bill_print_logo(client, admin_token):
    h = _h(admin_token)
    had = (await client.get("/api/reports/shop-header", headers=h)).json()["has_logo"]
    before = await client.get("/api/print-settings/sale_invoice/logo", headers=h)
    try:
        # No logo uploaded: 404 without sign-in (the screens then show the "M" tile).
        assert (await client.delete("/api/print-settings/sale_invoice/logo", headers=h)).status_code == 200
        r = await client.get("/api/branding/logo")
        assert r.status_code == 404 and set(r.json()) == {"code", "message", "details"}

        # A Return Note logo alone is not the branding logo.
        up = await client.post("/api/print-settings/purchase_return/logo", headers=h,
                               files={"file": ("r.png", _png("red"), "image/png")})
        assert up.status_code == 200, up.text
        assert (await client.get("/api/branding/logo")).status_code == 404

        # The Bill Print logo: served to anyone, as an inline image, the same file signed-in users get.
        up = await client.post("/api/print-settings/sale_invoice/logo", headers=h,
                               files={"file": ("l.png", _png("white"), "image/png")})
        assert up.status_code == 200, up.text
        r = await client.get("/api/branding/logo")
        assert r.status_code == 200 and r.headers["content-type"].startswith("image/")
        assert r.headers["content-disposition"].startswith("inline") and "l.png" not in r.headers["content-disposition"]
        assert r.content == (await client.get("/api/print-settings/sale_invoice/logo", headers=h)).content

        # Everything else stays closed without sign-in.
        for path in ("/api/print-settings/sale_invoice", "/api/print-settings/sale_invoice/logo",
                     "/api/print-settings/purchase_return/logo", "/api/reports/shop-header", "/api/reports/shop-header/logo"):
            assert (await client.get(path)).status_code == 401, path
        for path in ("/api/branding", "/api/branding/logo/../../print-settings/sale_invoice", "/api/branding/settings"):
            assert (await client.get(path)).status_code in (401, 404), path
        assert (await client.post("/api/branding/logo")).status_code == 405   # read only
    finally:
        await client.delete("/api/print-settings/purchase_return/logo", headers=h)
        if had and before.status_code == 200:
            await client.post("/api/print-settings/sale_invoice/logo", headers=h,
                              files={"file": ("l.png", before.content, before.headers["content-type"])})
        elif not had:
            await client.delete("/api/print-settings/sale_invoice/logo", headers=h)
