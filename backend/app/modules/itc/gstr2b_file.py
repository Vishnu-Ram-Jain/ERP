"""Read a GSTR-2B JSON file as the GST portal gives it (GST Phase 2, section 4). Pure: no database, nothing is saved.

Two published layouts are read: the one until late 2024 with the tax per item, and the present one with the totals per
document, the rejected documents and the reversed credit. A file is taken whole or not at all: an unknown section, a
missing field, an amount that is not a number or totals that do not add up refuse it with the place where it stopped.
"""
import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.common.gstin import GSTIN_RE
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.itc.models import AVAILABLE, HEADS, REJECTED, REVERSED, UNAVAILABLE
from app.modules.itc.register import doc_key

MAX_PARTS, MAX_BYTES, MAX_DOCUMENTS = 20, 10 * 1024 * 1024, 20000
_ZERO = Decimal("0")
_LIMIT = Decimal("999999999999.99")
_ROUNDING = Decimal("1.00")                    # between a section's documents and its own total
# section: (list of documents, number, original number, original date)
_SECTIONS = {"b2b": ("inv", "inum", None, None), "b2ba": ("inv", "inum", "oinum", "oidt"),
             "cdnr": ("nt", "ntnum", None, None), "cdnra": ("nt", "ntnum", "ontnum", "ontdt"),
             "ecom": ("inv", "inum", None, None), "ecoma": ("inv", "inum", "oinum", "oidt")}
_OTHER = ("isd", "isda", "impg", "impga", "impgsez", "impgseza", "impgasez")     # not expected for the shop
_DATA = {"gstin", "rtnprd", "version", "gendt", "itcsumm", "cpsumm", "docdata", "docRejdata", "cpSummRej", "fc", "filenum"}
NAMES = {"b2b": "Invoices", "b2ba": "Amended invoices", "cdnr": "Credit and debit notes", "cdnra": "Amended notes",
         "ecom": "Through an e-commerce operator", "ecoma": "Amended, e-commerce operator"}


class NotReadable(ValidationError):
    """The file cannot be used; nothing was saved."""


def _stop(where: str, what: str) -> None:
    raise NotReadable(f"This GSTR-2B file cannot be used: {what} (at {where}). Nothing was saved.",
                      details={"where": where, "saved": False})


@dataclass
class Line:
    section: str
    list: str
    doc_type: str
    supplier_gstin: str
    supplier_name: str
    doc_no: str
    doc_key: str
    doc_date: dt.date
    value: Decimal
    place_of_supply: str
    reverse_charge: bool
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    cess: Decimal
    reason_code: str = ""
    original_no: str = ""
    original_date: dt.date | None = None
    supplier_filed_on: dt.date | None = None
    supplier_period: str = ""
    portal_action: str = ""


@dataclass
class File:
    gstin: str
    period: str
    layout: str
    generated_on: dt.date | None
    parts: int
    sha256: str
    lines: list[Line] = field(default_factory=list)

    @property
    def totals(self) -> dict:
        """Documents and tax of each section, as saved with the import."""
        out: dict[str, dict] = {}
        for ln in self.lines:
            t = out.setdefault(f"{ln.list}:{ln.section}", {"documents": 0, "taxable": _ZERO, **dict.fromkeys(HEADS, _ZERO)})
            t["documents"] += 1
            for k in ("taxable", *HEADS):
                t[k] += getattr(ln, k)
        return {k: {a: b if a == "documents" else str(b) for a, b in v.items()} for k, v in out.items()}


# ------------------------------------------------------------------ values
def _object(v, where: str) -> dict:
    if not isinstance(v, dict):
        _stop(where, "a group of fields was expected")
    return v


def _array(v, where: str) -> list:
    if not isinstance(v, list):
        _stop(where, "a list was expected")
    return v


