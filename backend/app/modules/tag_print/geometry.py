"""Tag geometry rules for configuration schema 2 (P0 V2 design sections 11.4-11.8 and 15.2 A).

Pure functions: no database access. The effective printer limits (section 11.5) are computed by
``physical.effective_limits`` from the hardware-limit resolutions and passed in.

Geometry model ``GEOMETRY_MODEL`` (how measurements are interpreted; part of F1v):

* Axes: X across the print head, Y along the feed. All lengths in mm.
* The printable *body* is a rectangle ``body_width_mm`` (X) by ``body_height_mm`` (Y). Body
  coordinates start at the body's left edge (X) and top edge (Y).
* ``body_offset_x_mm`` is the distance from the liner's body-side edge to the body's left edge, so
  on the liner the body occupies ``[body_offset_x, body_offset_x + body_width]``.
* The tail is not printable. ``tail_direction`` says where it leaves the body; along the tail axis
  the complete tag measures body + tail.
* ``flag_split_mm`` is the line between the two flags, measured from the body's LEFT edge. For a
  ``fold`` or an ``unknown_line`` (O-7) a no-print band ``keepout_width_mm`` wide is centred on it.
* Each *flag* is that flag's safe printable region: the body minus the owner's margins and the band.
  Template boxes are percentages of these regions, so no box can reach a margin, the band or the tail.
* The corner radius keep-out uses the range's upper bound (the conservative choice).

``OWNER_BASELINE_DECISIONS`` holds only SHA-256 hashes of the D8 owner-baseline values. It is read
by ``baseline_matches`` (P0 eligibility, section 11.8) and nowhere else: it never pre-fills,
defaults, suggests or limits anything.
"""
import hashlib
import json
from dataclasses import dataclass, field

from app.modules.tag_print import renderer
from app.modules.tag_print.physical_schema import GEOMETRY_KEYS, GEOMETRY_MEASUREMENTS, Measurement, PhysicalV2

GEOMETRY_MODEL = "die_cut_body_tail.1"
CONSISTENCY_TOLERANCE_MM_PROVISIONAL = 0.5        # D2: provisional, to be justified from P0/P6 evidence
DOT_MM = 25.4 / 203                               # one printer dot at 203 dpi
PT_MM = 25.4 / 72
QR_V1_MODULES_WITH_QUIET_ZONE = 21 + 2 * renderer.MANIFEST["qr"]["quiet_zone_modules"]
QR_MIN_SIDE_MM_PROVISIONAL = 8.0                  # D7: warning only, never enforced
LABEL_HEIGHT_MAX_MM = 300                         # self-test maximum
_EPS = 1e-6


# ---------------------------------------------------------------------------------------------
# Manufacturer-limit register (section 11.5 A; code, reviewed like any code change)
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Limit:
    key: str
    conservative_mm: float
    published_ceiling_mm: float
    sources: str
    relaxable: bool


LIMITS: dict[str, Limit] = {lim.key: lim for lim in (
    Limit("roll_width_max_mm", 110, 120, "LP 46 NEO manual Appx 1.1 (110 mm) vs store listing (120 mm)", True),
    Limit("print_width_max_mm", 104, 108, "LP 46 NEO manual Appx 1.1 (104 mm) vs store listing / brochure (108 mm)",
          True),
    Limit("media_width_min_mm", 18, 18, "LP 46 NEO manual Appx 1.2", False),
    Limit("media_width_max_mm", 120, 120, "LP 46 NEO manual Appx 1.2", False),
    Limit("label_width_min_mm", 18, 18, "LP 46 NEO manual Appx 1.2", False),
    Limit("label_width_max_mm", 118, 118, "LP 46 NEO manual Appx 1.2", False),
    Limit("label_height_min_mm", 10, 10, "LP 46 NEO manual Appx 1.2", False),
    Limit("gap_min_mm", 2, 2, "LP 46 NEO manual Appx 1.2", False),
)}
RELAXABLE = tuple(k for k, lim in LIMITS.items() if lim.relaxable)


