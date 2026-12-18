"""P5 layout editor: the numbered field positions (``slots.py``), placement validation at save time,
the locked tag geometry, candidate / owner-approved layout choices and the F2 / D1 rules for
placement.

Geometry is ARBITRARY test data (``tests._tag_physical``): NOT the shop's measurements and NOT the
D8 owner baseline. The geometry-lock tests substitute a TEST decision record for D8 (monkeypatched),
so no baseline value appears here. Nothing here is evidence of physical printing.
"""
import copy

import pytest

from app.modules.tag_print import catalog, geometry, slots
from app.modules.tag_print.physical_schema import PhysicalV2
from tests._tag_physical import MEASURED, accept_p6_for_tests, choice, confirm_p0, m, measured_physical, readiness
from tests.test_purchase_transaction_type import _h
from tests.test_tagging_hardening import _employee

URL = "/api/tag-print/config"


def _derived(phys: dict):
    return geometry.derive(PhysicalV2.model_validate(phys))


def _within(inner: geometry.Rect, outer: geometry.Rect, eps: float = 1e-9) -> bool:
    return (inner.x0 >= outer.x0 - eps and inner.x1 <= outer.x1 + eps
            and inner.y0 >= outer.y0 - eps and inner.y1 <= outer.y1 + eps)


async def _get(client, h) -> dict:
    r = await client.get(URL, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _put(client, h, cfg: dict, base: int):
    return await client.put(URL, headers=h, json={"base_version": base, "config": cfg})


async def _save(client, h, mutate) -> dict:
    cur = await _get(client, h)
    cfg = copy.deepcopy(cur["config"])
    mutate(cfg)
    r = await _put(client, h, cfg, cur["version"])
    assert r.status_code == 200, r.text
    return r.json()


def _slotted(cfg):
    """Arbitrary test geometry with the default template in its numbered positions."""
    MEASURED(cfg)
    cfg["template"] = catalog.slotted_default_template(cfg["physical"])


def _f(cfg) -> dict:
    return cfg["template"]["fields"]


# --- the numbered positions (pure) ------------------------------------------------------------

def test_nine_positions_derived_from_the_safe_regions():
    d = _derived(measured_physical())
    s = slots.slots(d)
    assert [x.number for x in s] == list(range(1, 10))
    assert [x.flag for x in s] == ["left"] * 5 + ["right"] * 4
    assert [x.kind for x in s] == ["qr"] + ["text"] * 8
    qr = s[0].rect
    assert qr.w == pytest.approx(qr.h) and qr.x0 == d.flags["left"].x0           # square, against the margin
    for x in s:                                                                   # inside the safe region
        assert _within(x.rect, d.flags[x.flag])
        assert _within(geometry.box_rect(d.flags[x.flag], type("B", (), x.box)), x.rect)   # inward rounding
    for a in s:                                                                   # no two positions overlap
        for b in s:
            if a.number < b.number and a.flag == b.flag:
                assert not (a.rect.x0 < b.rect.x1 - 1e-9 and b.rect.x0 < a.rect.x1 - 1e-9
                            and a.rect.y0 < b.rect.y1 - 1e-9 and b.rect.y0 < a.rect.y1 - 1e-9)
    assert s[5].rect.h > s[6].rect.h                                              # the Tag No. row is taller
    assert slots.slots(None) is None


def test_positions_follow_the_safe_regions_not_constants():
    phys = measured_physical()
    phys["layout"]["margin_left_mm"] = choice(2)
    phys["layout"]["keepout_width_mm"] = choice(4)
    d = _derived(phys)
    s = slots.by_number(d)
    assert s[1].rect.x0 == d.flags["left"].x0 == 2
    assert s[6].rect.x0 == d.flags["right"].x0 == 36                              # split 34 + keep-out / 2


def test_default_arrangement_is_the_design_v5_order():
    t = catalog.slotted_default_template(measured_physical())
    on = {k: f["slot"] for k, f in t["fields"].items() if f["enabled"]}
    assert on == {"qr_code": 1, "shop_code": 2, "product": 3, "pcs": 4, "tag_number": 6, "subproduct": 7,
                  "mrp": 8, "gross_wt": 9}
    assert 5 not in on.values()                                                   # free (Size on the reference)
    # Everything else is the approved default: captions, fonts, styles, visibility
    base = catalog.default_template()["fields"]
    for k, f in t["fields"].items():
        for prop in ("enabled", "rotation") + (("caption", "font", "size_pt", "bold", "italic", "align") if k != "qr_code" else ("error_level",)):
            assert f[prop] == base[k][prop]
    # Without safe regions the provisional default is returned unchanged (no positions)
    assert catalog.slotted_default_template(catalog.default_physical()) == catalog.default_template()


def test_a_stored_field_without_a_position_dumps_exactly_as_before():
    cfg = catalog.default_config()
    assert catalog.dump(catalog.validate(cfg)) == catalog.dump(catalog.validate(copy.deepcopy(cfg)))
    assert all("slot" not in f for f in catalog.dump(catalog.validate(cfg))["template"]["fields"].values())
    assert all("approval" not in (v or {}) for v in catalog.dump(catalog.validate({**cfg, "physical": measured_physical()}))["physical"]["layout"].values())


# --- placement validation at save time --------------------------------------------------------

@pytest.mark.asyncio
async def test_drag_and_drop_assignments_save_and_restore_defaults_returns_the_arrangement(client, admin_token):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)
    assert saved["positions"]["slot_model"] == slots.SLOT_MODEL and len(saved["positions"]["slots"]) == 9
    assert not [w for w in saved["warnings"] if w["code"] in ("field_not_in_position", "positions_unverified")]
    table = slots.by_number(_derived(saved["config"]["physical"]))

    def swap(cfg):                                       # Pcs to the free position 5, Product <-> Pcs order
        _f(cfg)["pcs"].update(slot=5, **table[5].box)
        _f(cfg)["product"].update(slot=4, **table[4].box)
        _f(cfg)["mrp"].update(slot=6, **table[6].box)
        _f(cfg)["tag_number"].update(slot=8, **table[8].box)
    moved = await _save(client, h, swap)
    assert {k: _f(moved["config"])[k]["slot"] for k in ("pcs", "product", "mrp", "tag_number")} == {
        "pcs": 5, "product": 4, "mrp": 6, "tag_number": 8}

    r = await client.get(f"{URL}/defaults", headers=h)
    restored = r.json()["config"]
    assert {k: f.get("slot") for k, f in _f(restored).items()} == slots.DEFAULT_SLOTS
    assert restored["shop"] == moved["config"]["shop"] and restored["physical"] == moved["config"]["physical"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mutate, message", [
    (lambda f, t: f["product"].update(slot=1), "Product: position 1 is for the QR Code only."),
    (lambda f, t: f["qr_code"].update(slot=2, **t[2].box), "QR Code: the QR Code can only be in position 1."),
    (lambda f, t: f["product"].update(slot=6), "Product: position 6 is on the right flag, but the field is on the left flag."),
    (lambda f, t: f["product"].update(slot=2, **t[2].box), "Product and Shop Code are both in position 2."),
    (lambda f, t: f["product"].update(slot=12), "Product: position 12 does not exist (positions 1 to 9)."),
    (lambda f, t: f["product"].update(h=round(f["product"]["h"] + 5, 1)), "Product: the box must stay inside position 3."),
    (lambda f, t: f["mrp"].update(y=round(f["mrp"]["y"] - 2, 1)), "MRP: the box must stay inside position 8."),
])
async def test_invalid_placement_is_rejected_and_nothing_is_saved(client, admin_token, mutate, message):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)
    table = slots.by_number(_derived(saved["config"]["physical"]))
    cfg = copy.deepcopy(saved["config"])
    mutate(_f(cfg), table)
    r = await _put(client, h, cfg, saved["version"])
    assert r.status_code == 422, r.text
    assert message in r.json()["details"]["field_errors"].values()
    assert (await _get(client, h))["version"] == saved["version"]


