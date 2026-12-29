"""The GSTR-1 and provisional GSTR-3B working papers of a month (GST Phase 1B, sections 3.17 and 3.18).

Everything is worked out from the issued documents of the month and the corrections placed in it. Nothing is stored here
and nothing is filed: the accountant files on the portal. A credit note counts as a minus. A consumer's note lowers
Table 7 and is counted in Table 13; it is never placed in Table 9B too.
"""
import calendar
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.gst import documents as docs
from app.modules.gst.document_models import (
    ADJUSTS,
    CN,
    DN,
    DOC_CANCELLED,
    INV,
    ISSUED,
    MI,
    SI,
    SUPERSEDED,
    GstDocument,
    GstDocumentLine,
    GstDocumentLink,
)
from app.modules.gst.return_models import C_OPEN, C_WITHDRAWN, FILED_WRONG, R_LATER, GstCorrection

_ZERO = Decimal("0")
FIGURES = ("taxable", "cgst", "sgst", "igst")
# An other-State invoice above this value to a buyer without a GSTIN is reported one by one (since August 2024).
LARGE = Decimal("100000")
B2B, LARGE_B2C, CONSUMER, NOTES, INWARD = "4", "5", "7", "9B", "13"
AMENDS = {B2B: "9A", LARGE_B2C: "9A", NOTES: "9C", CONSUMER: "10"}
TABLES = {B2B: "Business sales", LARGE_B2C: "Large other-State consumer sales", CONSUMER: "Other consumer sales",
          NOTES: "Notes to business buyers and on Table 5 invoices", "9A": "Corrected invoices of earlier months",
          "9C": "Corrected notes of earlier months", "10": "Corrected consumer sales of earlier months"}
# Table 13: nature of the document. Only how Self-Invoices go into it is not confirmed yet.
SERIES = {INV: "Invoices for outward supply", MI: "Metal Invoices (outward supply)", DN: "Debit Notes", CN: "Credit Notes",
          SI: "Self-Invoices (to check)"}
PROVISIONAL = "Provisional working paper: not a return-ready liability"


class Figures(BaseModel):
    taxable: Decimal = _ZERO
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO

    @property
    def tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst

    @property
    def zero(self) -> bool:
        return not any(getattr(self, k) for k in FIGURES)

    def plus(self, other, sign: int = 1) -> "Figures":
        return Figures(**{k: getattr(self, k) + sign * Decimal(getattr(other, k)) for k in FIGURES})

    def agrees(self, other: "Figures") -> bool:
        return all(getattr(self, k) == getattr(other, k) for k in FIGURES)

    @classmethod
    def of(cls, data: dict) -> "Figures":
        return cls(**{k: Decimal(str(data.get(k) or 0)) for k in FIGURES})


def first_day(period: str) -> dt.date:
    return dt.date(int(period[:4]), int(period[5:]), 1)


def last_day(period: str) -> dt.date:
    d = first_day(period)
    return d.replace(day=calendar.monthrange(d.year, d.month)[1])


def next_month(period: str) -> str:
    return f"{last_day(period) + dt.timedelta(days=1):%Y-%m}"


def sign(d: GstDocument) -> int:
    return -1 if d.doc_type == CN else 1


# ------------------------------------------------------------------ the documents of a month
@dataclass
class Month:
    """Every statutory document of a month, its lines, and the GSTR-1 table each one belongs to."""
    period: str
    documents: list[GstDocument]
    lines: dict[int, list[GstDocumentLine]]
    tables: dict[int, str]
    links: dict[int, list[GstDocumentLink]] = field(default_factory=dict)

    @property
    def counted(self) -> list[GstDocument]:
        """What the month reports: issued, and with an effect on the tax."""
        return [d for d in self.documents if d.status == ISSUED and d.gst_effective]

    @property
    def outward(self) -> list[GstDocument]:
        return [d for d in self.counted if d.doc_type != SI]

    @property
    def no_effect(self) -> list[GstDocument]:
        return [d for d in self.documents if d.status == ISSUED and not d.gst_effective]


def _is_large(d: GstDocument) -> bool:
    return not d.party_gstin and d.supply == "inter" and d.total > LARGE


async def month(session: AsyncSession, period: str) -> Month:
    rows = list((await session.execute(select(GstDocument).where(
        GstDocument.reporting_period == period, GstDocument.statutory.is_(True))
        .order_by(GstDocument.document_date, GstDocument.id).execution_options(populate_existing=True))).scalars())
    return Month(period, rows, await docs.lines_of(session, [d.id for d in rows]), *await tables_of(session, rows))


