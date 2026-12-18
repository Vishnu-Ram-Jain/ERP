"""Server-computed fingerprints of a schema-2 configuration (P0 V2 design section 13).

All use ``catalog.canonical_json`` (sorted keys, compact, no NaN) and SHA-256. A client-supplied
fingerprint is never proof of anything: the server always recomputes these from the saved version.

* **F1v** - physical *values* of the tag geometry (+ the geometry model and the limit basis):
  binds P0 (through F1e) and P6 (through F2).
* **F1e** - F1v plus the measurement *evidence* (status, instrument, accuracy, sorted readings,
  span and intervals). Binds a P0 confirmation. Notes and the server stamps are audit-only.
* **F2** - the physical output: F1v, the renderer version, the printer block, the layout choices
  (values and units; the rationale is excluded) and the placement of every field. Binds P6.
* ``layout_sha256`` - the layout choices' values and units only.
"""
import hashlib

from app.modules.tag_print.catalog import FIELD_KEYS, canonical_json
from app.modules.tag_print.geometry import GEOMETRY_MODEL
from app.modules.tag_print.physical_schema import GEOMETRY_KEYS, GEOMETRY_MEASUREMENTS, LAYOUT_KEYS, Measurement

FINGERPRINT_VERSION = 2


def _sha(obj) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def _value(m: Measurement | None):
    if m is None:
        return None
    if m.value_range_mm is not None:
        return {"value_range_mm": m.value_range_mm, "unit": m.unit}
    return {"value_mm": m.value_mm, "unit": m.unit}


def geometry_values(physical) -> dict:
    g = physical.geometry
    return {k: (_value(getattr(g, k)) if k in GEOMETRY_MEASUREMENTS else getattr(g, k)) for k in GEOMETRY_KEYS}


def f1v(physical, limit_basis: dict) -> str:
    return _sha({"kind": "tag_print.p0.values", "fingerprint_version": FINGERPRINT_VERSION, "config_schema": 2,
                 "geometry_model": GEOMETRY_MODEL, "geometry": geometry_values(physical),
                 "limit_basis": limit_basis})


def evidence(physical) -> dict:
    g, out = physical.geometry, {}
    for k in GEOMETRY_MEASUREMENTS:
        m = getattr(g, k)
        if m is None:
            out[k] = None
            continue
        meth = m.method
        out[k] = {"status": m.status,
                  "instrument": meth.instrument if meth else None,
                  "accuracy_mm": meth.accuracy_mm if meth else None,
                  "samples_mm": sorted(meth.samples_mm) if meth and meth.samples_mm else None,
                  "span_mm": meth.span_mm if meth else None,
                  "intervals": meth.intervals if meth else None}
    return out


def f1e(physical, f1v_hash: str) -> str:
    return _sha({"kind": "tag_print.p0.evidence", "fingerprint_version": FINGERPRINT_VERSION, "f1v": f1v_hash,
                 "evidence": evidence(physical)})


def printer_values(physical) -> dict:
    p = physical.printer.model_dump(mode="json")
    p["sensor_position_mm"] = _value(physical.printer.sensor_position_mm)
    return p


def layout_values(physical) -> dict:
    lay = physical.layout
    return {k: (None if getattr(lay, k) is None else {"value_mm": getattr(lay, k).value_mm, "unit": getattr(lay, k).unit})
            for k in LAYOUT_KEYS}


def placement(template) -> dict:
    f = template.fields
    out = {}
    for k in FIELD_KEYS:
        box = getattr(f, k)
        out[k] = {"flag": box.flag, "x": box.x, "y": box.y, "w": box.w, "h": box.h, "rotation": box.rotation}
    out["qr_code_settings"] = {"enabled": f.qr_code.enabled, "error_level": f.qr_code.error_level}
    out["text"] = {k: {"font": getattr(f, k).font, "size_pt": getattr(f, k).size_pt} for k in FIELD_KEYS if k != "qr_code"}
    return out


def f2(physical, template, f1v_hash: str, renderer_version: int) -> str:
    return _sha({"kind": "tag_print.p6", "fingerprint_version": FINGERPRINT_VERSION, "f1v": f1v_hash,
                 "renderer_version": renderer_version, "printer": printer_values(physical),
                 "layout": layout_values(physical), "placement": placement(template)})


def layout_sha256(physical) -> str:
    return _sha({"kind": "tag_print.layout", "layout": layout_values(physical)})
