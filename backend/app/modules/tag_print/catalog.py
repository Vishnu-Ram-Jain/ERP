"""Tag Print Configuration: field catalogue, approved default template and validation.

Design v5 (owner approvals 2026-12-16), Tag Printing P3. Independent of the Bill Print
Configuration (app/modules/print_settings): nothing here reads or writes its settings.

A configuration is one JSON document with three parts:

* ``template`` - the visual template: for every catalogue field its on/off state, flag,
  position and size (percent of the flag area, one decimal place), rotation, and for text
  fields caption, font, size, bold, italic and alignment; for the QR Code its error level.
  ``slot`` (optional, P5 layout editor) is the numbered position the field occupies
  (``slots.py``); a stored field without a position is placed freely, as before.
  Restore Defaults replaces this part only (``DEFAULT_TEMPLATE``).
* ``shop`` - the Shop Code text (blank by default; never assumed).
* ``physical`` - schema 1: label width, height, flag split, gap and printer offsets (geometry never
  defined; rows stay readable but can no longer be saved or printed). Schema 2 (P0 V2 design,
  ``physical_schema.py``): the measured tag geometry with provenance, the owner's layout choices
  and the printer block. Unknown until the shop's measurements (P0): nothing is pre-filled.

Schemas (P0 V2 design section 12): stored versions keep their own ``schema``. Schema-1 rows are
never rewritten and validate through the frozen ``TagPrintConfigV1``; new saves are schema 2 only
(``config_schema_outdated`` otherwise). ``parse`` reads either.

The default coordinates are a PROVISIONAL draft (two flags, the eight approved default fields).
They are not printer-calibrated: the final values are set against the measured label (P0) and
approved before printer acceptance (P6).

What each field prints (P4) comes from existing data only. MRP prints the item's Sale Rate
(``products.sale_price``; owner decision 2026-12-17, P4a, superseding D1), formatted only and never
substituted by any other price or cost. Size is not in the catalogue (P2 is not approved).
"""
import hashlib
import json
from dataclasses import dataclass
from typing import Literal

from pydantic import (BaseModel, ConfigDict, Field, ValidationError as PydanticValidationError, field_validator,
                      model_serializer, model_validator)

from app.core.exceptions import ValidationError
from app.modules.tag_print import physical_schema
from app.modules.tag_print.physical_schema import PhysicalV2

CONFIG_SCHEMA = 2                        # new saves; schema 1 is read-only history
LEGACY_SCHEMA = 1

# ---------------------------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CatalogField:
    key: str
    label: str
    kind: Literal["qr", "text"]
    default_enabled: bool
    default_caption: str
    has_source: bool
    source: str


# Order = the order shown in the editor. The first eight are the approved default-on fields.
CATALOG: tuple[CatalogField, ...] = (
    CatalogField("qr_code", "QR Code", "qr", True, "", True, "The item's Tag Number, exactly as stored"),
    CatalogField("shop_code", "Shop Code", "text", True, "", True, "Shop Code text of this configuration"),
    CatalogField("product", "Product", "text", True, "", True, "Category name"),
    CatalogField("pcs", "Pcs", "text", True, "Pcs", True, "The item's stored Pcs"),
    CatalogField("tag_number", "Tag No.", "text", True, "", True, "The item's Tag Number, exactly as stored"),
    CatalogField("subproduct", "Subproduct", "text", True, "", True, "Subcategory name"),
    CatalogField("mrp", "MRP", "text", True, "MRP", True,
                 "The item's Sale Rate (Sale Piece Price on Piece-line items), as stored, e.g. ₹1,234.50; "
                 "0.00 prints as ₹0.00; not printed when the Sale Rate is not set"),
    CatalogField("gross_wt", "Gross Wt.", "text", True, "G.Wt", True, "The item's stored Gross Wt. (g, 3 decimals)"),
    CatalogField("net_wt", "Net Wt.", "text", False, "N.Wt", True, "The item's stored Net Wt. (g, 3 decimals)"),
    CatalogField("purity", "Purity", "text", False, "Purity", True, "Purity label"),
    CatalogField("item_name", "Item Name", "text", False, "", True, "The item's name"),
    CatalogField("section", "Section", "text", False, "", True, "Section name"),
    CatalogField("huid", "HUID", "text", False, "HUID", True, "The item's HUID"),
)
BY_KEY = {f.key: f for f in CATALOG}
FIELD_KEYS = tuple(f.key for f in CATALOG)