@dataclass
class Effective:
    """The limits in force. ``governing``: relaxable key -> (resolution id, value, revoked) of the
    governing resolution (latest TVS-E statement date), or absent."""
    governing: dict[str, tuple[int, float, bool]] = field(default_factory=dict)

    def value(self, key: str) -> float:
        lim = LIMITS[key]
        gov = self.governing.get(key)
        if lim.relaxable and gov is not None and not gov[2]:
            return gov[1]
        return lim.conservative_mm

    def source(self, key: str) -> str:
        gov = self.governing.get(key)
        if LIMITS[key].relaxable and gov is not None and not gov[2]:
            return f"TVS-E resolution #{gov[0]}"
        return f"conservative manual value ({LIMITS[key].sources})"

    def out(self) -> dict:
        return {k: {"value_mm": self.value(k), "conservative_mm": lim.conservative_mm,
                    "published_ceiling_mm": lim.published_ceiling_mm, "relaxable": lim.relaxable,
                    "source": self.source(k)} for k, lim in LIMITS.items()}


CONSERVATIVE = Effective()


def limits_out(eff: Effective = CONSERVATIVE) -> dict:
    return {"provisional": False, "schema": 2,
            "note": ("Printer limits from the TVS LP 46 NEO manual (conservative values where sources differ); "
                     "the consistency tolerance and the QR minimum are provisional."),
            "printer": eff.out(), "label_height_max_mm": LABEL_HEIGHT_MAX_MM,
            "consistency_tolerance_mm": {"value": CONSISTENCY_TOLERANCE_MM_PROVISIONAL, "provisional": True},
            "offset_mm": {"min": -5, "max": 5, "provisional": False},
            "qr_min_side_mm": {"value": QR_MIN_SIDE_MM_PROVISIONAL, "enforced": False,
                               "reason": "Warning only (D7); the final minimum comes from P6."}}


# ---------------------------------------------------------------------------------------------
# Value access
# ---------------------------------------------------------------------------------------------
def val(m: Measurement | None, *, upper: bool = True) -> float | None:
    if m is None:
        return None
    if m.value_mm is not None:
        return m.value_mm
    return m.value_range_mm[1] if upper else m.value_range_mm[0]


def lay(phys: PhysicalV2, key: str) -> float | None:
    v = getattr(phys.layout, key)
    return None if v is None else v.value_mm


def required_keys(phys: PhysicalV2) -> list[str]:
    """Geometry keys P0 needs (section 11.4): all except the corner radius (optional), the tail
    offset when the tail is centred, and the tail fields when there is no tail."""
    g = phys.geometry
    keys = ["tail_direction", "liner_width_mm", "body_offset_x_mm", "tag_width_mm", "tag_height_mm",
            "body_width_mm", "body_height_mm", "flag_split_mm", "split_kind", "gap_mm", "pitch_mm"]
    if g.tail_direction not in (None, "none"):
        keys += ["tail_length_mm", "tail_width_mm", "tail_alignment"]
        if g.tail_alignment != "centred":
            keys.append("tail_offset_mm")
    return [k for k in GEOMETRY_KEYS if k in keys]


def missing_required(phys: PhysicalV2) -> list[str]:
    return [k for k in required_keys(phys) if getattr(phys.geometry, k) is None]


def measurements(phys: PhysicalV2) -> dict[str, Measurement]:
    g = phys.geometry
    return {k: getattr(g, k) for k in GEOMETRY_MEASUREMENTS if getattr(g, k) is not None}


def _issue(code: str, message: str, *fields: str) -> dict:
    return {"code": code, "message": message, "fields": list(fields)}


# ---------------------------------------------------------------------------------------------
# Derived safe regions
# ---------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Rect:
    x0: float
    x1: float
    y0: float
    y1: float

    @property
    def w(self) -> float:
        return self.x1 - self.x0

    @property
    def h(self) -> float:
        return self.y1 - self.y0

    def intersects(self, o: "Rect") -> bool:
        return self.x0 < o.x1 - _EPS and o.x0 < self.x1 - _EPS and self.y0 < o.y1 - _EPS and o.y0 < self.y1 - _EPS

    def out(self) -> dict:
        return {k: round(getattr(self, k), 4) for k in ("x0", "x1", "y0", "y1")}


@dataclass(frozen=True)
class Derived:
    body: Rect
    band: Rect | None
    flags: dict[str, Rect]

    def out(self) -> dict:
        return {"geometry_model": GEOMETRY_MODEL, "body": self.body.out(),
                "band": self.band.out() if self.band else None,
                "flags": {k: r.out() for k, r in self.flags.items()}}