def _text(o: dict, key: str, where: str, *, most: int, needed: bool = True) -> str:
    v = o.get(key)
    if v is None or v == "":
        if needed:
            _stop(f"{where}.{key}", "a required field is missing")
        return ""
    if not isinstance(v, str) or len(v.strip()) > most or any(ord(c) < 32 for c in v):
        _stop(f"{where}.{key}", "the text is not in the expected form")
    return v.strip()


def _day(o: dict, key: str, where: str, *, needed: bool = True) -> dt.date | None:
    v = _text(o, key, where, most=10, needed=needed)
    if not v:
        return None
    try:
        return dt.datetime.strptime(v, "%d-%m-%Y").date()
    except ValueError:
        _stop(f"{where}.{key}", "the date is not in the form DD-MM-YYYY")


def _month(v: str, where: str) -> str:
    if not re.fullmatch(r"(0[1-9]|1[0-2])20[0-9]{2}", v):
        _stop(where, "the month is not in the form MMYYYY")
    return f"{v[2:]}-{v[:2]}"


def _amount(o: dict, key: str, where: str, *, needed: bool = True) -> Decimal:
    v = o.get(key)
    if v is None and not needed:
        return _ZERO
    if isinstance(v, bool) or not isinstance(v, (int, Decimal)):
        _stop(f"{where}.{key}", "an amount is missing or is not a number")
    v = Decimal(v)
    if v < 0 or v > _LIMIT:
        _stop(f"{where}.{key}", "an amount is below zero or too large")
    return money(v)


def _one_of(o: dict, key: str, where: str, allowed: tuple[str, ...], *, needed: bool = True) -> str:
    v = _text(o, key, where, most=5, needed=needed)
    if v and v not in allowed:
        _stop(f"{where}.{key}", f"the value “{v}” is not known")
    return v


def _bad_number(_):
    raise ValueError


# ------------------------------------------------------------------ one document
def _document(o: dict, section: str, listed: str | None, supplier: dict, where: str) -> tuple[Line, bool]:
    _, number, original, original_day = _SECTIONS[section]
    note = section in ("cdnr", "cdnra")
    per_item = "txval" not in o and "items" in o
    if per_item:
        sums = dict.fromkeys(("txval", *HEADS, "cess"), _ZERO)
        items = _array(o["items"], f"{where}.items")
        if not items:
            _stop(f"{where}.items", "the document has no amounts")
        for n, i in enumerate(items):
            for k in sums:
                sums[k] += _amount(_object(i, f"{where}.items[{n}]"), k, f"{where}.items[{n}]", needed=k == "txval")
    else:
        sums = {k: _amount(o, k, where, needed=k == "txval") for k in ("txval", *HEADS, "cess")}
    available = _one_of(o, "itcavl", where, ("Y", "N", "T"))
    no = _text(o, number, where, most=60)
    return Line(
        section=section, list=listed or (AVAILABLE if available == "Y" else UNAVAILABLE),
        doc_type={"C": "CN", "D": "DN"}[_one_of(o, "typ", where, ("C", "D"))] if note else "INV",
        **supplier, doc_no=no, doc_key=doc_key(no), doc_date=_day(o, "dt", where), value=_amount(o, "val", where),
        place_of_supply=_text(o, "pos", where, most=2, needed=False), reverse_charge=_one_of(o, "rev", where, ("Y", "N")) == "Y",
        taxable=sums["txval"], cgst=sums["cgst"], sgst=sums["sgst"], igst=sums["igst"], cess=sums["cess"],
        reason_code=_text(o, "rsn", where, most=10, needed=False),
        original_no=_text(o, original, where, most=60) if original else "",
        original_date=_day(o, original_day, where) if original_day else None,
        portal_action=_text(o, "imsStatus", where, most=10, needed=False)), per_item


