"""Label renderer manifest, bundled fonts, supported characters and per-label content fit
(P0 V2 sections 13.1 and 15.2 B-C).

``LABEL_RENDERER_VERSION`` is authoritative on the server and is part of F2: any change to how a
label is produced (fonts, metrics, fit rules, QR parameters, print CSS) needs a version bump.
Version 2 (P5): the bundled label font (O-2) and the physical-geometry renderer.
Version 3 (P5): Fira Sans Condensed Regular and Bold replace Ubuntu Condensed / Ubuntu Bold (a
condensed bold face; closer to the owner's reference tag).

**Fonts (O-2, B-10).** ``BUNDLED_FONTS`` is the reviewed record of the font files in ``fonts/``:
file, SHA-256, version string (name ID 5), licence and source. At import every file is read with
the standard-library reader (``fontfile``); a face whose bytes do not match the pinned SHA-256, whose
version string differs, that lacks a repertoire glyph or that applies a feature CSS cannot switch
off is NOT registered, so text in that face is refused (422 ``label_font_unavailable``). The browser
is served the same bytes (``GET /api/tag-print/fonts/{file}``) and checks the SHA-256 before use.
Only the ``sans`` family is bundled (regular and bold, the faces the Design v5 default template
uses). Italic and the ``serif`` / ``mono`` families stay unavailable: refused, never substituted.
The complete licence text is ``fonts/OFL.txt`` (SIL Open Font License 1.1), shipped with the files.

Content fit: for every label of the request and every enabled text field that prints, the run
``caption + " " + value`` (as the browser draws it) needs
``sum(advance) x size / unitsPerEm x (1 + safety_margin)`` mm, which must not exceed the box's
length along the text. Characters outside ``label_repertoire_v1`` are refused first. One failing
field anywhere refuses the whole batch; nothing is wrapped, shrunk or truncated. This is a
software check against the font's advance widths; the printed result is verified at P6 (PT13).
"""
import hashlib
import json
import string
from pathlib import Path

from app.modules.tag_print import fontfile

LABEL_RENDERER_VERSION = 3
HEADER = "X-Tag-Renderer-Version"

REPERTOIRE_NAME = "label_repertoire_v1"
_PUNCT = ".,:;-/()&'\"#%+*@_!?="
REPERTOIRE = frozenset(string.ascii_letters + string.digits + " " + _PUNCT + "₹")

FONT_DIR = Path(__file__).with_name("fonts")
FONT_URL = "/api/tag-print/fonts/{file}"
CSS_FAMILY = {"sans": "SilvixLabelSans", "serif": "SilvixLabelSerif", "mono": "SilvixLabelMono"}

_OFL = "SIL Open Font License 1.1 (full text: fonts/OFL.txt)"
_COPYRIGHT = "Copyright (c) 2012-2015, The Mozilla Foundation and Telefonica S.A."
_SOURCE = ("Fira Sans Condensed 4.203 (Carrois Apostrophe for the Mozilla Foundation and Telefonica S.A.), "
           "files ofl/firasanscondensed/FiraSansCondensed-{face}.ttf and OFL.txt of the Google Fonts repository "
           "(https://github.com/google/fonts, branch main), downloaded unmodified on 2026-12-18 with the owner's "
           "permission")
_SELECTION = ("O-2: the closest freely licensed condensed family with a matching condensed bold, measured against "
              "the owner's reference tag photo (printed tag strip). Advance width / cap height: 'MRP:1500.00' is "
              "about 7.3 on the reference, 7.47 in Fira Sans Condensed (Bold 7.77), 6.88 in Ubuntu Condensed, "
              "6.07 in Barlow Condensed; the 8-digit Tag Number is about 5.3 on the reference and 5.36 in Fira Sans "
              "Condensed. Barlow Condensed has no rupee sign; Ubuntu has no condensed bold. The reference font "
              "itself is not identified (Q2).")