async def tables_of(session: AsyncSession, rows: list[GstDocument]) -> tuple[dict[int, str], dict[int, list[GstDocumentLink]]]:
    links: dict[int, list[GstDocumentLink]] = {}
    notes = [d.id for d in rows if d.doc_type in (CN, DN)]
    if notes:
        for k in (await session.execute(select(GstDocumentLink).where(
                GstDocumentLink.document_id.in_(notes), GstDocumentLink.relation == ADJUSTS))).scalars():
            links.setdefault(k.document_id, []).append(k)
    ids = {k.related_document_id for v in links.values() for k in v if k.related_document_id}
    large = {d.id for d in (await session.execute(select(GstDocument).where(GstDocument.id.in_(ids)))).scalars()
             if _is_large(d)} if ids else set()
    out = {}
    for d in rows:
        note = d.doc_type in (CN, DN)
        out[d.id] = (INWARD if d.doc_type == SI else NOTES if note and (
            d.party_gstin or any(k.related_document_id in large for k in links.get(d.id, []))) else
            CONSUMER if note else B2B if d.party_gstin else LARGE_B2C if _is_large(d) else CONSUMER)
    return out, links


def total(rows: list[GstDocument]) -> Figures:
    out = Figures()
    for d in rows:
        out = out.plus(d, sign(d))
    return out


# ------------------------------------------------------------------ corrections
def change(c: GstCorrection, d: GstDocument) -> Figures:
    """What a correction adds to the return it is placed in."""
    s = sign(d)
    return Figures().plus(Figures.of(c.correct_figures), s).plus(Figures.of(c.filed_figures), -s)


async def corrections(session: AsyncSession, *where) -> list[tuple[GstCorrection, GstDocument]]:
    """Corrections of a wrongly filed document, not withdrawn, with the document."""
    return [(c, d) for c, d in (await session.execute(
        select(GstCorrection, GstDocument).join(GstDocument, GstDocument.id == GstCorrection.document_id)
        .where(GstCorrection.kind == FILED_WRONG, GstCorrection.status != C_WITHDRAWN, *where)
        .order_by(GstCorrection.id).execution_options(populate_existing=True))).all()]


# ------------------------------------------------------------------ GSTR-1
class ReturnRow(Figures):
    id: int
    doc_type: str
    title: str
    doc_no: str
    document_date: dt.date
    party_name: str
    party_gstin: str
    place_of_supply: str
    table: str
    rate: Decimal
    total: Decimal
    original: str = ""


class PlaceRow(Figures):
    place_of_supply: str
    supply: str
    rate: Decimal


class HsnRow(Figures):
    business: bool
    hsn_code: str
    unit_code: str
    rate: Decimal
    quantity: Decimal


class SeriesRow(BaseModel):
    doc_type: str
    nature: str
    first_no: str
    last_no: str
    total: int
    cancelled: int
    net: int


class AmendmentRow(Figures):
    """An amendment of an earlier month placed in this one: ``taxable`` to ``igst`` are the difference."""
    correction_id: int
    table: str
    doc_no: str
    document_date: dt.date
    party_name: str
    party_gstin: str
    period: str
    filed: Figures
    correct: Figures
    reported: bool


class TableRow(Figures):
    table: str
    title: str
    documents: int


class Gstr1(BaseModel):
    period: str
    tables: list[TableRow]
    documents: Figures                         # this month's own documents
    amendments_total: Figures
    total: Figures                             # what the portal should show
    rows: list[ReturnRow]
    consumers: list[PlaceRow]
    amendments: list[AmendmentRow]
    hsn: list[HsnRow]
    series: list[SeriesRow]
    no_effect: list[ReturnRow]                 # issued too late to lower the tax: never in the return


def _rate(m: Month, d: GstDocument) -> Decimal:
    return m.lines[d.id][0].tax_rate if m.lines[d.id] else _ZERO


def row_of(m: Month, d: GstDocument) -> ReturnRow:
    return ReturnRow(id=d.id, doc_type=d.doc_type, title=docs.TITLES[d.doc_type], doc_no=d.doc_no, document_date=d.document_date,
                     party_name=d.party_name, party_gstin=d.party_gstin, place_of_supply=docs.place_name(d.place_of_supply),
                     table=m.tables[d.id], rate=_rate(m, d), total=sign(d) * d.total,
                     original=", ".join(k.original_no for k in m.links.get(d.id, [])),
                     **Figures().plus(d, sign(d)).model_dump())


def _grouped(items, model, key):
    """Sum figures by key; ``items``: (key values, figures, sign[, quantity])."""
    out: dict[tuple, dict] = {}
    for values, x, s, quantity in items:
        k = tuple(values.values())
        row = out.setdefault(k, {**values, **dict.fromkeys(FIGURES, _ZERO), "quantity": _ZERO})
        for f in FIGURES:
            row[f] += s * getattr(x, f)
        row["quantity"] += s * quantity
    return [model(**{k: v for k, v in r.items() if k in model.model_fields}) for r in sorted(out.values(), key=key)]