def _band_width(phys: PhysicalV2, *, missing_as_zero: bool) -> float | None:
    if phys.geometry.split_kind in ("fold", "unknown_line"):
        k = lay(phys, "keepout_width_mm")
        return (0.0 if missing_as_zero else None) if k is None else k
    return lay(phys, "keepout_width_mm") or 0.0      # print_boundary: an optional band


def derive(phys: PhysicalV2, *, missing_as_zero: bool = False) -> Derived | None:
    """The body, the no-print band and both flags' safe regions, or None when an input is missing.
    ``missing_as_zero`` treats missing layout choices as 0 (used only for the save-time sanity check)."""
    g = phys.geometry
    bw, bh, split = val(g.body_width_mm), val(g.body_height_mm), val(g.flag_split_mm)
    if None in (bw, bh, split) or g.split_kind is None:
        return None
    margins = {k: lay(phys, k) for k in ("margin_left_mm", "margin_right_mm", "margin_top_mm", "margin_bottom_mm")}
    if missing_as_zero:
        margins = {k: v or 0.0 for k, v in margins.items()}
    band_w = _band_width(phys, missing_as_zero=missing_as_zero)
    if None in margins.values() or band_w is None:
        return None
    y0, y1 = margins["margin_top_mm"], bh - margins["margin_bottom_mm"]
    body = Rect(0.0, bw, 0.0, bh)
    band = Rect(split - band_w / 2, split + band_w / 2, 0.0, bh) if band_w > 0 else None
    left = Rect(margins["margin_left_mm"], split - band_w / 2, y0, y1)
    right = Rect(split + band_w / 2, bw - margins["margin_right_mm"], y0, y1)
    return Derived(body, band, {"left": left, "right": right})


def box_rect(flag: Rect, box) -> Rect:
    return Rect(flag.x0 + flag.w * box.x / 100, flag.x0 + flag.w * (box.x + box.w) / 100,
                flag.y0 + flag.h * box.y / 100, flag.y0 + flag.h * (box.y + box.h) / 100)


def text_length_mm(rect: Rect, rotation: int) -> tuple[float, float]:
    """(length along the text run, height across it) of a box for its rotation."""
    return (rect.w, rect.h) if rotation in (0, 180) else (rect.h, rect.w)


def _corner_clipped(flags: dict[str, Rect], body: Rect, r: float) -> bool:
    corners = [(flags["left"].x0, flags["left"].y0, body.x0, body.y0), (flags["left"].x0, flags["left"].y1, body.x0, body.y1),
               (flags["right"].x1, flags["right"].y0, body.x1, body.y0), (flags["right"].x1, flags["right"].y1, body.x1, body.y1)]
    for px, py, cx, cy in corners:
        dx, dy = abs(px - cx), abs(py - cy)                     # distance from the body's corner
        if dx < r and dy < r and (r - dx) ** 2 + (r - dy) ** 2 > r * r + _EPS:
            return True
    return False


# ---------------------------------------------------------------------------------------------
# Save-time rules (section 11.4): errors block saving, warnings do not
# ---------------------------------------------------------------------------------------------
def _tail_axis(g) -> tuple[str, str, str] | None:
    if g.tail_direction in ("+x", "-x"):
        return "body_width_mm", "tag_width_mm", "body_height_mm"
    if g.tail_direction in ("+y", "-y"):
        return "body_height_mm", "tag_height_mm", "body_width_mm"
    return None


def consistency_issues(phys: PhysicalV2) -> list[dict]:
    """D2 consistency (warnings at save, blockers at P0)."""
    g, tol, out = phys.geometry, CONSISTENCY_TOLERANCE_MM_PROVISIONAL, []
    axis = _tail_axis(g)
    if axis is not None:
        body_k, tag_k, _ = axis
        body, tag, tail = val(getattr(g, body_k)), val(getattr(g, tag_k)), val(g.tail_length_mm)
        if None not in (body, tag, tail) and abs(body + tail - tag) > tol + _EPS:
            out.append(_issue("tail_length_mismatch",
                              f"Body + tail ({body + tail:g} mm) and the complete tag ({tag:g} mm) differ by more than "
                              f"the provisional {tol:g} mm tolerance.", body_k, "tail_length_mm", tag_k))
    h, gap, pitch = val(g.tag_height_mm), val(g.gap_mm), val(g.pitch_mm)
    if None not in (h, gap, pitch) and abs(h + gap - pitch) > tol + _EPS:
        out.append(_issue("pitch_mismatch",
                          f"Tag height + gap ({h + gap:g} mm) and the pitch ({pitch:g} mm) differ by more than the "
                          f"provisional {tol:g} mm tolerance.", "tag_height_mm", "gap_mm", "pitch_mm"))
    return out


