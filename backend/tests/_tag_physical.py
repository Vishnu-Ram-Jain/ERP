"""Test helpers for the P5 physical readiness gate (throw-away test databases ONLY).

* ``MEASURED`` - a schema-2 physical block with ARBITRARY test values: NOT the shop's P0
  measurements and NOT the D8 owner baseline. It is sized so that the approved default template
  fits geometrically (32 x 16 mm flags, a 2 mm keep-out band).
* ``confirm_p0`` - a real P0 confirmation through the API (basis ``measured``).
* ``accept_p6_for_tests`` - inserts a P6 test run and acceptance DIRECTLY into the throw-away test
  database: there is no acceptance endpoint yet, and the test-run endpoint can never give
  ``passed_full`` without the calibration labels. Marked ``"test_fixture": True``. It must
  never be used against any other database (the conftest guard refuses to run on anything but the
  throw-away database).
* ``synthetic_metrics`` - a SYNTHETIC width table (every glyph 0.3 em by default) so the content-fit
  algorithm can be exercised. It is not a real font and proves nothing about real text fit.
"""
import contextlib
import copy
import json

from app.core.database import AsyncSessionLocal
from app.core.config import settings
from app.core.security import hash_password
from app.modules.tag_print import owner, physical, renderer
from app.modules.tag_print.physical_models import TagPrintPhysicalAcceptance, TagPrintPhysicalTestRun

URL = "/api/tag-print"
ENV = json.dumps({"brands": [{"brand": "Google Chrome", "version": "131.0.6778.86"}], "mobile": False,
                  "platform": "Windows", "platformVersion": "15.0.0"})
PRINT_HEADERS = {renderer.HEADER: str(renderer.LABEL_RENDERER_VERSION), physical.ENV_HEADER: ENV}


OWNER_PASSPHRASE = "invented owner passphrase"                # test value; the real one is known to the owner only
OWNER = {owner.HEADER: OWNER_PASSPHRASE}
_OWNER_HASH = hash_password(OWNER_PASSPHRASE)


def name_the_owner(monkeypatch) -> None:
    """The seeded Admin is the named owner, as ``owner_setup`` would configure it in the server's ``.env``."""
    monkeypatch.setattr(settings, "tag_print_owner_username", settings.seed_admin_username)
    monkeypatch.setattr(settings, "tag_print_owner_passphrase_hash", _OWNER_HASH)


def m(value, *, status="measured", instrument="digital_calliper", **method):
    return {"value_mm": value, "unit": "mm", "status": status,
            "method": {"instrument": instrument, "accuracy_mm": 0.02 if instrument != "photo_estimate" else None,
                       **method}}


def choice(value, rationale="Arbitrary test layout choice"):
    return {"value_mm": value, "unit": "mm", "kind": "layout_input", "rationale": rationale}


def measured_physical() -> dict:
    return {
        "geometry": {
            "tail_direction": "+x", "liner_width_mm": m(108), "body_offset_x_mm": m(5), "tag_width_mm": m(98),
            "tag_height_mm": m(18), "body_width_mm": m(68), "body_height_mm": m(18), "tail_length_mm": m(30),
            "tail_width_mm": m(3), "tail_offset_mm": None, "tail_alignment": "centred", "corner_radius_mm": None,
            "flag_split_mm": m(34), "split_kind": "fold", "gap_mm": m(3), "pitch_mm": m(21),
        },
        "layout": {"margin_left_mm": choice(1), "margin_right_mm": choice(1), "margin_top_mm": choice(1),
                   "margin_bottom_mm": choice(1), "keepout_width_mm": choice(2)},
        "printer": {"printer_serial": None, "printer_model": None, "printer_firmware": None, "media_detection": "gap",
                    "print_method": "direct_thermal", "sensor_position_mm": None, "page_basis": None,
                    "print_rotation_deg": None, "min_legible_pt": None, "min_qr_module_dots": None,
                    "offset_x_mm": 0, "offset_y_mm": 0},
    }


def MEASURED(cfg):                                                     # a fresh dict every time
    cfg["schema"] = 2
    cfg["physical"] = measured_physical()


def UNMEASURED(cfg):
    from app.modules.tag_print import catalog
    cfg["schema"] = 2
    cfg["physical"] = copy.deepcopy(catalog.default_physical())


