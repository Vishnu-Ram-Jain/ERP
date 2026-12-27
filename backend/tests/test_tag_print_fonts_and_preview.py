"""P5: the bundled label font (O-2), its standard-library metrics, the font endpoint and the
read-only Tag Print Preview endpoints.

Reference advance widths below were read independently with fontTools 4.61.1 (outside the project;
not a dependency) from the same files and pinned here (renderer version 3: Fira Sans Condensed). Geometry is ARBITRARY test data
(``tests._tag_physical``), not the shop's measurements. Nothing here is evidence of physical printing.
"""
import dataclasses
import hashlib

import pytest
from sqlalchemy import func, select, text

from app.core.database import AsyncSessionLocal
from app.audit.models import AuditLog
from app.modules.tag_print import fontfile, renderer
from app.modules.tag_print.models import TagPrintLog, TagPrintRequest
from app.modules.tag_print.physical_models import TagPrintRequestPhysical
from tests._hsn import code_id
from tests._nontag import nontag_refs
from tests._tag_physical import confirm_p0, make_ready
from tests.test_purchase_transaction_type import _h
from tests.test_tag_print_config import _fields, _save
from tests.test_tag_print_requests import URL, _configure, _counts, _post, _weight
from tests.test_tagging_hardening import _employee


REFERENCE = {   # fontTools 4.61.1, hmtx advance widths (units per em = 1000)
    "FiraSansCondensed-Regular.ttf": {"M": 711, "0": 521, " ": 235, ".": 212, ":": 212, "₹": 478, "W": 749},
    "FiraSansCondensed-Bold.ttf": {"M": 720, "0": 546, " ": 208, ".": 229, ":": 229, "₹": 489, "W": 772},
}
REGULAR, BOLD = "FiraSansCondensed-Regular.ttf", "FiraSansCondensed-Bold.ttf"


# --- the reader and the bundled files -----------------------------------------------------------

@pytest.mark.parametrize("file", sorted(REFERENCE))
def test_reader_matches_independent_advances_and_metadata(file):
    data = (renderer.FONT_DIR / file).read_bytes()
    info = fontfile.read(data, [ord(c) for c in renderer.REPERTOIRE])
    assert info.missing == () and info.units_per_em == 1000 and info.sfnt_format == "truetype"
    assert {ch: info.advances[ord(ch)] for ch in REFERENCE[file]} == REFERENCE[file]
    assert (info.ascender, info.descender, info.line_gap) == (935, -265, 0)
    assert info.names[5] == "Version 4.203"
    # Fira's ccmp / mark / mkmk lookups need combining marks, which no label text contains
    assert info.active == {"GSUB": [], "GPOS": []} and fontfile.feature_check(info) == []
    assert "kern" in info.features["GPOS"] and "liga" in info.features["GSUB"]     # switched off by CSS
    entry = next(f for f in renderer.BUNDLED_FONTS if f["file"] == file)
    assert info.sha256 == hashlib.sha256(data).hexdigest() == entry["sha256"]


def test_manifest_registers_regular_and_bold_sans_only():
    out = renderer.manifest_out()
    assert out["renderer_version"] == renderer.LABEL_RENDERER_VERSION == 3
    assert out["text_fit_validated"] is True and out["font_errors"] == [] and out["bundled_families"] == ["sans"]
    assert {(f["family_key"], f["bold"], f["italic"], f["css_family"], f["css_weight"]) for f in out["fonts"]} == {
        ("sans", False, False, "SilvixLabelSans", 400), ("sans", True, False, "SilvixLabelSans", 700)}
    for f in out["fonts"]:
        assert f["license"].startswith("SIL Open Font License 1.1") and f["font_version"] == "Version 4.203"
        assert f["source"] and f["license_file"] == "OFL.txt"
        assert f["url"] == f"/api/tag-print/fonts/{f['file']}"
    assert out["metrics_sha256"] and len(out["metrics_sha256"]) == 64
    assert out["metrics_sha256"] == renderer.metrics_sha256()                       # deterministic
    # The browser measures unsaved editor text with exactly the server's advances (same pinned file)
    for f in out["fonts"]:
        assert set(f["advances"]) == set(renderer.REPERTOIRE)
        assert {ch: f["advances"][ch] for ch in REFERENCE[f["file"]]} == REFERENCE[f["file"]]


def test_widths_use_the_real_advances_and_unbundled_faces_are_refused():
    pt = 25.4 / 72
    # fontTools 4.61.1: sum of the hmtx advances of "MRP 1500.00" (no kerning: CSS switches it off)
    assert renderer.width_mm("MRP 1500.00", "sans", False, False, 6.0) == pytest.approx(5159 * 6 * pt / 1000)
    assert renderer.width_mm("MRP 1500.00", "sans", True, False, 6.0) == pytest.approx(5361 * 6 * pt / 1000)
    for family, bold, italic in (("sans", False, True), ("sans", True, True), ("serif", False, False),
                                 ("mono", False, False)):
        assert renderer.width_mm("1", family, bold, italic, 6.0) is None