def _span(phys: PhysicalV2) -> float | None:
    bw = val(phys.geometry.body_width_mm)
    if bw is None:
        return None
    return bw - (lay(phys, "margin_left_mm") or 0.0) - (lay(phys, "margin_right_mm") or 0.0)


def limit_issues(phys: PhysicalV2, eff: Effective) -> list[dict]:
    """Checks against limits a resolution can move (re-evaluated at P0 and on every print)."""
    out, g = [], phys.geometry
    liner = val(g.liner_width_mm)
    roll = eff.value("roll_width_max_mm")
    if liner is not None and liner > roll + _EPS:
        out.append(_issue("roll_width_exceeded",
                          f"The liner ({liner:g} mm) exceeds the effective maximum roll width ({roll:g} mm, "
                          f"{eff.source('roll_width_max_mm')}): confirmation is blocked unless a documented TVS-E "
                          "limit resolution applies.", "liner_width_mm"))
    span, pmax = _span(phys), eff.value("print_width_max_mm")
    if span is not None and span > pmax + _EPS:
        out.append(_issue("print_width_exceeded",
                          f"The printable span ({span:g} mm) exceeds {pmax:g} mm, the maximum print width "
                          f"({eff.source('print_width_max_mm')}).", "body_width_mm"))
    return out


