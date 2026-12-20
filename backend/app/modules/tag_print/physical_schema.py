"""Physical settings of configuration schema 2 (P0 V2 design, sections 11.1-11.3 and 11.6).

Schema 2 replaces the V1 ``physical`` block (label width, height, flag split, gap and offsets,
whose geometry was never defined) with three blocks that are invalidated differently:

* ``geometry`` - the die-cut tag stock: every quantity is a *measurement object* carrying its
  value, unit and provenance (``measured`` / ``estimated`` / ``unconfirmed``, instrument,
  accuracy, readings). Fingerprinted for P0 (F1v values, F1e evidence) and, through F1v, for P6.
* ``layout`` - the owner-selected safe margins and fold keep-out: *layout choices* with a
  rationale, never measurements. Fingerprinted for P6 (F2) only.
* ``printer`` - the printer unit and its settings. Fingerprinted for P6 (F2) only.

Nothing is pre-filled: unknown is ``None`` and no tag size is assumed anywhere. Validation here is
per object (types, decimals, provenance rules, readings-derived values). Cross-field rules (section
11.4) live in ``geometry.py``. ``recorded_by_user_id`` / ``recorded_at`` and
``selected_by_user_id`` / ``selected_at`` are server stamps: whatever the client sends is replaced
by ``service.save``.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_serializer, model_validator

MEASURED_INSTRUMENTS = ("digital_calliper", "vernier_calliper", "steel_ruler", "tape", "other")
Instrument = Literal["digital_calliper", "vernier_calliper", "steel_ruler", "tape", "photo_estimate", "other"]
Status = Literal["measured", "estimated", "unconfirmed"]

OFFSET_MAX_MM = 5                        # Design v5 C-8 (approved), unchanged from schema 1
NOTE_MAX = 200
RATIONALE_MIN, RATIONALE_MAX = 10, 500
TEXT_MAX = 64
SAMPLES_MAX = 50
PRINTER_MODEL = "TVS LP 46 NEO"          # fixed hardware (section 11.5 B2)

GEOMETRY_MEASUREMENTS = ("liner_width_mm", "body_offset_x_mm", "tag_width_mm", "tag_height_mm", "body_width_mm",
                         "body_height_mm", "tail_length_mm", "tail_width_mm", "tail_offset_mm", "corner_radius_mm",
                         "flag_split_mm", "gap_mm", "pitch_mm")
GEOMETRY_ENUMS = ("tail_direction", "tail_alignment", "split_kind")
GEOMETRY_KEYS = ("tail_direction", "liner_width_mm", "body_offset_x_mm", "tag_width_mm", "tag_height_mm",
                 "body_width_mm", "body_height_mm", "tail_length_mm", "tail_width_mm", "tail_offset_mm",
                 "tail_alignment", "corner_radius_mm", "flag_split_mm", "split_kind", "gap_mm", "pitch_mm")
LAYOUT_KEYS = ("margin_left_mm", "margin_right_mm", "margin_top_mm", "margin_bottom_mm", "keepout_width_mm")
RANGE_ALLOWED = ("corner_radius_mm",)    # an estimated range is only meaningful for the corner radius (r6)

_EPS = 1e-6


def decimals(v: float, places: int, what: str) -> float:
    scaled = v * 10 ** places
    if abs(scaled - round(scaled)) > _EPS:
        raise ValueError(f"{what} can have at most {places} decimal place{'s' if places > 1 else ''}")
    return round(v, places)


def _length(v: float | None, what: str, places: int = 2) -> float | None:
    if v is None:
        return None
    v = decimals(v, places, what)
    if v < 0:
        raise ValueError(f"{what} cannot be negative")
    return v


def _text(v: str | None, what: str, max_len: int) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if not v.isprintable():
        raise ValueError(f"{what} can only contain printable characters")
    if len(v) > max_len:
        raise ValueError(f"{what} must be at most {max_len} characters")
    return v or None


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Method(_Strict):
    instrument: Instrument | None = None
    accuracy_mm: float | None = None
    samples_mm: list[float] | None = Field(default=None, max_length=SAMPLES_MAX)
    span_mm: float | None = None
    intervals: int | None = Field(default=None, ge=1, le=1000)
    note: str | None = None

    @field_validator("accuracy_mm")
    @classmethod
    def _accuracy(cls, v):
        return _length(v, "Accuracy", 3)

    @field_validator("samples_mm")
    @classmethod
    def _samples(cls, v):
        if v is None:
            return None
        if not v:
            raise ValueError("readings cannot be an empty list (leave them out instead)")
        return [_length(s, "Each reading") for s in v]

    @field_validator("span_mm")
    @classmethod
    def _span(cls, v):
        return _length(v, "Span")

    @field_validator("note")
    @classmethod
    def _note(cls, v):
        return _text(v, "Note", NOTE_MAX)


class Measurement(_Strict):
    """A measured quantity with its provenance (section 11.2)."""
    value_mm: float | None = None
    value_range_mm: list[float] | None = Field(default=None, min_length=2, max_length=2)
    unit: Literal["mm"]
    status: Status
    method: Method | None = None
    recorded_by_user_id: int | None = None          # server stamp
    recorded_at: str | None = None                  # server stamp

    @field_validator("value_mm")
    @classmethod
    def _value(cls, v):
        return _length(v, "Value")

    @field_validator("value_range_mm")
    @classmethod
    def _range(cls, v):
        if v is None:
            return None
        lo, hi = (_length(x, "Range bound") for x in v)
        if lo > hi:
            raise ValueError("the range's first bound must not exceed the second")
        return [lo, hi]

    @model_validator(mode="after")
    def _provenance(self):
        m = self.method
        instrument = m.instrument if m else None
        if self.status == "measured" and instrument not in MEASURED_INSTRUMENTS:
            raise ValueError("a measured value needs the instrument it was measured with (not a photo estimate)")
        if instrument == "photo_estimate" and self.status != "estimated":
            raise ValueError("a photo estimate can only have the status 'estimated'")
        if self.value_range_mm is not None:
            if self.status != "estimated":
                raise ValueError("only an estimated value can be given as a range")
            if self.value_mm is not None:
                raise ValueError("give either a value or a range, not both")
            if m and (m.samples_mm or m.span_mm is not None or m.intervals is not None):
                raise ValueError("a range cannot be combined with readings")
        # Values derived from their own evidence (D2, r3): never diverge from the readings.
        if m and (m.span_mm is None) != (m.intervals is None):
            raise ValueError("give both the span and the number of intervals, or neither")
        derived: float | None = None
        if m and m.span_mm is not None:
            derived = round(m.span_mm / m.intervals, 2)
        if m and m.samples_mm:
            mean = round(sum(m.samples_mm) / len(m.samples_mm), 2)
            if derived is not None and abs(mean - derived) > _EPS:
                raise ValueError(f"the readings' mean ({mean:g}) differs from span / intervals ({derived:g})")
            derived = mean
        if derived is not None:
            if self.value_mm is not None and abs(self.value_mm - derived) > _EPS:
                raise ValueError(f"the value must equal the one derived from the readings ({derived:g} mm)")
            self.value_mm = derived
        if self.value_mm is None and self.value_range_mm is None:
            raise ValueError("a value (or readings) is required; leave the whole measurement empty if unknown")
        return self


class Geometry(_Strict):
    tail_direction: Literal["+x", "-x", "+y", "-y", "none"] | None = None
    liner_width_mm: Measurement | None = None
    body_offset_x_mm: Measurement | None = None
    tag_width_mm: Measurement | None = None
    tag_height_mm: Measurement | None = None
    body_width_mm: Measurement | None = None
    body_height_mm: Measurement | None = None
    tail_length_mm: Measurement | None = None
    tail_width_mm: Measurement | None = None
    tail_offset_mm: Measurement | None = None
    tail_alignment: Literal["centred", "offset"] | None = None
    corner_radius_mm: Measurement | None = None
    flag_split_mm: Measurement | None = None
    split_kind: Literal["fold", "print_boundary", "unknown_line"] | None = None   # unknown_line: O-7 (r11)
    gap_mm: Measurement | None = None
    pitch_mm: Measurement | None = None

    @model_validator(mode="after")
    def _ranges(self):
        for key in GEOMETRY_MEASUREMENTS:
            m = getattr(self, key)
            if m is not None and m.value_range_mm is not None and key not in RANGE_ALLOWED:
                raise ValueError(f"{key}: only the corner radius can be given as a range")
        return self


class LayoutInput(_Strict):
    """An owner-selected layout choice (section 11.6): never measured, never estimated.

    ``approval`` (P5 layout editor): ``candidate`` (the default; a proposed value awaiting the
    owner's review) or ``owner_approved``. Only the designated owner can save ``owner_approved``
    (``service.save``); changing an approved value makes it a candidate again unless the owner
    saves it. A candidate is left out of the stored JSON, so earlier versions are unchanged."""
    value_mm: float
    unit: Literal["mm"]
    kind: Literal["layout_input"]
    rationale: str
    approval: Literal["candidate", "owner_approved"] = "candidate"
    selected_by_user_id: int | None = None          # server stamp
    selected_at: str | None = None                  # server stamp

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        data = handler(self)
        if data.get("approval") == "candidate":
            data.pop("approval", None)
        return data

    @field_validator("value_mm")
    @classmethod
    def _value(cls, v):
        return _length(v, "Value")

    @field_validator("rationale")
    @classmethod
    def _rationale(cls, v):
        v = _text(v, "Rationale", RATIONALE_MAX) or ""
        if len(v) < RATIONALE_MIN:
            raise ValueError(f"a rationale of at least {RATIONALE_MIN} characters is required")
        return v


class Layout(_Strict):
    margin_left_mm: LayoutInput | None = None
    margin_right_mm: LayoutInput | None = None
    margin_top_mm: LayoutInput | None = None
    margin_bottom_mm: LayoutInput | None = None
    keepout_width_mm: LayoutInput | None = None


class Printer(_Strict):
    printer_serial: str | None = None
    printer_model: str | None = None
    printer_firmware: str | None = None
    media_detection: Literal["gap", "black_mark", "continuous"] | None = None
    print_method: Literal["direct_thermal", "thermal_transfer"] | None = None
    sensor_position_mm: Measurement | None = None
    page_basis: Literal["tag", "liner"] | None = None
    print_rotation_deg: Literal[0, 180] | None = None
    min_legible_pt: float | None = Field(default=None, ge=1, le=24)
    min_qr_module_dots: int | None = Field(default=None, ge=1, le=20)
    offset_x_mm: float
    offset_y_mm: float

    @field_validator("printer_serial", "printer_firmware")
    @classmethod
    def _plain(cls, v, info):
        return _text(v, "Printer serial" if info.field_name == "printer_serial" else "Printer firmware", TEXT_MAX)

    @field_validator("printer_model")
    @classmethod
    def _model(cls, v):
        v = _text(v, "Printer model", TEXT_MAX)
        if v is not None and v != PRINTER_MODEL:
            raise ValueError(f"the printer model must be '{PRINTER_MODEL}' (the shop's fixed hardware)")
        return v

    @field_validator("min_legible_pt")
    @classmethod
    def _pt(cls, v):
        return None if v is None else decimals(v, 1, "Minimum legible size")

    @field_validator("offset_x_mm", "offset_y_mm")
    @classmethod
    def _offset(cls, v):
        v = decimals(v, 2, "Printer offset")
        if not -OFFSET_MAX_MM <= v <= OFFSET_MAX_MM:
            raise ValueError(f"printer offset must be between {-OFFSET_MAX_MM} and {OFFSET_MAX_MM} mm")
        return v


class PhysicalV2(_Strict):
    geometry: Geometry
    layout: Layout
    printer: Printer


def default_physical() -> dict:
    """Schema-2 physical block with nothing known. No size is assumed (no 100 x 15 anywhere)."""
    return {"geometry": {k: None for k in GEOMETRY_KEYS},
            "layout": {k: None for k in LAYOUT_KEYS},
            "printer": {"printer_serial": None, "printer_model": None, "printer_firmware": None,
                        "media_detection": None, "print_method": None, "sensor_position_mm": None,
                        "page_basis": None, "print_rotation_deg": None, "min_legible_pt": None,
                        "min_qr_module_dots": None, "offset_x_mm": 0.0, "offset_y_mm": 0.0}}