# ---------------------------------------------------------------------------------------------
# Limits (C-4 .. C-8)
# ---------------------------------------------------------------------------------------------
FONTS = ("sans", "serif", "mono")
SIZE_PT_MIN, SIZE_PT_MAX = 4, 24
CAPTION_MAX = 20
SHOP_CODE_MAX = 12
OFFSET_MAX_MM = 5                      # approved in Design v5 (C-8)

# ---- PROVISIONAL physical limits -------------------------------------------------------------
# NOT business rules and NOT the TVS LP 46 NEO's specification: sanity bounds only, until the
# shop's label measurements (P0) and the printer acceptance test (P6). They live here and nowhere
# else (no database constraint: the physical settings are stored inside the JSON snapshot), so the
# real values replace them by editing this block, with no migration. Every refusal and the
# Settings API (``limits``) say they are provisional.
#
# No label geometry is assumed: in particular, which edge ``flag_split_mm`` is measured along and
# how the two flags sit on the label are unknown until P0, so ``flag_split_mm`` is only checked as
# a positive distance and is never compared with the width or height.
PROVISIONAL_PHYSICAL_LIMITS: dict[str, tuple[float, float]] = {
    "label_width_mm": (5, 120),
    "label_height_mm": (5, 300),
    "flag_split_mm": (0.01, 300),
    "gap_mm": (0, 20),
}
# Minimum QR side (C-6): 29 modules (version 1 + quiet zone) at 2 dots of 203 dpi is about 7.3 mm.
# PROVISIONAL and NOT ENFORCED: converting the QR box (percent of a flag) to millimetres needs the
# flag geometry, which is not confirmed. To be enforced, with the measured value, after P0/P6.
QR_MIN_SIDE_MM_PROVISIONAL = 8.0
QR_MIN_SIDE_ENFORCED = False

_EPS = 1e-9


def _decimals(v: float, places: int, what: str) -> float:
    scaled = v * 10 ** places
    if abs(scaled - round(scaled)) > 1e-6:
        raise ValueError(f"{what} can have at most {places} decimal place{'s' if places > 1 else ''}")
    return round(v, places)


def _printable(v: str, what: str) -> str:
    v = v.strip()
    if not v.isprintable():
        raise ValueError(f"{what} can only contain printable characters")
    return v


class _Strict(BaseModel):
    # strict: no "5" -> 5 or "true" -> True coercion; no NaN/Infinity; unknown keys refused.
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class BoxField(_Strict):
    enabled: bool
    flag: Literal["left", "right"]
    x: float = Field(ge=0, le=100)
    y: float = Field(ge=0, le=100)
    w: float = Field(gt=0, le=100)
    h: float = Field(gt=0, le=100)
    rotation: Literal[0, 90, 180, 270]
    # The numbered position (slots.py). Optional: versions saved before the layout editor have
    # none, and their stored JSON is unchanged (``slot`` is left out of the dump when None).
    slot: int | None = Field(default=None, ge=1, le=99)

    @model_serializer(mode="wrap")
    def _dump(self, handler):
        data = handler(self)
        if data.get("slot") is None:
            data.pop("slot", None)
        return data

    @field_validator("x", "y", "w", "h")
    @classmethod
    def _one_decimal(cls, v: float) -> float:
        return _decimals(v, 1, "Positions and sizes")

    @model_validator(mode="after")
    def _inside_flag(self):
        if self.x + self.w > 100 + _EPS or self.y + self.h > 100 + _EPS:
            raise ValueError("the box must fit inside its flag (x + w and y + h at most 100)")
        return self