def save_check(phys: PhysicalV2, eff: Effective, template=None) -> tuple[dict[str, str], list[dict]]:
    """(field errors by dotted path, warnings). Only values that are present are checked."""
    g, errors, warnings = phys.geometry, {}, []
    G, L = "physical.geometry.", "physical.layout."

    def err(key: str, msg: str, prefix: str = G):
        errors.setdefault(prefix + key, msg)

    liner, tw, th = val(g.liner_width_mm), val(g.tag_width_mm), val(g.tag_height_mm)
    bw, bh, off = val(g.body_width_mm), val(g.body_height_mm), val(g.body_offset_x_mm)
    if liner is not None and not 18 - _EPS <= liner <= 120 + _EPS:
        err("liner_width_mm", "The liner width must be between 18 and 120 mm (TVS LP 46 NEO media width).")
    if tw is not None and not 18 - _EPS <= tw <= 118 + _EPS:
        err("tag_width_mm", "The tag width across the print head must be between 18 and 118 mm (TVS LP 46 NEO).")
    if th is not None and th < 10 - _EPS:
        err("tag_height_mm", "Tag height in the feed direction must be at least 10 mm (TVS LP 46 NEO).")
    elif th is not None and th > LABEL_HEIGHT_MAX_MM + _EPS:
        err("tag_height_mm", f"Tag height in the feed direction must be at most {LABEL_HEIGHT_MAX_MM} mm.")
    gap = val(g.gap_mm)
    if gap is not None and phys.printer.media_detection == "gap" and gap < 2 - _EPS:
        err("gap_mm", "The gap must be at least 2 mm for gap detection (TVS LP 46 NEO).")
    if None not in (off, tw, liner) and off + tw > liner + _EPS:
        err("body_offset_x_mm", "The body offset plus the tag width exceed the liner width.")
    if None not in (bw, tw) and bw > tw + _EPS:
        err("body_width_mm", "The body cannot be wider than the complete tag.")
    if None not in (bh, th) and bh > th + _EPS:
        err("body_height_mm", "The body cannot be taller than the complete tag.")
    for issue in limit_issues(phys, eff):
        if issue["code"] == "print_width_exceeded":
            err("body_width_mm", issue["message"])
        else:
            warnings.append(issue)

    # Tail
    tail_keys = ("tail_length_mm", "tail_width_mm", "tail_offset_mm", "tail_alignment")
    if g.tail_direction == "none":
        for k in tail_keys:
            if getattr(g, k) is not None:
                err(k, "There is no tail (tail direction 'none'): leave the tail fields empty.")
    axis = _tail_axis(g)
    if axis is not None:
        cross = val(getattr(g, axis[2]))
        tl, tw_ = val(g.tail_width_mm), val(g.tail_offset_mm)
        if None not in (cross, tl) and tl > cross + _EPS:
            err("tail_width_mm", "The tail cannot be wider than the body across the tail.")
        if g.tail_alignment == "centred" and g.tail_offset_mm is not None:
            err("tail_offset_mm", "A centred tail has no offset: leave it empty (it is derived).")
        if g.tail_alignment == "offset" and None not in (cross, tl, tw_) and tw_ + tl > cross + _EPS:
            err("tail_offset_mm", "The tail offset plus the tail width fall outside the body.")
    warnings += consistency_issues(phys)

    # Split, band and regions
    split = val(g.flag_split_mm)
    if g.split_kind == "unknown_line" and split is None:
        err("split_kind", "An unknown line needs its position: enter the flag split.")
    if None not in (split, bw) and not 0 < split < bw:
        err("flag_split_mm", "The flag split must lie inside the body (measured from the body's left edge).")
    keep = phys.layout.keepout_width_mm
    if keep is not None and keep.value_mm <= 0:
        errors.setdefault(L + "keepout_width_mm", "The keep-out width must be greater than 0 mm.")
    if g.split_kind in ("fold", "unknown_line") and keep is None:
        warnings.append(_issue("keepout_missing", "The keep-out width around the line is not chosen yet: printing "
                               "(including TEST ONLY) is refused until it is.", "keepout_width_mm"))
    if None not in (split, bw) and keep is not None and keep.value_mm > 0:
        if split - keep.value_mm / 2 <= _EPS or split + keep.value_mm / 2 >= bw - _EPS:
            errors.setdefault(L + "keepout_width_mm", "The keep-out band must lie wholly inside the body.")
    d = derive(phys, missing_as_zero=True)
    if d is not None and not errors:
        empty = [k for k, r in d.flags.items() if r.w <= _EPS or r.h <= _EPS]
        if empty:
            errors.setdefault(L.rstrip("."), "The margins and keep-out leave no printable area on the "
                              + " and ".join(empty) + " flag.")
    # Readings evidence
    for k, m in measurements(phys).items():
        s = m.method.samples_mm if m.method else None
        if s and max(s) - min(s) > CONSISTENCY_TOLERANCE_MM_PROVISIONAL + _EPS:
            warnings.append(_issue("readings_spread", f"The readings for {k} spread by {max(s) - min(s):g} mm, more "
                                   "than the provisional tolerance: recorded as stock-variation evidence.", k))
        if m.method and m.method.intervals is not None and m.method.intervals < 5:
            warnings.append(_issue("few_intervals", f"{k}: measure across at least 5 labels for a reliable value.", k))
    # Sensor
    sensor = val(phys.printer.sensor_position_mm)
    if None not in (sensor, off, bw) and not off - _EPS <= sensor <= off + bw + _EPS:
        warnings.append(_issue("sensor_position", "The sensor is over a liner margin or the tail band, not the "
                               "body.", "sensor_position_mm"))
    # Numbered positions (slots.py): errors block saving
    full = derive(phys)
    if template is not None:
        from app.modules.tag_print import catalog, slots      # local imports: both import this module
        slot_errors, slot_warnings = slots.check(template, full, {k: f.label for k, f in catalog.BY_KEY.items()})
        for path, msg in slot_errors.items():
            errors.setdefault(path, msg)
        warnings += [_issue(w["code"], w["message"], *w["fields"]) for w in slot_warnings]
    # Template on the derived flags (warnings only)
    if full is not None and template is not None:
        qr = template.fields.qr_code
        if qr.enabled:
            r = box_rect(full.flags[qr.flag], qr)
            if abs(r.w - r.h) > DOT_MM + _EPS:
                warnings.append(_issue("qr_not_square", f"The QR box is {r.w:.2f} x {r.h:.2f} mm: QR modules must be "
                                       "square.", "qr_code"))
            if min(r.w, r.h) < QR_MIN_SIDE_MM_PROVISIONAL - _EPS:
                warnings.append(_issue("qr_below_provisional_minimum", f"The QR box side ({min(r.w, r.h):.2f} mm) is "
                                       f"below the provisional {QR_MIN_SIDE_MM_PROVISIONAL:g} mm minimum (not "
                                       "enforced; P6 sets the final minimum).", "qr_code"))
    return errors, warnings


