"""Numbered field positions ("slots") on the tag (P5 layout editor). Pure: no database access.

The positions are derived from the owner's reference tags (the printed tag strip and the bangle tag
photographs) and the tag's safe printable regions (``geometry.derive``): they are field-placement
OPTIONS, never physical dimensions, and they move with the safe regions.

Reference structure (two flags either side of the unidentified line):

* left flag: a square QR column against the left margin, and beside it a column of text rows
  (on the reference: Shop Code, Product, Pcs, Size);
* right flag: text rows (on the reference: Tag No., Subproduct, MRP, G.Wt), the first row taller
  for the larger, bold Tag No. of the Design v5 default template.

Numbering (``SLOT_MODEL``)::

    left flag                        | band |  right flag
    +--------+--------------------+  |      |  +-----------------------------+
    |        | 2                  |  |      |  | 6  (taller)                 |
    |   1    | 3                  |  |      |  | 7                           |
    |  (QR)  | 4                  |  |      |  | 8                           |
    |        | 5                  |  |      |  | 9                           |
    +--------+--------------------+  |      |  +-----------------------------+

Position 1 holds the QR Code only; positions 2 to 9 hold text fields only. A field's box is stored,
as before, in percent of its flag (``x``, ``y``, ``w``, ``h``); ``slot`` records the position, and
the box must lie inside that position (it may be smaller: "adjust within the permitted region").
Two switched-on fields never share a position. A position's box is rounded INWARD to the template's
one-decimal percent grid, so a box filling its position never leaves it.
"""
import math
from dataclasses import dataclass

from app.modules.tag_print.geometry import Derived, Rect

SLOT_MODEL = "reference_two_flag_rows.1"
QR_SLOT = 1
LEFT_TEXT_SLOTS = (2, 3, 4, 5)
RIGHT_TEXT_SLOTS = (6, 7, 8, 9)
SLOT_NUMBERS = (QR_SLOT, *LEFT_TEXT_SLOTS, *RIGHT_TEXT_SLOTS)
RIGHT_ROW_WEIGHTS = (1.4, 1.0, 1.0, 1.0)        # row 6 taller (the 9 pt bold Tag No. of Design v5)
QR_MAX_SHARE_OF_LEFT_FLAG = 0.5                 # the QR column never takes more than half the flag
_EPS = 1e-9

# The Design v5 default arrangement (Restore Defaults): the approved default-on fields in the
# reference order; optional fields (off by default) start in the position of the field they most
# resemble, exactly as the provisional default boxes did (they cannot be on together with it).
DEFAULT_SLOTS: dict[str, int] = {
    "qr_code": 1, "shop_code": 2, "product": 3, "pcs": 4,
    "tag_number": 6, "subproduct": 7, "mrp": 8, "gross_wt": 9,
    "net_wt": 9, "purity": 4, "item_name": 7, "section": 8, "huid": 8,
}


def flag_of(number: int) -> str:
    return "left" if number in (QR_SLOT, *LEFT_TEXT_SLOTS) else "right"


def kind_of(number: int) -> str:
    return "qr" if number == QR_SLOT else "text"


@dataclass(frozen=True)
class Slot:
    number: int
    flag: str                     # "left" | "right"
    kind: str                     # "qr" | "text"
    rect: Rect                    # body coordinates, mm (before rounding to the percent grid)
    box: dict                     # {"x", "y", "w", "h"}: percent of the flag, one decimal, inward

    def out(self) -> dict:
        return {"number": self.number, "flag": self.flag, "kind": self.kind, "rect": self.rect.out(), "box": self.box}


def _pct_box(flag: Rect, r: Rect) -> dict:
    def lo(v: float, a: float, span: float) -> float:
        return math.ceil(round((v - a) / span * 1000, 6) - _EPS) / 10

    def hi(v: float, a: float, span: float) -> float:
        return math.floor(round((v - a) / span * 1000, 6) + _EPS) / 10
    x0, x1 = lo(r.x0, flag.x0, flag.w), hi(r.x1, flag.x0, flag.w)
    y0, y1 = lo(r.y0, flag.y0, flag.h), hi(r.y1, flag.y0, flag.h)
    return {"x": x0, "y": y0, "w": round(x1 - x0, 1), "h": round(y1 - y0, 1)}