# Every field in its own box (no overlap), sized for the test flags (32 x 16 mm) and the line-height
# rule; used when tests switch optional fields on (the default positions of optional fields overlap
# on purpose: they are starting points).
TILED = {
    "qr_code": ("left", 3.0, 5.0, 45.0, 90.0),
    "shop_code": ("left", 51.0, 2.0, 46.0, 24.0), "product": ("left", 51.0, 26.0, 46.0, 24.0),
    "pcs": ("left", 51.0, 50.0, 46.0, 24.0), "purity": ("left", 51.0, 74.0, 46.0, 24.0),
    "tag_number": ("right", 3.0, 0.0, 94.0, 24.0),
    "subproduct": ("right", 3.0, 24.0, 46.0, 19.0), "mrp": ("right", 51.0, 24.0, 46.0, 19.0),
    "gross_wt": ("right", 3.0, 43.0, 46.0, 19.0), "net_wt": ("right", 51.0, 43.0, 46.0, 19.0),
    "item_name": ("right", 3.0, 62.0, 46.0, 19.0), "section": ("right", 51.0, 62.0, 46.0, 19.0),
    "huid": ("right", 3.0, 81.0, 46.0, 19.0),
}


def TILE(cfg):
    """Free placement (no numbered positions): a saved slot from an earlier test is removed."""
    for key, (flag, x, y, w, h) in TILED.items():
        cfg["template"]["fields"][key].update(flag=flag, x=x, y=y, w=w, h=h, rotation=0)
        cfg["template"]["fields"][key].pop("slot", None)


async def readiness(client, h) -> dict:
    r = await client.get(f"{URL}/physical/readiness", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def confirm_p0(client, h, *, basis="measured", decision_ref=None, expect=(200, 201)) -> dict:
    ready = await readiness(client, h)
    body = {"config_version": ready["config_version"], "f1e": ready["f1e"], "basis": basis,
            "acknowledgement": physical.ACKNOWLEDGEMENTS[basis]}
    if decision_ref:
        body["decision_ref"] = decision_ref
    r = await client.post(f"{URL}/physical/confirmations", headers=h, json=body)
    assert r.status_code in expect, r.text
    return r.json()


async def accept_p6_for_tests(*, scope="full") -> int:
    """Throw-away test database only: a passed full run and an acceptance for the CURRENT F2."""
    async with AsyncSessionLocal() as s:
        gen = await physical.acquire_guard(s, bump=True)
        r = await physical.evaluate(s)
        assert r.confirmation is not None, "confirm P0 first"
        if r.acceptance is not None:
            acc_id = r.acceptance.id
            await s.rollback()                     # nothing to add: undo the generation bump
            return acc_id
        now = physical._now()
        run = TagPrintPhysicalTestRun(
            kind="full", config_version=r.config_version, f1v=r.f1v, f2=r.f2, layout_sha256=r.layout_sha256,
            layout_snapshot={"test_fixture": True}, renderer_version=renderer.LABEL_RENDERER_VERSION,
            lineage_id=r.confirmation.lineage_id, environment={"test_fixture": True},
            checklist=[], outcome="passed_full", test_request_ids=[],
            recorded_by_user_id=1, recorded_at=now, guard_generation=gen)
        s.add(run)
        await s.flush()
        acc = TagPrintPhysicalAcceptance(
            confirmation_id=r.confirmation.id, lineage_id=r.confirmation.lineage_id, test_run_id=run.id,
            config_version=r.config_version, f1v=r.f1v, f2=r.f2, renderer_version=renderer.LABEL_RENDERER_VERSION,
            environment={"test_fixture": True}, accepted_printer_settings={}, accepted_placement={},
            accepted_layout={}, accepted_config_version=r.config_version, accepted_rationale={},
            scope=scope, risk_acceptance_ids=[], spec_discrepancies=[], evidence={"test_fixture": True},
            acknowledgement="test fixture", layout_acknowledgement="test fixture", accepted_by_user_id=1,
            accepted_at=now, guard_generation=gen)
        s.add(acc)
        await s.flush()
        acc_id = acc.id
        await s.commit()
        return acc_id


async def make_ready(client, h, *, real=True) -> dict:
    """P0 for the saved version (idempotent) and, for real printing, a P6 test-fixture acceptance."""
    await confirm_p0(client, h)
    if real:
        await accept_p6_for_tests()
    return await readiness(client, h)


def _synthetic_table(advance: int) -> dict:
    return {"units_per_em": 1000, "advances": {ord(ch): advance for ch in renderer.REPERTOIRE}}


@contextlib.contextmanager
def synthetic_metrics(advance: int = 300):
    """SYNTHETIC font metrics (not a real font) for exercising the content-fit algorithm: every
    glyph is ``advance``/1000 em wide."""
    fonts, metrics = renderer.MANIFEST["fonts"], dict(renderer.METRICS)
    renderer.MANIFEST["fonts"] = [{"family_key": f, "test_fixture": True} for f in ("sans", "serif", "mono")]
    for fam in ("sans", "serif", "mono"):
        for bold in (False, True):
            for italic in (False, True):
                renderer.METRICS[(fam, bold, italic)] = _synthetic_table(advance)
    try:
        yield
    finally:
        renderer.MANIFEST["fonts"] = fonts
        renderer.METRICS.clear()
        renderer.METRICS.update(metrics)
