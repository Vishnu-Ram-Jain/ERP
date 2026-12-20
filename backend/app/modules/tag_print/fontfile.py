"""Standard-library reader for the bundled label fonts (P0 V2 section 15.2 B1 to B4).

Reads only what the content-fit check and the font manifest need, from uncompressed SFNT files
(TrueType ``.ttf`` / OpenType ``.otf``; WOFF and WOFF2 are refused):

* ``head``: ``unitsPerEm``;
* ``hhea``: ascender, descender, line gap and ``numberOfHMetrics``;
* ``maxp``: ``numGlyphs``;
* ``hmtx``: advance widths;
* ``cmap``: format 4 or format 12 subtables of platform 3 (Windows) encoding 1 or 10, or platform 0;
* ``name``: IDs 1, 2, 4 and 5 (version string), formats 0 and 1, Windows UTF-16BE preferred
  (language 0x0409 first), then Unicode, then Macintosh Roman;
* ``GSUB`` / ``GPOS``: the script, language-system and feature lists, and for the features CSS cannot
  switch off, their lookups' first-input coverage (see ``feature_check``).

Anything else in a form this reader does not implement makes it fail (``FontFileError``); it
never guesses. The browser receives the same bytes (served by the API and verified by SHA-256 in
the client before use), so a width computed here is a width the browser draws.
"""
import hashlib
import struct
from dataclasses import dataclass

SFNT_TRUETYPE = (0x00010000, 0x74727565)        # 1.0 and 'true'
SFNT_OPENTYPE = 0x4F54544F                      # 'OTTO'

# Default-on features the label CSS cannot reliably switch off (section 15.2 B3): the shaping
# engines' always-applied horizontal features. If one of them is reachable for English text AND one
# of its lookups can start on a glyph of the label repertoire, the font is refused (fail closed).
# A lookup can only act where its coverage matches (``_can_start``), so a feature none of whose
# lookups can match a repertoire-only run cannot change how label text is drawn (for example
# ``mark``/``mkmk`` with no combining mark in the run, or "dotless i before a combining mark").
UNCONTROLLABLE_FEATURES = ("ccmp", "locl", "rlig", "rclt", "mark", "mkmk", "curs", "dist", "abvm", "blwm", "rvrn")
# Features the label CSS switches off explicitly (``font-feature-settings`` / ``font-kerning``).
CSS_DISABLED_FEATURES = ("kern", "liga", "clig", "calt", "dlig")
# The label markup is ``lang="en"``: these script / language-system pairs are the ones a browser
# applies to Latin text, digits, punctuation and the rupee sign in an English run.
ENGLISH_LANGSYS = (("DFLT", None), ("latn", None), ("latn", "ENG "), ("DFLT", "ENG "))


class FontFileError(Exception):
    pass


@dataclass(frozen=True)
class FontInfo:
    sha256: str
    sfnt_format: str                    # "truetype" | "opentype"
    units_per_em: int
    ascender: int
    descender: int                      # negative, as stored
    line_gap: int
    num_glyphs: int
    names: dict[int, str]               # name IDs 1, 2, 4, 5
    advances: dict[int, int]            # codepoint -> advance width (font units), for the codepoints asked
    missing: tuple[int, ...]            # asked-for codepoints the font has no glyph for
    features: dict[str, list[str]]      # "GSUB"/"GPOS" -> feature tags reachable for English text
    active: dict[str, list[str]]        # "GSUB"/"GPOS" -> reachable uncontrollable features that can act on label text


def _u16(b: bytes, o: int) -> int:
    return struct.unpack_from(">H", b, o)[0]


def _i16(b: bytes, o: int) -> int:
    return struct.unpack_from(">h", b, o)[0]


def _u32(b: bytes, o: int) -> int:
    return struct.unpack_from(">I", b, o)[0]