def _section(rows, section: str, listed: str | None, where: str, out: list[Line], per_item: set[bool]) -> None:
    for n, s in enumerate(_array(rows, where)):
        at = f"{where}[{n}]"
        s = _object(s, at)
        gstin = _text(s, "ctin", at, most=15).upper()
        if not GSTIN_RE.match(gstin):
            _stop(f"{at}.ctin", "the supplier's GSTIN is not in the GST format")
        month = _text(s, "supprd", at, most=6, needed=False)
        supplier = {"supplier_gstin": gstin, "supplier_name": _text(s, "trdnm", at, most=500, needed=False)[:200],
                    "supplier_filed_on": _day(s, "supfildt", at, needed=False),
                    "supplier_period": _month(month, f"{at}.supprd") if month else ""}
        key = _SECTIONS[section][0]
        documents = _array(s.get(key), f"{at}.{key}")
        for m, o in enumerate(documents):
            spot = f"{at}.{key}[{m}]"
            line, items = _document(_object(o, spot), section, listed, supplier, spot)
            out.append(line)
            per_item.add(items)
            if len(out) > MAX_DOCUMENTS:
                _stop(where, f"there are more than {MAX_DOCUMENTS} documents")


def _group(data: dict, listed: str | None, where: str, out: list[Line], per_item: set[bool]) -> None:
    for name, rows in data.items():
        at = f"{where}.{name}"
        if name in _SECTIONS:
            _section(rows, name, listed, at, out, per_item)
        elif name == "itcrev" and listed != REVERSED:
            for n, o in enumerate(_array(rows, at)):
                _group(_object(o, f"{at}[{n}]"), listed or REVERSED, f"{at}[{n}]", out, per_item)
        elif name in _OTHER:
            if rows:
                _stop(at, "it holds imports or credit from a head office, which the shop does not have. Ask for help before going on")
        elif rows:
            _stop(at, "this part is not known to the ERP")


# ------------------------------------------------------------------ the totals of the file itself
def _declared(summary: dict, where: str) -> dict[str, tuple[int, Decimal, Decimal]]:
    """{section: (documents, taxable, tax)} as the portal's own supplier summary says."""
    out = {}
    for name in _SECTIONS:
        if name not in summary:
            continue
        count, value, tax = 0, _ZERO, _ZERO
        for n, s in enumerate(_array(summary[name], f"{where}.{name}")):
            at = f"{where}.{name}[{n}]"
            s = _object(s, at)
            if not isinstance(s.get("ttldocs"), int) or isinstance(s["ttldocs"], bool):
                _stop(f"{at}.ttldocs", "the number of documents is missing")
            count += s["ttldocs"]
            value += _amount(s, "txval", at)
            tax += sum((_amount(s, h, at, needed=False) for h in HEADS), _ZERO)
        out[name] = (count, value, tax)
    return out


def _check_totals(summaries: list[dict], lines: list[Line], where: str) -> None:
    found: dict[str, tuple[int, Decimal, Decimal]] = {}
    for ln in lines:
        c, v, t = found.get(ln.section, (0, _ZERO, _ZERO))
        found[ln.section] = (c + 1, v + ln.taxable, t + ln.cgst + ln.sgst + ln.igst)
    # Every part may repeat the summary of the whole month, or carry only its own.
    summed: dict[str, tuple[int, Decimal, Decimal]] = {}
    for s in summaries:
        for k, v in s.items():
            a = summed.get(k, (0, _ZERO, _ZERO))
            summed[k] = tuple(x + y for x, y in zip(a, v))
    none = (0, _ZERO, _ZERO)

    def agrees(said: dict) -> str:
        for k in sorted({*found, *said}):
            a, b = found.get(k, none), said.get(k, none)
            if a[0] != b[0] or abs(a[1] - b[1]) > _ROUNDING or abs(a[2] - b[2]) > _ROUNDING:
                return (f"{NAMES[k]}: the file says {b[0]} document(s) with {b[2]:,.2f} GST, but it holds {a[0]} with {a[2]:,.2f}")
        return ""
    wrong = agrees(summaries[0]) if summaries else agrees({})
    if wrong and (len(summaries) < 2 or agrees(summed)):
        _stop(where, wrong + ". A part may be missing")