class QrField(BoxField):
    error_level: Literal["L", "M", "Q", "H"]


class TextField(BoxField):
    caption: str = Field(max_length=CAPTION_MAX)
    font: Literal[FONTS]  # type: ignore[valid-type]
    size_pt: float = Field(ge=SIZE_PT_MIN, le=SIZE_PT_MAX)
    bold: bool
    italic: bool
    align: Literal["left", "center", "right"]

    @field_validator("caption")
    @classmethod
    def _caption(cls, v: str) -> str:
        return _printable(v, "The caption")

    @field_validator("size_pt")
    @classmethod
    def _size(cls, v: float) -> float:
        return _decimals(v, 1, "The font size")


class Fields(_Strict):
    qr_code: QrField
    shop_code: TextField
    product: TextField
    pcs: TextField
    tag_number: TextField
    subproduct: TextField
    mrp: TextField
    gross_wt: TextField
    net_wt: TextField
    purity: TextField
    item_name: TextField
    section: TextField
    huid: TextField


assert tuple(Fields.model_fields) == FIELD_KEYS, "Fields must list exactly the catalogue, in order"


class Template(_Strict):
    fields: Fields


class Shop(_Strict):
    shop_code: str = Field(max_length=SHOP_CODE_MAX)

    @field_validator("shop_code", mode="before")
    @classmethod
    def _strip_first(cls, v):
        return v.strip() if isinstance(v, str) else v

    @field_validator("shop_code")
    @classmethod
    def _shop_code(cls, v: str) -> str:
        return _printable(v, "Shop Code")


def _mm(v: float | None, lo: float, hi: float, what: str, *, provisional: bool) -> float | None:
    if v is None:
        return None
    v = _decimals(v, 2, what)
    if not lo <= v <= hi:
        note = " (provisional limit until the label is measured)" if provisional else ""
        raise ValueError(f"{what} must be between {lo:g} and {hi:g} mm{note}")
    return v


def _provisional(key: str, v, what: str):
    return _mm(v, *PROVISIONAL_PHYSICAL_LIMITS[key], what, provisional=True)


class PhysicalV1(_Strict):
    """Schema-1 physical settings. FROZEN: existing rows only; never saved again."""
    label_width_mm: float | None
    label_height_mm: float | None
    flag_split_mm: float | None
    gap_mm: float | None
    offset_x_mm: float
    offset_y_mm: float

    @field_validator("label_width_mm")
    @classmethod
    def _width(cls, v):
        return _provisional("label_width_mm", v, "Label width")

    @field_validator("label_height_mm")
    @classmethod
    def _height(cls, v):
        return _provisional("label_height_mm", v, "Label height")

    @field_validator("flag_split_mm")
    @classmethod
    def _split(cls, v):
        return _provisional("flag_split_mm", v, "Flag split")

    @field_validator("gap_mm")
    @classmethod
    def _gap(cls, v):
        return _provisional("gap_mm", v, "Gap between labels")

    @field_validator("offset_x_mm", "offset_y_mm")
    @classmethod
    def _offset(cls, v):
        return _mm(v, -OFFSET_MAX_MM, OFFSET_MAX_MM, "Printer offset", provisional=False)

    def label_size_known(self) -> bool:
        return None not in (self.label_width_mm, self.label_height_mm, self.flag_split_mm)