def _tables(data: bytes) -> tuple[str, dict[str, tuple[int, int]]]:
    if len(data) < 12:
        raise FontFileError("not an SFNT file (too short)")
    version = _u32(data, 0)
    if version in SFNT_TRUETYPE:
        kind = "truetype"
    elif version == SFNT_OPENTYPE:
        kind = "opentype"
    else:
        raise FontFileError("not an uncompressed TrueType or OpenType file (WOFF/WOFF2 and collections are refused)")
    count = _u16(data, 4)
    tables = {}
    for i in range(count):
        rec = 12 + 16 * i
        if rec + 16 > len(data):
            raise FontFileError("truncated table directory")
        tag = data[rec:rec + 4].decode("latin-1")
        offset, length = _u32(data, rec + 8), _u32(data, rec + 12)
        if offset + length > len(data):
            raise FontFileError(f"table {tag!r} lies outside the file")
        tables[tag] = (offset, length)
    for need in ("head", "hhea", "maxp", "hmtx", "cmap", "name"):
        if need not in tables:
            raise FontFileError(f"required table {need!r} is missing")
    return kind, tables


def _table(data: bytes, tables, tag: str) -> bytes:
    off, length = tables[tag]
    return data[off:off + length]


# ---------------------------------------------------------------------------------------------
# cmap
# ---------------------------------------------------------------------------------------------
def _cmap_format4(t: bytes, o: int, wanted: set[int]) -> dict[int, int]:
    seg_x2 = _u16(t, o + 6)
    n = seg_x2 // 2
    ends, starts = o + 14, o + 16 + seg_x2
    deltas, ranges = starts + seg_x2, starts + 2 * seg_x2
    out = {}
    for cp in wanted:
        if cp > 0xFFFF:
            continue
        for i in range(n):
            end = _u16(t, ends + 2 * i)
            if cp > end:
                continue
            start = _u16(t, starts + 2 * i)
            if cp < start:
                break
            delta, ro = _i16(t, deltas + 2 * i), _u16(t, ranges + 2 * i)
            if ro == 0:
                gid = (cp + delta) & 0xFFFF
            else:
                at = ranges + 2 * i + ro + 2 * (cp - start)
                gid = _u16(t, at)
                gid = (gid + delta) & 0xFFFF if gid else 0
            if gid:
                out[cp] = gid
            break
    return out


def _cmap_format12(t: bytes, o: int, wanted: set[int]) -> dict[int, int]:
    groups = _u32(t, o + 12)
    out = {}
    for g in range(groups):
        rec = o + 16 + 12 * g
        start, end, gid0 = _u32(t, rec), _u32(t, rec + 4), _u32(t, rec + 8)
        for cp in wanted:
            if start <= cp <= end:
                out[cp] = gid0 + cp - start
    return out


def _cmap(t: bytes, wanted: set[int]) -> dict[int, int]:
    subtables = []
    for i in range(_u16(t, 2)):
        rec = 4 + 8 * i
        subtables.append((_u16(t, rec), _u16(t, rec + 2), _u32(t, rec + 4)))
    # Preference: Windows full repertoire (format 12), Windows BMP, then Unicode platform.
    order = [(3, 10), (3, 1), (0, 4), (0, 3), (0, 6), (0, 2), (0, 1), (0, 0)]
    for plat, enc in order:
        for p, e, off in subtables:
            if (p, e) != (plat, enc):
                continue
            fmt = _u16(t, off)
            if fmt == 4:
                return _cmap_format4(t, off, wanted)
            if fmt == 12:
                return _cmap_format12(t, off, wanted)
    raise FontFileError("no Unicode cmap subtable in format 4 or 12 (the formats this reader implements)")


# ---------------------------------------------------------------------------------------------
# name
# ---------------------------------------------------------------------------------------------
def _names(t: bytes) -> dict[int, str]:
    fmt, count, storage = _u16(t, 0), _u16(t, 2), _u16(t, 4)
    if fmt not in (0, 1):
        raise FontFileError(f"name table format {fmt} is not implemented")
    found: dict[int, tuple[int, str]] = {}
    for i in range(count):
        rec = 6 + 12 * i
        plat, enc, lang, nid, length, off = (_u16(t, rec + k) for k in (0, 2, 4, 6, 8, 10))
        if nid not in (1, 2, 4, 5):
            continue
        raw = t[storage + off:storage + off + length]
        if plat == 3 and enc in (1, 10):
            rank, text = (0 if lang == 0x0409 else 1), raw.decode("utf-16-be")
        elif plat == 0:
            rank, text = 2, raw.decode("utf-16-be")
        elif plat == 1 and enc == 0:
            rank, text = 3, raw.decode("mac_roman")
        else:
            continue
        if nid not in found or rank < found[nid][0]:
            found[nid] = (rank, text)
    if 5 not in found:
        raise FontFileError("the name table has no readable version string (name ID 5)")
    return {k: v[1] for k, v in sorted(found.items())}