# Reviewed code record (O-2). Changing a file, hash or entry needs a LABEL_RENDERER_VERSION bump.
BUNDLED_FONTS: tuple[dict, ...] = (
    {"family_key": "sans", "bold": False, "italic": False, "file": "FiraSansCondensed-Regular.ttf",
     "format": "truetype", "sha256": "c67609f14fc9d328442bfffcc31988b0f76e5575cf460fcc1f3dd8e4912fe257",
     "font_version": "Version 4.203", "font_name": "Fira Sans Condensed Regular", "license": _OFL,
     "license_file": "OFL.txt", "license_sha256": "8f24842e9174beda18a556c2ae7d54f5dc444340c19a3a9ef77e23bca366adbd",
     "copyright": _COPYRIGHT, "source": _SOURCE.format(face="Regular"), "selection": _SELECTION},
    {"family_key": "sans", "bold": True, "italic": False, "file": "FiraSansCondensed-Bold.ttf",
     "format": "truetype", "sha256": "b9371052e58ec5b709153dd0fffc60b5205b4d3435cf957c2522705b31b0dbcc",
     "font_version": "Version 4.203", "font_name": "Fira Sans Condensed Bold", "license": _OFL,
     "license_file": "OFL.txt", "license_sha256": "8f24842e9174beda18a556c2ae7d54f5dc444340c19a3a9ef77e23bca366adbd",
     "copyright": _COPYRIGHT, "source": _SOURCE.format(face="Bold"), "selection": _SELECTION},
)

# (family_key, bold, italic) -> {"units_per_em", "ascender", "descender", "line_gap", "advances": {cp: adv}}
METRICS: dict[tuple[str, bool, bool], dict] = {}
FONT_ERRORS: list[dict] = []          # faces refused at load (fail closed), for the readiness view


def _load_fonts() -> list[dict]:
    loaded = []
    codepoints = sorted(ord(ch) for ch in REPERTOIRE)
    for entry in BUNDLED_FONTS:
        key = (entry["family_key"], entry["bold"], entry["italic"])
        try:
            data = (FONT_DIR / entry["file"]).read_bytes()
            info = fontfile.read(data, codepoints)
            problems = fontfile.feature_check(info)
            if info.sha256 != entry["sha256"]:
                problems.append("SHA-256 differs from the pinned value")
            if info.names.get(5) != entry["font_version"]:
                problems.append(f"version string {info.names.get(5)!r} differs from {entry['font_version']!r}")
            if info.missing:
                problems.append("no glyph for " + ", ".join(f"U+{cp:04X}" for cp in info.missing))
            licence = FONT_DIR / entry["license_file"]
            if hashlib.sha256(licence.read_bytes()).hexdigest() != entry["license_sha256"]:
                problems.append(f"licence text {entry['license_file']} differs from the pinned SHA-256")
        except (OSError, fontfile.FontFileError) as exc:
            problems = [str(exc)]
        if problems:
            FONT_ERRORS.append({"file": entry["file"], "problems": problems})
            continue
        METRICS[key] = {"units_per_em": info.units_per_em, "ascender": info.ascender,
                        "descender": info.descender, "line_gap": info.line_gap, "advances": info.advances}
        loaded.append({**entry, "css_family": CSS_FAMILY[entry["family_key"]],
                       "css_weight": 700 if entry["bold"] else 400,
                       "css_style": "italic" if entry["italic"] else "normal",
                       "url": FONT_URL.format(file=entry["file"]),
                       "units_per_em": info.units_per_em, "ascender": info.ascender,
                       "descender": info.descender, "line_gap": info.line_gap})
    return loaded