@pytest.mark.asyncio
async def test_a_field_can_be_moved_and_resized_within_its_position(client, admin_token):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)
    box = _f(saved["config"])["mrp"]
    nudged = await _save(client, h, lambda c: _f(c)["mrp"].update(x=round(box["x"] + 10, 1), w=round(box["w"] - 10, 1)))
    assert _f(nudged["config"])["mrp"]["x"] == round(box["x"] + 10, 1)


@pytest.mark.asyncio
async def test_switched_off_fields_may_share_a_position_and_free_placement_still_saves(client, admin_token):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)
    assert _f(saved["config"])["net_wt"]["slot"] == _f(saved["config"])["gross_wt"]["slot"] == 9
    # A template laid out before the editor (no positions at all) is still valid, without warnings
    legacy = await _save(client, h, lambda c: (MEASURED(c), c.__setitem__("template", catalog.default_template())))
    assert "field_not_in_position" not in [w["code"] for w in legacy["warnings"]]
    # Mixing the two is allowed but flagged
    mixed = await _save(client, h, lambda c: _f(c)["qr_code"].update(slot=1))
    w = next(w for w in mixed["warnings"] if w["code"] == "field_not_in_position")
    assert "qr_code" not in w["fields"] and "mrp" in w["fields"]


# --- locked tag geometry ------------------------------------------------------------------------

def _photo_geometry(phys: dict) -> dict:
    """The ARBITRARY test geometry, recorded as photo estimates (how the D8 baseline is recorded)."""
    g = phys["geometry"]
    for k, v in list(g.items()):
        if isinstance(v, dict) and "value_mm" in v:
            g[k] = m(v["value_mm"], status="estimated", instrument="photo_estimate")
    g["corner_radius_mm"] = m(1, status="estimated", instrument="photo_estimate")
    return phys