# ---------------------------------------------------------------------------------------------
# GSUB / GPOS: which features a browser would apply to an English run
# ---------------------------------------------------------------------------------------------
def _coverage(t: bytes, o: int) -> set[int]:
    fmt = _u16(t, o)
    if fmt == 1:
        return {_u16(t, o + 4 + 2 * i) for i in range(_u16(t, o + 2))}
    if fmt == 2:
        out: set[int] = set()
        for i in range(_u16(t, o + 2)):
            rec = o + 4 + 6 * i
            out.update(range(_u16(t, rec), _u16(t, rec + 2) + 1))
        return out
    raise FontFileError(f"coverage format {fmt} is not implemented")


def _can_start(t: bytes, table: str, lookup_type: int, o: int, gids: set[int]) -> bool:
    """Whether one subtable (GSUB types 1-8, GPOS types 1-9) can act on a run made only of ``gids``.

    A subtable acts only at a glyph in its first-input coverage (for mark attachment: the MARK
    coverage). A format-3 context rule also needs every other position it matches (backtrack, input
    and lookahead) to be one of the run's glyphs, so it is inert unless each of its coverages
    contains a repertoire glyph (for example "i followed by a combining mark"). Context formats 1
    and 2 are judged by their first-input coverage alone, which can only over-report (fail closed)."""
    extension = 7 if table == "GSUB" else 9
    if lookup_type == extension:
        if _u16(t, o) != 1:
            raise FontFileError("extension subtable format is not implemented")
        return _can_start(t, table, _u16(t, o + 2), o + _u32(t, o + 4), gids)
    if not 1 <= lookup_type <= 8:
        raise FontFileError(f"{table} lookup type {lookup_type} is not implemented")
    fmt = _u16(t, o)
    context, chained = (5, 6) if table == "GSUB" else (7, 8)
    if lookup_type == context and fmt == 3:             # glyphCount, (subst/pos)Count, input coverages
        offsets = [_u16(t, o + 6 + 2 * i) for i in range(_u16(t, o + 2))]
        return bool(offsets) and all(_coverage(t, o + c) & gids for c in offsets)
    if lookup_type == chained and fmt == 3:             # backtrack, input and lookahead coverages
        offsets, at = [], o + 2
        for _ in range(3):
            n = _u16(t, at)
            offsets.append([_u16(t, at + 2 + 2 * i) for i in range(n)])
            at += 2 + 2 * n
        if not offsets[1]:
            return False
        return all(_coverage(t, o + c) & gids for group in offsets for c in group)
    # Every other subtable (single, multiple, alternate, ligature, reverse chain; single, pair and
    # cursive positioning; mark-to-base, mark-to-ligature and mark-to-mark: the MARK coverage;
    # context and chained context formats 1 and 2) has its first-input coverage offset at byte 2.
    return bool(_coverage(t, o + _u16(t, o + 2)) & gids)