def test_a_file_that_does_not_match_its_record_is_not_registered(monkeypatch):
    """Fail closed: a wrong pinned hash leaves the face out (its text is refused), never substituted."""
    bad = ({**renderer.BUNDLED_FONTS[0], "sha256": "0" * 64}, renderer.BUNDLED_FONTS[1])
    monkeypatch.setattr(renderer, "BUNDLED_FONTS", bad)
    monkeypatch.setattr(renderer, "METRICS", {})
    monkeypatch.setattr(renderer, "FONT_ERRORS", [])
    loaded = renderer._load_fonts()
    assert [f["file"] for f in loaded] == [BOLD]
    assert ("sans", False, False) not in renderer.METRICS
    assert renderer.FONT_ERRORS == [{"file": REGULAR, "problems": ["SHA-256 differs from the pinned value"]}]


def test_the_licence_text_is_bundled_complete_and_pinned(monkeypatch):
    """The complete SIL OFL 1.1 text ships beside the fonts; a changed licence file refuses both faces."""
    text = (renderer.FONT_DIR / "OFL.txt").read_text(encoding="ascii")
    assert "SIL OPEN FONT LICENSE Version 1.1" in text and "DISCLAIMER" in text and "Mozilla Foundation" in text
    assert hashlib.sha256((renderer.FONT_DIR / "OFL.txt").read_bytes()).hexdigest() == \
        renderer.BUNDLED_FONTS[0]["license_sha256"] == renderer.BUNDLED_FONTS[1]["license_sha256"]
    bad = tuple({**e, "license_sha256": "0" * 64} for e in renderer.BUNDLED_FONTS)
    monkeypatch.setattr(renderer, "BUNDLED_FONTS", bad)
    monkeypatch.setattr(renderer, "METRICS", {})
    monkeypatch.setattr(renderer, "FONT_ERRORS", [])
    assert renderer._load_fonts() == []
    assert all("licence text OFL.txt differs from the pinned SHA-256" in e["problems"] for e in renderer.FONT_ERRORS)


def test_only_the_selected_fonts_are_bundled():
    assert sorted(p.name for p in renderer.FONT_DIR.iterdir() if p.is_file()) == sorted([REGULAR, BOLD, "OFL.txt"])


def test_a_font_with_an_uncontrollable_feature_acting_on_label_text_is_refused():
    info = fontfile.read((renderer.FONT_DIR / REGULAR).read_bytes(), [ord(c) for c in renderer.REPERTOIRE])
    refused = dataclasses.replace(info, active={"GSUB": ["ccmp"], "GPOS": []})
    assert fontfile.feature_check(refused) == [
        "GSUB applies ccmp to label text (English run, label repertoire), which CSS cannot switch off"]


def test_reader_refuses_what_it_does_not_implement():
    with pytest.raises(fontfile.FontFileError):
        fontfile.read(b"wOF2" + b"\0" * 40, [65])                                   # WOFF2
    with pytest.raises(fontfile.FontFileError):
        fontfile.read(b"\0\1\0\0" + b"\0" * 4, [65])                                # truncated


# --- the font endpoint ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_font_endpoint_serves_the_exact_pinned_bytes(client, admin_token):
    h = _h(admin_token)
    for entry in renderer.BUNDLED_FONTS:
        r = await client.get(f"{URL}/fonts/{entry['file']}", headers=h)
        assert r.status_code == 200 and r.headers["content-type"] == "font/ttf"
        assert hashlib.sha256(r.content).hexdigest() == entry["sha256"] == r.headers["x-content-sha256"]
    for name in ("Ubuntu-C.ttf", "FiraSansCondensed-Italic.ttf", "..%2Frenderer.py", "renderer.py"):
        assert (await client.get(f"{URL}/fonts/{name}", headers=h)).status_code == 404
    assert (await client.get(f"{URL}/fonts/{REGULAR}")).status_code == 401
    _, nobody = await _employee(client, h, ["inventory:read"])
    assert (await client.get(f"{URL}/fonts/{REGULAR}", headers=nobody)).status_code == 403


# --- the read-only preview endpoints ------------------------------------------------------------

async def _footprint() -> tuple:
    async with AsyncSessionLocal() as s:
        counts = [(await s.execute(select(func.count()).select_from(t))).scalar_one()
                  for t in (TagPrintRequest, TagPrintLog, TagPrintRequestPhysical, AuditLog)]
        gen = (await s.execute(text("SELECT state_generation FROM tag_print_physical_guard"))).scalar_one()
    return (*counts, gen)


@pytest.mark.asyncio
async def test_print_preview_is_read_only_and_picks_the_first_printable_item(client, admin_token):
    h = _h(admin_token)
    version = await _configure(client, h)
    a, b = await _weight(client, h, 2)
    before = await _footprint()
    r = await client.get(f"{URL}/print-preview", headers=h, params={"product_ids": [999999, b, a]})
    assert r.status_code == 200, r.text
    out = r.json()
    assert await _footprint() == before                                    # no request, log, link, audit, guard bump
    assert out["kind"] == "labels" and out["config_version"] == version and out["marking"] is None
    assert [i["product_id"] for i in out["items"]] == [999999, b, a]
    assert (out["selected_count"], out["printable_count"]) == (3, 2)
    rep = out["representative"]
    assert (rep["product_id"], rep["position"], rep["action"]) == (b, 2, "print")     # first PRINTABLE, in order
    assert rep["values"]["qr_code"] == rep["tag_number"]                              # QR payload = Tag Number
    assert out["template"] and out["physical"]["geometry"] and out["config_sha256"]
    assert out["readiness"]["state"] in ("BLOCKED", "TEST_ONLY_ALLOWED", "REAL_PRINT_ALLOWED")
    assert out["renderer"]["renderer_version"] == renderer.LABEL_RENDERER_VERSION
    assert out["derived"] is not None and isinstance(out["representative_fit"], list)