def consumers(m: Month) -> list[PlaceRow]:
    return _grouped([({"place_of_supply": docs.place_name(d.place_of_supply), "supply": d.supply, "rate": ln.tax_rate}, ln, sign(d),
                      _ZERO) for d in m.outward if m.tables[d.id] == CONSUMER for ln in m.lines[d.id]], PlaceRow,
                    lambda r: (r["supply"] != "intra", r["place_of_supply"], r["rate"]))


def hsn(m: Month) -> list[HsnRow]:
    return _grouped([({"business": bool(d.party_gstin), "hsn_code": ln.hsn_code, "unit_code": ln.unit_code,
                       "rate": ln.tax_rate}, ln, sign(d), ln.quantity) for d in m.outward for ln in m.lines[d.id]], HsnRow,
                    lambda r: (not r["business"], r["hsn_code"], r["unit_code"], r["rate"]))


def series_of(doc_no: str) -> str:
    """A number without its counter: the series of one branch and year, e.g. CN2627 or CN2627-02."""
    return doc_no.rsplit("-", 1)[0]


def number_of(doc_no: str) -> int:
    tail = doc_no.rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def series(m: Month) -> list[SeriesRow]:
    out = []
    for t, nature in SERIES.items():
        last: dict[tuple[str, str], str] = {}
        for d in m.documents:
            if d.doc_type == t and d.status != SUPERSEDED:
                last[d.fy, d.doc_no] = d.status
        for fy, one in sorted({(fy, series_of(no)) for fy, no in last}):
            nos = sorted((n for f, n in last if (f, series_of(n)) == (fy, one)), key=number_of)
            gone = sum(last[fy, n] == DOC_CANCELLED for n in nos)
            out.append(SeriesRow(doc_type=t, nature=nature, first_no=nos[0], last_no=nos[-1], total=len(nos), cancelled=gone,
                                 net=len(nos) - gone))
    return out


async def amendments(session: AsyncSession, period: str) -> list[AmendmentRow]:
    pairs = await corrections(session, GstCorrection.target_period == period, GstCorrection.route == R_LATER)
    tables, _ = await tables_of(session, [d for _, d in pairs])
    return [AmendmentRow(correction_id=c.id, table=AMENDS.get(tables[d.id], tables[d.id]), doc_no=d.doc_no,
                         document_date=d.document_date, party_name=d.party_name, party_gstin=d.party_gstin, period=c.period,
                         filed=Figures.of(c.filed_figures), correct=Figures.of(c.correct_figures), reported=c.status != C_OPEN,
                         **change(c, d).model_dump()) for c, d in pairs]


async def gstr1(session: AsyncSession, m: Month) -> Gstr1:
    rows = [row_of(m, d) for d in m.outward]
    changed = await amendments(session, m.period)
    by_table = {t: [r for r in rows if r.table == t] for t in (B2B, LARGE_B2C, CONSUMER, NOTES)}
    by_table |= {t: [r for r in changed if r.table == t] for t in ("9A", "9C", "10")}

    def add(items) -> Figures:
        out = Figures()
        for r in items:
            out = out.plus(r)
        return out
    own, amended = add(rows), add(changed)
    return Gstr1(period=m.period, documents=own, amendments_total=amended, total=own.plus(amended), rows=rows,
                 tables=[TableRow(table=t, title=TABLES[t], documents=len(v), **add(v).model_dump()) for t, v in by_table.items()],
                 consumers=consumers(m), amendments=changed, hsn=hsn(m), series=series(m),
                 no_effect=[row_of(m, d) for d in m.no_effect])


# ------------------------------------------------------------------ GSTR-3B
class Missing(BaseModel):
    """Something the provisional paper does not settle, with the amount where it is known."""
    code: str
    text: str
    count: int | None = None
    value: Decimal | None = None
    tax: Decimal | None = None


class Gstr3b(BaseModel):
    period: str
    heading: str = PROVISIONAL
    outward: Figures                           # 3.1(a), as GSTR-1 gives it
    inward_reverse: Figures                    # 3.1(d), from Self-Invoices
    other_states: list[PlaceRow]               # 3.2, consumers only
    missing: list[Missing] = []


def gstr3b(m: Month, one: Gstr1) -> Gstr3b:
    others = _grouped([({"place_of_supply": docs.place_name(d.place_of_supply), "supply": "inter", "rate": _ZERO}, d, sign(d), _ZERO)
                       for d in m.outward if d.supply == "inter" and not d.party_gstin], PlaceRow,
                      lambda r: r["place_of_supply"])
    return Gstr3b(period=m.period, outward=one.total, inward_reverse=total([d for d in m.counted if d.doc_type == SI]),
                  other_states=others)