def _layout(t: bytes, table: str, gids: set[int]) -> tuple[list[str], list[str]]:
    """(feature tags reachable from the ``ENGLISH_LANGSYS`` language systems, the reachable
    ``UNCONTROLLABLE_FEATURES`` with a lookup that can start on one of ``gids``). A script that is
    absent falls back the way shaping engines do (``latn`` then ``DFLT``); this returns the union
    over all of them, which can only over-report (fail closed)."""
    major = _u16(t, 0)
    if major != 1:
        raise FontFileError(f"layout table version {major} is not implemented")
    script_list, feature_list, lookup_list = _u16(t, 4), _u16(t, 6), _u16(t, 8)
    features = []
    for i in range(_u16(t, feature_list)):
        rec = feature_list + 2 + 6 * i
        features.append((t[rec:rec + 4].decode("latin-1"), feature_list + _u16(t, rec + 4)))
    reachable: set[int] = set()
    scripts = {}
    for i in range(_u16(t, script_list)):
        rec = script_list + 2 + 6 * i
        scripts[t[rec:rec + 4].decode("latin-1")] = script_list + _u16(t, rec + 4)
    for script_tag, lang_tag in ENGLISH_LANGSYS:
        so = scripts.get(script_tag)
        if so is None:
            continue
        langsys = None
        if lang_tag is None:
            d = _u16(t, so)
            langsys = so + d if d else None
        else:
            for j in range(_u16(t, so + 2)):
                rec = so + 4 + 6 * j
                if t[rec:rec + 4].decode("latin-1") == lang_tag:
                    langsys = so + _u16(t, rec + 4)
        if langsys is None:
            continue
        required = _u16(t, langsys + 2)
        if required != 0xFFFF:
            reachable.add(required)
        for k in range(_u16(t, langsys + 4)):
            reachable.add(_u16(t, langsys + 6 + 2 * k))
    reachable_ids = sorted(i for i in reachable if i < len(features))
    active: set[str] = set()
    for i in reachable_ids:
        tag, fo = features[i]
        if tag not in UNCONTROLLABLE_FEATURES or tag in active:
            continue
        for k in range(_u16(t, fo + 2)):
            lookup = lookup_list + _u16(t, lookup_list + 2 + 2 * _u16(t, fo + 4 + 2 * k))
            lookup_type = _u16(t, lookup)
            if any(_can_start(t, table, lookup_type, lookup + _u16(t, lookup + 6 + 2 * n), gids)
                   for n in range(_u16(t, lookup + 4))):
                active.add(tag)
                break
    return sorted({features[i][0] for i in reachable_ids}), sorted(active)


def feature_check(info: FontInfo) -> list[str]:
    """Problems that make the font unusable for labels (empty = usable)."""
    problems = []
    for table, tags in info.active.items():
        if tags:
            problems.append(f"{table} applies {', '.join(tags)} to label text (English run, label repertoire), "
                            "which CSS cannot switch off")
    return problems


# ---------------------------------------------------------------------------------------------
def read(data: bytes, codepoints) -> FontInfo:
    kind, tables = _tables(data)
    head, hhea, maxp = (_table(data, tables, k) for k in ("head", "hhea", "maxp"))
    upm = _u16(head, 18)
    if not 16 <= upm <= 16384:
        raise FontFileError(f"unitsPerEm {upm} is out of range")
    ascender, descender, line_gap = _i16(hhea, 4), _i16(hhea, 6), _i16(hhea, 8)
    n_hmetrics, num_glyphs = _u16(hhea, 34), _u16(maxp, 4)
    hmtx = _table(data, tables, "hmtx")
    if n_hmetrics < 1 or len(hmtx) < 4 * n_hmetrics:
        raise FontFileError("hmtx is shorter than numberOfHMetrics")

    def advance(gid: int) -> int:
        if gid >= num_glyphs:
            raise FontFileError(f"glyph {gid} is outside numGlyphs")
        return _u16(hmtx, 4 * min(gid, n_hmetrics - 1))

    wanted = set(codepoints)
    gids = _cmap(_table(data, tables, "cmap"), wanted)
    advances = {cp: advance(gid) for cp, gid in sorted(gids.items())}
    layout = {tag: _layout(_table(data, tables, tag), tag, set(gids.values())) for tag in ("GSUB", "GPOS")
              if tag in tables}
    return FontInfo(sha256=hashlib.sha256(data).hexdigest(), sfnt_format=kind, units_per_em=upm,
                    ascender=ascender, descender=descender, line_gap=line_gap, num_glyphs=num_glyphs,
                    names=_names(_table(data, tables, "name")), advances=advances,
                    missing=tuple(sorted(wanted - set(advances))),
                    features={k: v[0] for k, v in layout.items()}, active={k: v[1] for k, v in layout.items()})