class TagPrintConfigV1(_Strict):
    """A schema-1 snapshot (P3/P4/P4a history). FROZEN: read only."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    config_schema: Literal[1] = Field(alias="schema")
    template: Template
    shop: Shop
    physical: PhysicalV1


class TagPrintConfigV2(_Strict):
    """The whole configuration, schema 2 (the only schema that can be saved or printed)."""
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    config_schema: Literal[2] = Field(alias="schema")
    template: Template
    shop: Shop
    physical: PhysicalV2


TagPrintConfig = TagPrintConfigV2        # the current schema
Physical = PhysicalV1                    # schema-1 name kept for existing imports


def parse(config: dict) -> TagPrintConfigV1 | TagPrintConfigV2:
    """A stored snapshot of either schema (stored snapshots were validated when saved)."""
    if config.get("schema") == LEGACY_SCHEMA:
        return TagPrintConfigV1.model_validate(config)
    return TagPrintConfigV2.model_validate(config)


def is_v2(cfg) -> bool:
    return isinstance(cfg, TagPrintConfigV2)


# ---------------------------------------------------------------------------------------------
# The approved default template (PROVISIONAL coordinates; see the module docstring)
# ---------------------------------------------------------------------------------------------


def _text(enabled, flag, x, y, w, h, caption, *, size=6.0, bold=False, align="left"):
    return {"enabled": enabled, "flag": flag, "x": x, "y": y, "w": w, "h": h, "rotation": 0,
            "caption": caption, "font": "sans", "size_pt": size, "bold": bold, "italic": False, "align": align}


def default_template() -> dict:
    """A fresh copy of the approved default template (``template`` part only)."""
    return {"fields": {
        # Left flag: QR Code, Shop Code, Product, Pcs
        "qr_code": {"enabled": True, "flag": "left", "x": 3.0, "y": 5.0, "w": 45.0, "h": 90.0, "rotation": 0,
                    "error_level": "M"},
        "shop_code": _text(True, "left", 51.0, 5.0, 46.0, 22.0, "", bold=True),
        "product": _text(True, "left", 51.0, 30.0, 46.0, 35.0, ""),
        "pcs": _text(True, "left", 51.0, 70.0, 46.0, 25.0, "Pcs"),
        # Right flag: Tag No., Subproduct, MRP, Gross Wt.
        "tag_number": _text(True, "right", 3.0, 4.0, 94.0, 24.0, "", size=9.0, bold=True, align="center"),
        "subproduct": _text(True, "right", 3.0, 30.0, 94.0, 20.0, ""),
        "mrp": _text(True, "right", 3.0, 52.0, 94.0, 20.0, "MRP"),
        "gross_wt": _text(True, "right", 3.0, 74.0, 94.0, 22.0, "G.Wt"),
        # Optional, off by default (positions are a starting point when switched on)
        "net_wt": _text(False, "right", 3.0, 74.0, 94.0, 22.0, "N.Wt"),
        "purity": _text(False, "left", 51.0, 70.0, 46.0, 25.0, "Purity"),
        "item_name": _text(False, "right", 3.0, 30.0, 94.0, 20.0, ""),
        "section": _text(False, "right", 3.0, 52.0, 94.0, 20.0, ""),
        "huid": _text(False, "right", 3.0, 52.0, 94.0, 20.0, "HUID"),
    }}


def default_shop() -> dict:
    return {"shop_code": ""}


def default_physical() -> dict:
    """Schema 2, nothing known (no size is assumed)."""
    return physical_schema.default_physical()


def default_config() -> dict:
    return {"schema": CONFIG_SCHEMA, "template": default_template(), "shop": default_shop(),
            "physical": default_physical()}


def slotted_default_template(physical: dict | None) -> dict:
    """The approved default template placed in the numbered positions (``slots.DEFAULT_SLOTS``) of
    these physical settings' safe regions; the provisional coordinates when the regions are not
    defined (no margins or keep-out chosen yet)."""
    from app.modules.tag_print import geometry, slots       # local imports: geometry imports this module
    template = default_template()
    if physical is None:
        return template
    try:
        derived = geometry.derive(PhysicalV2.model_validate(physical))
    except PydanticValidationError:
        return template
    return slots.materialize(template, derived, slots.DEFAULT_SLOTS)


def with_default_template(config: dict) -> dict:
    """Restore Defaults (D4): the approved template (in the numbered positions when the safe regions
    are defined), keeping Shop Code and the whole physical block (geometry, layout choices and
    printer) byte for byte."""
    return {"schema": config["schema"], "template": slotted_default_template(config.get("physical")),
            "shop": json.loads(json.dumps(config["shop"])), "physical": json.loads(json.dumps(config["physical"]))}


# ---------------------------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------------------------
_PROPERTY = {"enabled": "on/off", "flag": "flag", "slot": "numbered position", "x": "position X", "y": "position Y", "w": "width",
             "h": "height", "rotation": "rotation", "error_level": "error correction level", "caption": "caption",
             "font": "font", "size_pt": "font size", "bold": "bold", "italic": "italic", "align": "alignment"}
_PART = {"template": "Template", "shop": "Shop", "physical": "Physical settings", "schema": "Schema"}
_BLOCK = {"geometry": "Tag geometry", "layout": "Layout choice", "printer": "Printer"}
_PHYSICAL = {"label_width_mm": "Label width", "label_height_mm": "Label height", "flag_split_mm": "Flag split",
             "gap_mm": "Gap between labels", "offset_x_mm": "Printer offset X", "offset_y_mm": "Printer offset Y"}


def _message(loc: tuple, err: dict) -> str:
    kind, msg = err["type"], err["msg"]
    if msg.startswith("Value error, "):
        msg = msg[len("Value error, "):]
    if msg:
        msg = msg[0].lower() + msg[1:]
    parts = [str(p) for p in loc]
    if len(parts) >= 3 and parts[:2] == ["template", "fields"]:
        key = parts[2]
        if kind == "extra_forbidden" and len(parts) == 3:
            return f"'{key}' is not a Tag Print field."
        label = BY_KEY[key].label if key in BY_KEY else key
        if len(parts) == 3:
            return f"{label}: is required." if kind == "missing" else f"{label}: {msg}."
        prop = parts[3]
        if kind == "extra_forbidden":
            return f"{label} has no setting '{prop}'."
        return f"{label} {_PROPERTY.get(prop, prop)}: {'is required' if kind == 'missing' else msg}."
    if len(parts) >= 3 and parts[0] == "physical" and parts[1] in _BLOCK:
        if kind == "extra_forbidden":
            return f"'{'.'.join(parts[2:])}' is not a {_BLOCK[parts[1]].lower()} setting."
        what = f"{_BLOCK[parts[1]]} {'.'.join(parts[2:])}"
        return f"{what}: {'is required' if kind == 'missing' else msg}."
    if len(parts) >= 2 and parts[0] == "physical":
        if kind == "extra_forbidden":
            return f"'{parts[1]}' is not a physical setting."
        return f"{_PHYSICAL.get(parts[1], parts[1])}: {'is required' if kind == 'missing' else msg}."
    if len(parts) >= 2 and parts[0] == "shop":
        if kind == "extra_forbidden":
            return f"'{parts[1]}' is not a Shop setting."
        return f"Shop Code: {'is required' if kind == 'missing' else msg}."
    if kind == "extra_forbidden":
        return f"'{'.'.join(parts)}' is not a Tag Print setting."
    where = _PART.get(parts[0], ".".join(parts)) if parts else "Configuration"
    return f"{where}: {'is required' if kind == 'missing' else msg}."


class ConfigSchemaOutdated(ValidationError):
    code = "config_schema_outdated"


SCHEMA_OUTDATED = ("This page sent a schema-1 Tag Print Configuration, which can no longer be saved. "
                   "Reload the page and save again. Nothing was saved.")


def validate(raw) -> TagPrintConfigV2:
    """Validate a whole schema-2 configuration (C-2 .. C-9 and the per-object physical rules).
    Raises the application's 422 (``details.field_errors``: dotted path -> message) listing every
    problem found; a schema-1 body is refused with 422 ``config_schema_outdated``. The cross-field
    physical rules (section 11.4) are checked by ``geometry.save_check`` (they need the effective
    printer limits)."""
    if not isinstance(raw, dict):
        raise ValidationError("The Tag Print Configuration must be an object.",
                              details={"field_errors": {"config": "Must be an object."}})
    if raw.get("schema") == LEGACY_SCHEMA:
        raise ConfigSchemaOutdated(SCHEMA_OUTDATED, details={"field_errors": {"schema": SCHEMA_OUTDATED},
                                                             "accepted_schema": CONFIG_SCHEMA})
    errors: dict[str, str] = {}
    try:
        cfg = TagPrintConfigV2.model_validate(raw)
    except PydanticValidationError as exc:
        for err in exc.errors():
            loc = tuple(p for p in err["loc"] if not str(p).startswith("function-"))
            errors.setdefault(".".join(str(p) for p in loc) or "config", _message(loc, err))
        cfg = None
    if cfg is not None:
        f = cfg.template.fields
        # C-2 (D3): at least one way to identify the piece.
        if not f.qr_code.enabled and not f.tag_number.enabled:
            errors["template.fields"] = ("QR Code and Tag No. cannot both be switched off: a tag must carry "
                                         "at least one way to identify the piece.")
        # C-6 (minimum QR size in mm) is deliberately not checked yet: see QR_MIN_SIDE_ENFORCED.
    if errors:
        raise ValidationError("Cannot save the Tag Print Configuration: " + " ".join(errors.values()),
                              details={"field_errors": errors})
    return cfg


def dump(cfg: TagPrintConfig) -> dict:
    """The stored form of a validated configuration (JSON types, ``schema`` key)."""
    return cfg.model_dump(mode="json", by_alias=True)


def canonical_json(config: dict) -> str:
    return json.dumps(config, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha256(config: dict) -> str:
    return hashlib.sha256(canonical_json(config).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------------------------
# Warnings (W-1 .. W-5): shown, never block saving
# ---------------------------------------------------------------------------------------------


def _overlap(a: BoxField, b: BoxField) -> bool:
    return (a.flag == b.flag and a.x < b.x + b.w - _EPS and b.x < a.x + a.w - _EPS
            and a.y < b.y + b.h - _EPS and b.y < a.y + a.h - _EPS)


def warnings(cfg: TagPrintConfig) -> list[dict]:
    f = cfg.template.fields
    out: list[dict] = []
    if f.shop_code.enabled and not cfg.shop.shop_code:
        out.append({"code": "shop_code_blank",
                    "message": "Shop Code is switched on but has not been set, so it will not print."})
    if not f.qr_code.enabled:
        out.append({"code": "qr_code_off", "message": "QR Code is off: scanners will not be able to read these tags."})
    if not f.tag_number.enabled:
        out.append({"code": "tag_number_off", "message": "Tag No. is off: staff will have to rely on the QR Code."})
    on = [(k, getattr(f, k)) for k in FIELD_KEYS if getattr(f, k).enabled]
    for i, (ka, a) in enumerate(on):
        for kb, b in on[i + 1:]:
            if _overlap(a, b):
                out.append({"code": "fields_overlap",
                            "message": f"{BY_KEY[ka].label} and {BY_KEY[kb].label} overlap on the {a.flag} flag."})
    if not is_v2(cfg):
        if not cfg.physical.label_size_known():
            out.append({"code": "label_size_not_set",
                        "message": "Label size has not been measured and saved: printing is disabled until it is."})
    else:
        from app.modules.tag_print import geometry          # local import: geometry imports this module
        if geometry.missing_required(cfg.physical):
            out.append({"code": "label_size_not_set",
                        "message": "The tag's physical measurements are incomplete: printing is disabled until "
                                   "they are saved and confirmed."})
    return out


def catalog_out() -> list[dict]:
    return [{"key": f.key, "label": f.label, "kind": f.kind, "default_enabled": f.default_enabled,
             "default_caption": f.default_caption, "has_source": f.has_source, "source": f.source}
            for f in CATALOG]