def _use_test_baseline(monkeypatch) -> dict:
    """Substitute a TEST decision record for D8, built from the arbitrary test geometry."""
    phys = PhysicalV2.model_validate(_photo_geometry(measured_physical()))
    record = {k: geometry.baseline_hash(getattr(phys.geometry, k)) for k in geometry.OWNER_BASELINE_DECISIONS["D8"]
              if k in geometry.GEOMETRY_MEASUREMENTS}
    monkeypatch.setattr(geometry, "OWNER_BASELINE_DECISIONS", {"D8": record})
    return record


@pytest.fixture
def test_baseline(monkeypatch):
    return _use_test_baseline(monkeypatch)


@pytest.mark.asyncio
async def test_once_the_baseline_is_recorded_the_geometry_cannot_be_changed(client, admin_token, test_baseline):
    h = _h(admin_token)

    def record(cfg):
        cfg["schema"] = 2
        cfg["physical"] = _photo_geometry(measured_physical())
        cfg["template"] = catalog.slotted_default_template(cfg["physical"])
    saved = await _save(client, h, record)
    assert geometry.baseline_complete(PhysicalV2.model_validate(saved["config"]["physical"]))

    for change in (lambda g: g["body_width_mm"].update(value_mm=70),
                   lambda g: g["flag_split_mm"].update(value_mm=30),
                   lambda g: g["tail_width_mm"].update(status="measured", method={"instrument": "digital_calliper", "accuracy_mm": 0.02}),
                   lambda g: g.update(split_kind="unknown_line"),
                   lambda g: g.update(tail_alignment="offset", tail_offset_mm=m(7))):
        cfg = copy.deepcopy(saved["config"])
        change(cfg["physical"]["geometry"])
        r = await _put(client, h, cfg, saved["version"])
        assert r.status_code == 422 and r.json()["code"] == "physical_geometry_locked", r.text
    assert (await _get(client, h))["version"] == saved["version"]

    # Layout choices, the template and the Shop Code remain editable
    ok = await _save(client, h, lambda c: (c["shop"].update(shop_code="LCK"),
                                           _f(c)["mrp"].update(caption="Rs", bold=True)))
    assert ok["version"] == saved["version"] + 1 and ok["config"]["physical"]["geometry"] == saved["config"]["physical"]["geometry"]


@pytest.mark.asyncio
async def test_before_the_baseline_is_recorded_measurements_can_still_be_corrected(client, admin_token, monkeypatch):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)                       # calliper values: not the decision record
    _use_test_baseline(monkeypatch)
    corrected = await _save(client, h, lambda c: c["physical"]["geometry"]["gap_mm"].update(value_mm=3.1))
    assert corrected["version"] == saved["version"] + 1


# --- candidate and owner-approved layout choices ----------------------------------------------

@pytest.mark.asyncio
async def test_layout_choices_are_candidates_unless_the_owner_approves_them(client, admin_token):
    h = _h(admin_token)
    saved = await _save(client, h, _slotted)
    assert all("approval" not in v for v in saved["config"]["physical"]["layout"].values())     # candidates

    emp_id, emp = await _employee(client, h, ["tag_print_settings:manage"])
    cur = await _get(client, emp)
    cfg = copy.deepcopy(cur["config"])
    cfg["physical"]["layout"]["keepout_width_mm"]["approval"] = "owner_approved"
    r = await _put(client, emp, cfg, cur["version"])
    assert r.status_code == 422 and r.json()["code"] == "layout_approval_owner_only", r.text
    assert "physical.layout.keepout_width_mm" in r.json()["details"]["field_errors"]

    # A candidate change by a normal user is fine
    cfg["physical"]["layout"]["keepout_width_mm"].pop("approval")
    r = await _put(client, emp, cfg, cur["version"])
    assert r.status_code == 200, r.text


# --- F2 and the D1 rules for placement ----------------------------------------------------------

@pytest.mark.asyncio
async def test_placement_changes_f2_and_invalidates_p6_but_captions_and_styles_do_not(client, admin_token):
    h = _h(admin_token)
    await _save(client, h, _slotted)
    await confirm_p0(client, h)
    await accept_p6_for_tests()
    ready = await readiness(client, h)
    assert ready["acceptance"] is not None
    f2 = ready["f2"]

    # D1: caption, bold, italic, alignment and the visibility of an optional field are not in F2
    await _save(client, h, lambda c: (_f(c)["mrp"].update(caption="Price", bold=True, italic=True, align="right"),
                                      _f(c)["net_wt"].update(enabled=False)))
    after_text = await readiness(client, h)
    assert after_text["f2"] == f2 and after_text["acceptance"] is not None

    # Moving a field to another position, or within its position, is a placement change
    table = slots.by_number(_derived((await _get(client, h))["config"]["physical"]))
    await _save(client, h, lambda c: _f(c)["pcs"].update(slot=5, **table[5].box))
    moved = await readiness(client, h)
    assert moved["f2"] != f2 and moved["acceptance"] is None