def metrics_sha256() -> str | None:
    if not METRICS:
        return None
    tables = {f"{fam}|{int(b)}|{int(i)}": {**t, "advances": {str(cp): a for cp, a in sorted(t["advances"].items())}}
              for (fam, b, i), t in sorted(METRICS.items())}
    return hashlib.sha256(json.dumps(tables, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


MANIFEST: dict = {
    "renderer_version": LABEL_RENDERER_VERSION,
    "fonts": _load_fonts(),
    "metrics_sha256": None,
    "repertoire": REPERTOIRE_NAME,
    "fit": {"safety_margin": 0.05, "line_factor": 1.2, "kerning": False, "ligatures": False,   # provisional
            "disabled_features": ["kern", "liga", "clig", "calt", "dlig"]},
    "qr": {"quiet_zone_modules": 4, "module_rounding": "whole_dots"},
    # How a label page is laid out when the printer block leaves page_basis unset (verified at P6).
    "page": {"default_basis": "tag", "dpi": 203},
}
MANIFEST["metrics_sha256"] = metrics_sha256()

PT_MM = 25.4 / 72


def bundled_families() -> frozenset[str]:
    return frozenset(f["family_key"] for f in MANIFEST["fonts"])


def run_text(caption: str, value: str) -> str:
    """Exactly what the browser draws for a text field (mirrors ``fieldText`` in TagLabel.tsx)."""
    c = caption.strip()
    return f"{c} {value}" if c else value


def unsupported(text: str) -> list[tuple[int, str]]:
    return [(i, ch) for i, ch in enumerate(text) if ch not in REPERTOIRE]


def width_mm(text: str, family: str, bold: bool, italic: bool, size_pt: float) -> float | None:
    table = METRICS.get((family, bold, italic))
    if table is None:
        return None
    adv = table["advances"]
    if any(ord(ch) not in adv for ch in text):
        return None                       # a face lacking a repertoire glyph is not usable
    return sum(adv[ord(ch)] for ch in text) * size_pt * PT_MM / table["units_per_em"]


def content_fit(cfg, derived, labels: list[dict]) -> list[dict]:
    """Every failure across the whole batch (empty = all fit). ``labels`` are the built labels
    (``values`` by field key, plus ``product_id`` / ``tag_number``)."""
    from app.modules.tag_print.geometry import box_rect, text_length_mm      # geometry imports this module
    margin = MANIFEST["fit"]["safety_margin"]
    available = bundled_families()
    failures: list[dict] = []
    for label in labels:
        for key, value in label["values"].items():
            box = getattr(cfg.template.fields, key)
            if key == "qr_code":
                continue
            where = {"product_id": label.get("product_id"), "tag_number": label.get("tag_number"), "field": key}
            text = run_text(box.caption, value)
            bad = unsupported(text)
            if bad:
                pos, ch = bad[0]
                failures.append({**where, "code": "label_unsupported_character",
                                 "codepoint": f"U+{ord(ch):04X}", "position": pos})
                continue
            raw = (width_mm(text, box.font, box.bold, box.italic, box.size_pt)
                   if box.font in available else None)
            if raw is None:
                failures.append({**where, "code": "label_font_unavailable", "font": box.font,
                                 "bold": box.bold, "italic": box.italic})
                continue
            length, _ = text_length_mm(box_rect(derived.flags[box.flag], box), box.rotation)
            needed = raw * (1 + margin)
            if needed > length + 1e-9:
                failures.append({**where, "code": "label_content_overflow", "needed_mm": round(needed, 3),
                                 "available_mm": round(length, 3)})
    return failures


def manifest_out() -> dict:
    """``text_fit_validated``: the server can measure text (fonts and metrics loaded). It is a
    software check only; physical text fit is proven at P6 (PT13)."""
    fonts = [{**f, "advances": _advances_out(f)} for f in MANIFEST["fonts"]]
    return {**MANIFEST, "fonts": fonts, "metrics_sha256": metrics_sha256(),
            "bundled_families": sorted(bundled_families()),
            "font_errors": list(FONT_ERRORS), "text_fit_validated": bool(MANIFEST["fonts"]) and bool(METRICS)}


def _advances_out(font: dict) -> dict[str, int] | None:
    """The face's advance widths (font units) for the label repertoire, keyed by character: the
    browser measures unsaved editor text with exactly these numbers (``width_mm``), never with
    synthetic metrics. They are read from the same pinned file the browser loads."""
    if "bold" not in font or "italic" not in font:
        return None                                   # not a bundled face (no file, no real metrics)
    table = METRICS.get((font["family_key"], font["bold"], font["italic"]))
    return None if table is None else {chr(cp): a for cp, a in sorted(table["advances"].items())}