# ---------------------------------------------------------------------------------------------
# P0 blockers (beyond provenance, which physical.py checks) and the print-time geometric fit
# ---------------------------------------------------------------------------------------------
def p0_blockers(phys: PhysicalV2, eff: Effective) -> list[dict]:
    out = []
    missing = missing_required(phys)
    if missing:
        out.append(_issue("physical_measurements_incomplete", "Required measurements are missing: "
                          + ", ".join(missing) + ".", *missing))
    out += limit_issues(phys, eff)
    out += consistency_issues(phys)
    return out


def geometric_fit(cfg, eff: Effective) -> list[dict]:
    """Section 15.2 A: configuration-level print blockers, for TEST ONLY and real labels alike
    (``tag_print_layout_invalid``). Missing or invalid layout choices are blockers too."""
    phys, tpl = cfg.physical, cfg.template
    out = []
    keys = ["margin_left_mm", "margin_right_mm", "margin_top_mm", "margin_bottom_mm"]
    if phys.geometry.split_kind in ("fold", "unknown_line"):
        keys.append("keepout_width_mm")
    missing = [k for k in keys if getattr(phys.layout, k) is None]
    if missing:
        out.append(_issue("layout_input_missing", "Layout choices are not set: " + ", ".join(missing) + ".", *missing))
        return out
    d = derive(phys)
    if d is None:
        return [_issue("layout_region_undefined", "The safe printable regions cannot be derived.")]
    if d.band is not None and (d.band.x0 <= _EPS or d.band.x1 >= d.body.x1 - _EPS):
        out.append(_issue("keepout_outside_body", "The keep-out band does not lie wholly inside the body.",
                          "keepout_width_mm"))
    empty = [k for k, r in d.flags.items() if r.w <= _EPS or r.h <= _EPS]
    if empty:
        return out + [_issue("layout_region_empty", "No printable area is left on the " + " and ".join(empty)
                             + " flag.", "margin_left_mm", "margin_right_mm", "keepout_width_mm")]
    out += limit_issues(phys, eff)
    r = val(phys.geometry.corner_radius_mm)
    if r and _corner_clipped(d.flags, d.body, r):
        out.append(_issue("corner_clipped", f"A safe region's corner lies inside the {r:g} mm corner rounding.",
                          "corner_radius_mm", "margin_left_mm", "margin_top_mm"))
    from app.modules.tag_print import catalog, slots          # local imports: both import this module
    slot_errors, _ = slots.check(tpl, d, {k: f.label for k, f in catalog.BY_KEY.items()})
    for path, msg in slot_errors.items():
        out.append(_issue("position_invalid", msg, path.split(".")[2]))
    line_factor = renderer.MANIFEST["fit"]["line_factor"]
    min_pt, min_dots = phys.printer.min_legible_pt, phys.printer.min_qr_module_dots
    rects = {}
    for key, box in tpl.fields:
        if not box.enabled:
            continue
        rect = rects[key] = box_rect(d.flags[box.flag], box)
        if d.band is not None and rect.intersects(d.band):
            out.append(_issue("box_in_keepout", f"{key} intersects the keep-out band.", key))
        if key == "qr_code":
            if abs(rect.w - rect.h) > DOT_MM + _EPS:
                out.append(_issue("qr_not_square", f"The QR box ({rect.w:.2f} x {rect.h:.2f} mm) is not square "
                                  "within one printer dot.", key))
            if min_dots is not None and min(rect.w, rect.h) / QR_V1_MODULES_WITH_QUIET_ZONE < min_dots * DOT_MM - _EPS:
                out.append(_issue("qr_module_too_small", f"The QR box cannot hold version 1 at {min_dots} dots per "
                                  "module.", key))
            continue
        _, across = text_length_mm(rect, box.rotation)
        if box.size_pt * PT_MM * line_factor > across + _EPS:
            out.append(_issue("text_box_too_small", f"{key}: one line of {box.size_pt:g} pt needs "
                              f"{box.size_pt * PT_MM * line_factor:.2f} mm, the box gives {across:.2f} mm.", key))
        if min_pt is not None and box.size_pt < min_pt - _EPS:
            out.append(_issue("below_min_legible_size", f"{key}: {box.size_pt:g} pt is below the minimum legible "
                              f"size proven at P6 ({min_pt:g} pt).", key))
    on = list(rects.items())
    for i, (ka, a) in enumerate(on):
        for kb, b in on[i + 1:]:
            if getattr(tpl.fields, ka).flag == getattr(tpl.fields, kb).flag and a.intersects(b):
                out.append(_issue("fields_overlap", f"{ka} and {kb} overlap.", ka, kb))
    return out