def slots(derived: Derived | None) -> tuple[Slot, ...] | None:
    """The nine positions for these safe regions, or None when the regions are not defined."""
    if derived is None:
        return None
    left, right = derived.flags["left"], derived.flags["right"]
    if left.w <= _EPS or left.h <= _EPS or right.w <= _EPS or right.h <= _EPS:
        return None
    out: list[Slot] = []
    side = min(left.h, left.w * QR_MAX_SHARE_OF_LEFT_FLAG)
    qy = left.y0 + (left.h - side) / 2
    qr = Rect(left.x0, left.x0 + side, qy, qy + side)
    out.append(Slot(QR_SLOT, "left", "qr", qr, _pct_box(left, qr)))
    row = left.h / len(LEFT_TEXT_SLOTS)
    for i, n in enumerate(LEFT_TEXT_SLOTS):
        r = Rect(left.x0 + side, left.x1, left.y0 + i * row, left.y0 + (i + 1) * row)
        out.append(Slot(n, "left", "text", r, _pct_box(left, r)))
    unit = right.h / sum(RIGHT_ROW_WEIGHTS)
    y = right.y0
    for n, wt in zip(RIGHT_TEXT_SLOTS, RIGHT_ROW_WEIGHTS):
        r = Rect(right.x0, right.x1, y, y + wt * unit)
        y += wt * unit
        out.append(Slot(n, "right", "text", r, _pct_box(right, r)))
    return tuple(out)


def by_number(derived: Derived | None) -> dict[int, Slot] | None:
    s = slots(derived)
    return None if s is None else {x.number: x for x in s}


def materialize(template: dict, derived: Derived | None, assignment: dict[str, int]) -> dict:
    """``template`` (a stored template dict, not modified) with every field in ``assignment``
    placed to fill its position: flag, box and slot. Unchanged when the regions are undefined."""
    table = by_number(derived)
    fields = {k: dict(v) for k, v in template["fields"].items()}
    if table is None:
        return {"fields": fields}
    for key, number in assignment.items():
        s = table[number]
        fields[key].update({"flag": s.flag, **s.box, "slot": number})
    return {"fields": fields}


def _inside(box, slot_box: dict) -> bool:
    return (box.x >= slot_box["x"] - _EPS and box.y >= slot_box["y"] - _EPS
            and box.x + box.w <= slot_box["x"] + slot_box["w"] + _EPS
            and box.y + box.h <= slot_box["y"] + slot_box["h"] + _EPS)


def check(template, derived: Derived | None, labels: dict[str, str]) -> tuple[dict[str, str], list[dict]]:
    """(errors by dotted path, warnings) for the numbered positions of a validated template.

    Errors: an unknown position; a field of the wrong kind for its position (QR only in 1, text
    only in 2-9); a field on the other flag than its position; two switched-on fields in one
    position; a box outside its position (only checkable when the regions are defined).
    Warnings: a switched-on field without a position while other fields have one (placed freely,
    as before the editor), and positions that cannot be checked because the safe regions are not
    defined yet."""
    errors: dict[str, str] = {}
    warnings: list[dict] = []
    table = by_number(derived)
    taken: dict[int, str] = {}
    unplaced: list[str] = []
    for key, box in template.fields:
        path = f"template.fields.{key}.slot"
        label = labels.get(key, key)
        n = box.slot
        if n is None:
            if box.enabled:
                unplaced.append(key)
            continue
        if n not in SLOT_NUMBERS:
            errors[path] = f"{label}: position {n} does not exist (positions 1 to {len(SLOT_NUMBERS)})."
            continue
        want = "qr" if key == "qr_code" else "text"
        if kind_of(n) != want:
            errors[path] = (f"{label}: position {n} is for the QR Code only." if n == QR_SLOT
                            else f"{label}: the QR Code can only be in position {QR_SLOT}.")
            continue
        if box.flag != flag_of(n):
            errors[path] = f"{label}: position {n} is on the {flag_of(n)} flag, but the field is on the {box.flag} flag."
            continue
        if box.enabled:
            if n in taken:
                errors[path] = f"{label} and {labels.get(taken[n], taken[n])} are both in position {n}."
                continue
            taken[n] = key
        if table is not None and not _inside(box, table[n].box):
            errors[path] = f"{label}: the box must stay inside position {n}."
    # A template that uses no position at all was laid out before the editor (placed freely): that is
    # still valid. Only a template that mixes the two is flagged.
    if unplaced and taken:
        warnings.append({"code": "field_not_in_position",
                         "message": "Not in a numbered position (placed freely): "
                                    + ", ".join(labels.get(k, k) for k in unplaced) + ".",
                         "fields": unplaced})
    if table is None and any(getattr(b, "slot", None) is not None for _, b in template.fields):
        warnings.append({"code": "positions_unverified",
                         "message": "The numbered positions cannot be checked until the safe margins and the "
                                    "keep-out are set.", "fields": []})
    return errors, warnings


def out(derived: Derived | None) -> dict:
    s = slots(derived)
    return {"slot_model": SLOT_MODEL, "default_slots": DEFAULT_SLOTS,
            "slots": None if s is None else [x.out() for x in s]}
