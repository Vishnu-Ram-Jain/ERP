"""P5: the schema-2 physical block (P0 V2 design r11 sections 11 and 13) and its fingerprints.

Pure unit tests: no database. The values are ARBITRARY test values, not the shop's measurements
and not the D8 owner baseline.
"""
import copy

import pytest
from pydantic import ValidationError

from app.modules.tag_print import catalog, fingerprints, geometry, physical_schema as ps
from tests._tag_physical import TILE, m, measured_physical


def _measure(d):
    return ps.Measurement.model_validate(d)


def _cfg(mutate=None):
    cfg = catalog.default_config()
    cfg["physical"] = measured_physical()
    TILE(cfg)
    if mutate:
        mutate(cfg)
    return catalog.validate(cfg)


def _prints(cfg):
    lb = {"roll_width_max_mm": {"basis": "conservative"}, "print_width_max_mm": {"basis": "conservative"}}
    v = fingerprints.f1v(cfg.physical, lb)
    return v, fingerprints.f1e(cfg.physical, v), fingerprints.f2(cfg.physical, cfg.template, v, 1)


@pytest.mark.parametrize("data, error", [
    ({"value_mm": 3, "unit": "mm", "status": "measured"}, "needs the instrument"),
    ({"value_mm": 3, "unit": "mm", "status": "measured", "method": {"instrument": "photo_estimate"}}, "photo estimate"),
    ({"value_mm": 3, "unit": "mm", "status": "measured",
      "method": {"instrument": "digital_calliper", "accuracy_mm": 0.02, "samples_mm": [3.0, 3.1]}}, "derived"),
    ({"value_mm": 3, "unit": "in", "status": "unconfirmed"}, "'mm'"),
], ids=["no instrument", "photo called measured", "value differs from readings", "inches"])
def test_provenance_rules_refuse(data, error):
    with pytest.raises(ValidationError, match=error):
        _measure(data)


def test_values_come_from_the_readings_and_estimates_stay_estimates():
    assert _measure({"unit": "mm", "status": "measured", "method": {
        "instrument": "digital_calliper", "accuracy_mm": 0.02, "samples_mm": [3.0, 3.1]}}).value_mm == 3.05
    est = _measure({"value_mm": 3, "unit": "mm", "status": "estimated", "method": {"instrument": "photo_estimate"}})
    assert est.status == "estimated" and est.method.accuracy_mm is None
    assert _measure({"value_mm": 3, "unit": "mm", "status": "unconfirmed"}).method is None


def test_a_range_is_only_an_estimated_corner_radius():
    rng = {"value_range_mm": [1.0, 1.5], "unit": "mm", "status": "estimated", "method": {"instrument": "photo_estimate"}}
    phys = measured_physical()
    phys["geometry"]["corner_radius_mm"] = copy.deepcopy(rng)
    ps.PhysicalV2.model_validate(phys)
    phys["geometry"]["gap_mm"] = copy.deepcopy(rng)
    with pytest.raises(ValidationError):
        ps.PhysicalV2.model_validate(phys)


def test_nothing_physical_is_assumed_by_default():
    d = ps.default_physical()
    assert all(v is None for v in d["geometry"].values()) and all(v is None for v in d["layout"].values())
    assert d["printer"]["offset_x_mm"] == 0.0 and d["printer"]["offset_y_mm"] == 0.0
    cfg = catalog.validate(catalog.default_config())
    assert set(geometry.missing_required(cfg.physical)) >= {"tag_width_mm", "tag_height_mm", "gap_mm"}


def test_schema_1_history_parses_but_cannot_be_saved():
    v1 = catalog.default_config()
    v1["schema"] = 1
    v1["physical"] = {"label_width_mm": 60.0, "label_height_mm": 30.0, "flag_split_mm": 30.0, "gap_mm": 3.0,
                      "offset_x_mm": 0.0, "offset_y_mm": 0.0}
    parsed = catalog.parse(v1)
    assert isinstance(parsed, catalog.TagPrintConfigV1) and not catalog.is_v2(parsed)
    assert catalog.dump(parsed) == v1                                     # read back exactly
    with pytest.raises(catalog.ConfigSchemaOutdated):
        catalog.validate(v1)


def test_fingerprints_separate_values_evidence_and_layout():
    base = _prints(_cfg())
    evidence = _prints(_cfg(lambda c: c["physical"]["geometry"].update(gap_mm=m(3, instrument="vernier_calliper"))))
    note = _prints(_cfg(lambda c: c["physical"]["geometry"].update(gap_mm=m(3, note="audit-only note"))))
    assert note == base                                                                  # notes are audit-only
    value = _prints(_cfg(lambda c: c["physical"]["geometry"].update(gap_mm=m(3.5), pitch_mm=m(21.5))))
    layout = _prints(_cfg(lambda c: c["template"]["fields"]["mrp"].update(size_pt=7.0)))
    shop = _prints(_cfg(lambda c: c["shop"].update(shop_code="ANY")))
    assert evidence[0] == base[0] and evidence[1] != base[1] and evidence[2] == base[2]   # evidence only: F1e
    assert value[0] != base[0] and value[1] != base[1] and value[2] != base[2]           # values: everything
    assert layout[:2] == base[:2] and layout[2] != base[2]                               # placement: F2 only
    assert shop == base                                                                  # Shop Code: nothing


def test_derived_geometry_centres_the_keepout_band_on_the_split():
    d = geometry.derive(_cfg().physical).out()
    assert d["geometry_model"] == geometry.GEOMETRY_MODEL
    assert d["band"]["x0"] == 33.0 and d["band"]["x1"] == 35.0                         # split 34, keep-out 2
    assert d["flags"]["left"]["x1"] == d["band"]["x0"] and d["flags"]["right"]["x0"] == d["band"]["x1"]


def test_only_a_photo_estimate_can_match_the_owner_baseline():
    measured = _measure({"value_mm": 3, "unit": "mm", "status": "measured", "method": {
        "instrument": "digital_calliper", "accuracy_mm": 0.02}})
    guess = _measure({"value_mm": 3.33, "unit": "mm", "status": "estimated", "method": {"instrument": "photo_estimate"}})
    assert geometry.baseline_matches("D8", "gap_mm", measured) is False
    assert geometry.baseline_matches("D8", "gap_mm", guess) is False                    # not the D8 value
    assert geometry.baseline_matches("D9", "gap_mm", guess) is False                    # no such decision