# ------------------------------------------------------------------ the whole file
def read(parts: list[bytes]) -> File:
    if not 1 <= len(parts) <= MAX_PARTS:
        raise NotReadable(f"Choose the GSTR-2B file, or all its parts (at most {MAX_PARTS}).")
    prints = sorted(hashlib.sha256(p).hexdigest() for p in parts)
    if len(set(prints)) != len(prints):
        raise NotReadable("The same part was chosen twice. Nothing was saved.")
    sha = prints[0] if len(prints) == 1 else hashlib.sha256("".join(prints).encode()).hexdigest()
    lines: list[Line] = []
    rejected: list[Line] = []
    per_item: set[bool] = set()
    summaries, refused, heads, numbers = [], [], set(), []
    expected = 1
    generated = None
    for n, raw in enumerate(parts, start=1):
        at = f"part {n}" if len(parts) > 1 else "file"
        if len(raw) > MAX_BYTES:
            raise NotReadable("The file is too large. Nothing was saved.")
        try:
            top = json.loads(raw.decode("utf-8-sig"), parse_float=Decimal, parse_constant=_bad_number)
        except (ValueError, RecursionError, ArithmeticError):
            raise NotReadable("This is not a JSON file of the GST portal. In GSTR-2B choose “Download GSTR-2B details (JSON)”. "
                              "Nothing was saved.") from None
        top = _object(top, at)
        data = _object(top.get("data"), f"{at}.data")
        if isinstance(data.get("data"), dict):                     # some downloads wrap it twice
            data = data["data"]
        for k in data:
            if k not in _DATA:
                _stop(f"{at}.data.{k}", "this part is not known to the ERP")
        heads.add((_text(data, "gstin", f"{at}.data", most=15).upper(),
                   _month(_text(data, "rtnprd", f"{at}.data", most=6), f"{at}.data.rtnprd")))
        generated = _day(data, "gendt", f"{at}.data", needed=False) or generated
        count = data.get("fc", top.get("fc", 1))
        if not isinstance(count, int) or isinstance(count, bool) or count < 1:
            _stop(f"{at}.fc", "the number of parts is not known")
        expected = max(expected, count)
        number = data.get("filenum", top.get("filenum"))
        numbers.append(number)
        _group(_object(data.get("docdata"), f"{at}.data.docdata"), None, f"{at}.data.docdata", lines, per_item)
        if data.get("docRejdata"):
            _group(_object(data["docRejdata"], f"{at}.data.docRejdata"), REJECTED, f"{at}.data.docRejdata", rejected, per_item)
        summaries.append(_declared(_object(data.get("cpsumm"), f"{at}.data.cpsumm"), f"{at}.data.cpsumm"))
        if "cpSummRej" in data:
            refused.append(_declared(_object(data["cpSummRej"] or {}, f"{at}.data.cpSummRej"), f"{at}.data.cpSummRej"))
    if len(heads) != 1:
        raise NotReadable("The parts are of different months or GSTINs. Nothing was saved.")
    given = [x for x in numbers if x is not None]
    if expected != len(parts) and (expected > 1 or len(given) == len(parts)) or len(set(map(str, given))) != len(given):
        raise NotReadable(f"This GSTR-2B has {expected} part(s), but {len(parts)} were chosen. Choose all of them together. "
                          "Nothing was saved.")
    if len(per_item) > 1:
        raise NotReadable("The file mixes two layouts. Nothing was saved.")
    _check_totals(summaries, [ln for ln in lines if ln.list != REVERSED], "data.cpsumm")
    if refused:
        _check_totals(refused, [ln for ln in rejected if ln.list == REJECTED], "data.cpSummRej")
    (gstin, period), = heads
    return File(gstin, period, "items" if True in per_item else "totals", generated, len(parts), sha, [*lines, *rejected])