@pytest.mark.asyncio
async def test_print_preview_follows_the_latest_saved_version(client, admin_token):
    h = _h(admin_token)
    first = await _configure(client, h)
    [w] = await _weight(client, h)
    assert (await client.get(f"{URL}/print-preview", headers=h, params={"product_ids": [w]})).json()[
        "config_version"] == first
    second = await _configure(client, h, shop="XYZ")
    out = (await client.get(f"{URL}/print-preview", headers=h, params={"product_ids": [w]})).json()
    assert out["config_version"] == second > first and out["representative"]["values"]["shop_code"] == "XYZ"


@pytest.mark.asyncio
async def test_test_label_preview_and_permissions(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h)
    await confirm_p0(client, h)
    before = await _footprint()
    out = (await client.get(f"{URL}/print-preview/test", headers=h)).json()
    assert await _footprint() == before
    assert out["kind"] == "test" and out["marking"] == "TEST ONLY" and out["representative"]["action"] == "test"
    [w] = await _weight(client, h)
    _, reprint_only = await _employee(client, h, ["tag_print:reprint"])
    assert (await client.get(f"{URL}/print-preview", headers=reprint_only,
                             params={"product_ids": [w]})).status_code == 200
    assert (await client.get(f"{URL}/print-preview/test", headers=reprint_only)).status_code == 403
    _, reader = await _employee(client, h, ["inventory:read"])
    assert (await client.get(f"{URL}/print-preview", headers=reader, params={"product_ids": [w]})).status_code == 403


@pytest.mark.asyncio
async def test_print_preview_validates_the_selection(client, admin_token):
    h = _h(admin_token)
    await _configure(client, h)
    [w] = await _weight(client, h)
    for ids in ([], [w, w], [0]):
        r = await client.get(f"{URL}/print-preview", headers=h, params={"product_ids": ids})
        assert r.status_code == 422, r.text


@pytest.mark.asyncio
async def test_the_16_character_product_rule_never_replaces_the_width_check(client, admin_token):
    """The owner keeps Product names to 16 characters (2026-12-20). Letters differ in width, so that is not proof of a
    fit: with the real label font and a Product box as wide as the shop's (17.99 mm), a tag whose name does not fit is
    refused, whatever its length, and one such tag refuses its whole batch."""
    h = _h(admin_token)
    await _configure(client, h)

    def shop_product_box(cfg):                                             # 56.2 % of the 32 mm test flag = 17.98 mm
        _fields(cfg)["qr_code"].update(x=0.0, w=43.0, h=86.0)
        _fields(cfg)["product"].update(x=43.8, w=56.2)
    version = (await _save(client, h, shop_product_box))["version"]
    await make_ready(client, h)
    refs = await nontag_refs(client, h)

    async def item(category: str) -> int:
        cat = (await client.post("/api/product-categories", headers=h, json={
            "name": category, "product_type_id": refs["product_type_id"], "hsn_id": await code_id(client, h)})).json()["id"]
        sub = (await client.post("/api/product-subcategories", headers=h, json={
            "name": "Fit test", "category_id": cat, "product_type_id": refs["product_type_id"]})).json()["id"]
        r = await client.post("/api/inventory", headers=h, json={
            **refs, "category_id": cat, "subcategory_id": sub, "name": "Fit test", "gross_wt": "2", "pcs": 1})
        assert r.status_code == 201, r.text
        return r.json()["id"]

    fits = [await item(n) for n in ("RINGS", "STONE PENDANTS", "AGARBATHI STANDS")]         # 5, 14 and 16 characters
    for name, needed in (("HANUMAN PENDANTS", 19.287), ("SILVER PHOTO FRAME", 19.405), ("MANGALSUTRA CHAINS", 20.545)):
        wide, before = await item(name), await _counts()
        for batch in ([wide], [fits[0], wide]):
            r = await _post(client, h, batch, version)
            assert r.status_code == 422 and r.json()["code"] == "label_content_overflow", r.text
            [failure] = r.json()["details"]["failures"]
            assert (failure["product_id"], failure["field"]) == (wide, "product")
            assert failure["needed_mm"] == pytest.approx(needed, abs=0.002) and failure["available_mm"] < 18
        assert await _counts() == before                                    # nothing recorded
    r = await _post(client, h, fits, version)
    assert r.status_code == 201, r.text
    assert [x["values"]["product"] for x in r.json()["labels"]] == ["RINGS", "STONE PENDANTS", "AGARBATHI STANDS"]