# ---------------------------------------------------------------------------------------------
# D8 owner-baseline decision record (section 11.8): hashes only, verification only
# ---------------------------------------------------------------------------------------------
def _cj(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def baseline_hash(m: Measurement) -> str:
    body = ({"value_range_mm": m.value_range_mm, "unit": m.unit} if m.value_range_mm is not None
            else {"value_mm": m.value_mm, "unit": m.unit})
    return hashlib.sha256(_cj(body).encode("utf-8")).hexdigest()


OWNER_BASELINE_DECISIONS: dict[str, dict[str, str]] = {"D8": {
    "tag_width_mm": "b62cb0e97eee18758d6e39225fd1ccbeef2e16a548b5d37a1b8e28ac5e9fe621",
    "tag_height_mm": "70aa42badfa8bbc1001a8b88d11c282ba5dc29fc5f820cba4937072915dc3cb1",
    "liner_width_mm": "72345536044909964bf52d15789d3197208bf8c5237641ec2e1680cdf8823c39",
    "body_offset_x_mm": "1c3f5f20c328ffa932b9cee85a9ec09b3415a4393619229222bc7828096922a4",
    "body_width_mm": "0a565c620196f0b360b4292e5e97694e2c67d14b0743c64be40a27ca8b772d31",
    "body_height_mm": "70aa42badfa8bbc1001a8b88d11c282ba5dc29fc5f820cba4937072915dc3cb1",
    "tail_length_mm": "50fa24762e8190bab74687e2d365c96e7fec4e09b75b7c40350d3a3b807c03b2",
    "tail_width_mm": "284d6030fcdf9d4d75ed74b62b4bf620a58e6075c72a48738f2715a7ed29ece5",
    "flag_split_mm": "1b38acd5767430aaf600b77c285505c717e1730fecd60a32376de8daf6667701",
    "corner_radius_mm": "55ac54f4306fdf5fe227c31ccfa4316e1d4459f77f3df349ac3b785a0e01f442",
    "gap_mm": "42cee404b844de88a3b44ff3cbcba0ebaf83fe760d0dc26abb1113e2457aa2bc",
    "pitch_mm": "cdff95e7f1ccbe80c2d390659c7ad59f60b1d167f6f6028002deb56c0ff2e6a6",
    # An enum has no provenance status, so it is never an eligibility input; recorded for completeness.
    "tail_alignment": "b80bf56592afac9818890c37596fa129fb08a7a106d962d63fe02b475ad78de8",
}}


def baseline_complete(phys: PhysicalV2, decision_ref: str = "D8") -> bool:
    """Every measurement of the decision record is present and matches it (``baseline_matches``):
    the owner-approved stock is recorded. From then on the geometry is locked (``service.save``)."""
    record = OWNER_BASELINE_DECISIONS.get(decision_ref, {})
    keys = [k for k in record if k in GEOMETRY_MEASUREMENTS]
    return bool(keys) and all(getattr(phys.geometry, k) is not None
                              and baseline_matches(decision_ref, k, getattr(phys.geometry, k)) for k in keys)


def baseline_matches(decision_ref: str, key: str, m: Measurement) -> bool:
    """An estimated value is owner-approved only if it is a photo estimate with no stated accuracy
    whose key and value hash exactly match the decision record."""
    record = OWNER_BASELINE_DECISIONS.get(decision_ref, {})
    method = m.method
    return (m.status == "estimated" and method is not None and method.instrument == "photo_estimate"
            and method.accuracy_mm is None and key in record and record[key] == baseline_hash(m))
