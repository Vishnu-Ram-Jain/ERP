"""Read the credit register and the GSTR-2B comparison (GST Phase 2, sections 3 and 4). Nothing is written here."""
import datetime as dt
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.gst import periods
from app.modules.gst.document_models import CN
from app.modules.gst.returns import first_day, last_day, next_month
from app.modules.itc import decisions, engine, matching
from app.modules.itc.amounts import NONE, Tax, TaxOut
from app.modules.itc.models import (
    ACTIVE,
    AMENDMENT,
    BLOCKED,
    CANCELLED,
    CLAIMED,
    CURRENT,
    DIFFERENCE,
    DUPLICATE,
    ELIGIBLE,
    HOLD,
    LATER,
    MOVE,
    NOT_OURS,
    PENDING,
    PERMANENT,
    PLANNED,
    POSTED,
    PROBABLE,
    REDUCED,
    REJECTED,
    REMOVED,
    REVERSE,
    REVERSED,
    TEMPORARY,
    UNAVAILABLE,
    WITHDRAWN,
    ItcDocument,
    ItcEntry,
    ItcMatch,
)

_ZERO = Decimal("0")
AMOUNTS = ("tax", "pending", "eligible", "claimed", "blocked", "temporary", "permanent", "reduced")
READY, WAITING, DONE, NEEDS = "ready", "waiting", "done", "decide"
NO_RESULT = "none"
Result = Literal["", "none", "exact", "difference", "probable", "amended", "later", "duplicate"]
ONLY_2B, ONLY_ERP, REPLACED = "only_gstr2b", "only_erp", "replaced"


class RegisterRow(BaseModel):
    id: int
    status: str
    source: str                                # purchase | silver | bill | note
    source_id: int
    ref: str
    entry_date: dt.date
    period: str
    supplier_name: str
    supplier_gstin: str
    doc_type: str
    doc_no: str
    doc_date: dt.date | None
    route: str
    taxable: Decimal
    tax: Decimal
    pending: Decimal
    eligible: Decimal                          # confirmed; its GSTR-3B is not recorded yet
    claimed: Decimal                           # in a recorded GSTR-3B
    blocked: Decimal
    temporary: Decimal
    permanent: Decimal
    reduced: Decimal
    ready: Decimal                             # what may be confirmed now
    state: str                                 # ready | waiting | decide | done
    waiting_for: str                           # the first thing that is missing
    match_result: str
    match_period: str | None
    claim_month: str | None
    claim_limit: dt.date | None
    last_day_180: dt.date | None
    liability_period: str | None
    discharged: bool
    reasons: list[str]


class EntryOut(BaseModel):
    id: int
    kind: str
    from_state: str | None
    to_state: str
    cause: str
    cause_name: str
    amount: TaxOut
    period: str
    status: str
    reason: str
    entry_date: dt.date
    created_at: dt.datetime
    created_by_name: str


class LineOut(BaseModel):
    id: int
    section: str
    list: str
    period: str
    supplier_gstin: str
    supplier_name: str
    doc_type: str
    doc_no: str
    doc_date: dt.date
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    tax: Decimal
    reverse_charge: bool
    reason_code: str
    original_no: str


class ReasonOut(BaseModel):
    entry_id: int
    cause: str
    cause_name: str
    amount: TaxOut
    period: str
    reason: str


class RegisterDetail(BaseModel):
    row: RegisterRow
    recorded: TaxOut
    states: dict[str, TaxOut]                  # planned movements included
    filed: dict[str, TaxOut]                   # only what recorded returns contain
    checks: list[decisions.Check]
    can_confirm: TaxOut
    needs_reason: bool                         # the GSTR-2B differs from our record
    differences: dict[str, Decimal]
    match_id: int | None
    line: LineOut | None
    open_reasons: list[ReasonOut]
    entries: list[EntryOut]


def _source(d: ItcDocument) -> tuple[str, int]:
    for name, i in (("purchase", d.purchase_id), ("silver", d.dealer_transaction_id), ("bill", d.supplier_bill_id),
                    ("note", d.credit_note_id)):
        if i is not None:
            return name, i
    raise AssertionError("a credit record without a source")


def _row(f: decisions.Facts, filed: set[str]) -> RegisterRow:
    d, b = f.doc, f.balance
    month = decisions.claim_month(f)
    while month in filed:
        month = next_month(month)
    bad = [c.text for c in decisions.checks(f, month) if not c.ok]
    open_ = b.now[PENDING]
    ready = decisions.suggested(f) if not bad else NONE
    if d.status == CANCELLED:
        state, why = (NEEDS, "The entry was cancelled, but its GST is claimed") if b.in_play.total else (DONE, "")
    elif not b.in_play.within(Tax.of(d)):
        state, why = NEEDS, "The entry was changed after its GST was claimed"
    elif not open_.total:
        state, why = DONE, ""
    elif ready.total:
        state, why = READY, ""
    else:
        state, why = WAITING, bad[0] if bad else "The GSTR-2B shows less GST"
    if d.doc_type == CN:                       # it lowers the invoice's own credit; here it is only compared with the GSTR-2B
        state, why = DONE, ""
    source, source_id = _source(d)
    sign = -1 if d.doc_type == CN else 1
    claimed = b.now[CLAIMED].minus(f.planned)
    return RegisterRow(
        id=d.id, status=d.status, source=source, source_id=source_id, ref=d.source_ref, entry_date=d.entry_date,
        period=periods.month_of(d.entry_date), supplier_name=d.supplier_name, supplier_gstin=d.supplier_gstin, doc_type=d.doc_type,
        doc_no=d.doc_no, doc_date=d.doc_date, route=d.route, taxable=sign * d.taxable, tax=sign * Tax.of(d).total, pending=open_.total,
        eligible=b.now[ELIGIBLE].plus(f.planned).total, claimed=claimed.total, blocked=b.now[BLOCKED].total,
        temporary=b.now[TEMPORARY].total, permanent=b.now[PERMANENT].total, reduced=b.now[REDUCED].total, ready=ready.total,
        state=state, waiting_for=why, match_result=f.match.result if f.match else "", match_period=f.line_period,
        claim_month=month if open_.total else None, claim_limit=d.claim_limit, last_day_180=d.last_day_180,
        liability_period=d.liability_period, discharged=decisions.discharged(d, filed), reasons=[r.cause for r in b.reasons])


async def _facts(session: AsyncSession, docs: list[ItcDocument]) -> tuple[dict[int, decisions.Facts], dict[int, list]]:
    entries = await engine.entries_of(session, [d.id for d in docs])
    return await decisions.facts(session, docs, entries), entries


@dataclass
class Filter:
    period: str | None = None                  # month of our entry
    state: str | None = None                   # pending, eligible, claimed, ... or ready / waiting / decide
    source: str | None = None
    supplier: str = ""                         # part of the name or GSTIN
    place: str = ""                            # state code in the GSTIN
    result: str = ""                           # of the GSTR-2B; NO_RESULT = should be there and is not
    claimed_in: tuple[str, ...] = ()           # months of the return that claims it

    def fits(self, name: str, gstin: str) -> bool:
        text = self.supplier.strip().lower()
        return (not text or text in name.lower() or text in gstin.lower()) and (not self.place or gstin[:2] == self.place)


async def claimed_in(session: AsyncSession, months) -> dict[int, Decimal]:
    """{record: GST claimed for the first time in the recorded returns of these months}"""
    out: dict[int, Decimal] = {}
    for e in (await session.execute(select(ItcEntry).where(ItcEntry.period.in_(list(months)), ItcEntry.kind == MOVE,
                                                           ItcEntry.from_state == ELIGIBLE, ItcEntry.to_state == CLAIMED,
                                                           ItcEntry.status == POSTED))).scalars():
        out[e.document_id] = out.get(e.document_id, _ZERO) + Tax.of(e).total
    return out


async def register(session: AsyncSession, flt: Filter) -> list[RegisterRow]:
    D = ItcDocument
    stmt = select(D).order_by(D.entry_date.desc(), D.id.desc())
    if flt.period:
        stmt = stmt.where(D.entry_date >= first_day(flt.period), D.entry_date <= last_day(flt.period))
    if flt.source:
        column = {"purchase": D.purchase_id, "silver": D.dealer_transaction_id, "bill": D.supplier_bill_id, "note": D.credit_note_id}
        stmt = stmt.where(column[flt.source].is_not(None))
    docs = list((await session.execute(stmt)).scalars())
    facts, _ = await _facts(session, docs)
    filed = await engine.filed_months(session)
    rows = [_row(facts[d.id], filed) for d in docs]
    # A cancelled entry whose GST was never claimed says nothing any more.
    rows = [r for r in rows if r.status == ACTIVE or r.claimed or r.temporary or r.permanent or r.blocked]
    rows = [r for r in rows if flt.fits(r.supplier_name, r.supplier_gstin)]
    if flt.result == NO_RESULT:
        rows = [r for r in rows if not r.match_result and r.route != REVERSE]
    elif flt.result:
        rows = [r for r in rows if r.match_result == flt.result]
    if flt.claimed_in:
        found = await claimed_in(session, flt.claimed_in)
        rows = [r for r in rows if r.id in found]
    if flt.state in (READY, WAITING, NEEDS):
        rows = [r for r in rows if r.state == flt.state]
    elif flt.state == "lost":
        rows = [r for r in rows if r.blocked or r.permanent]
    elif flt.state:
        rows = [r for r in rows if getattr(r, flt.state)]
    return rows


def _line_out(ln, period: str) -> LineOut:
    return LineOut(period=period, tax=ln.cgst + ln.sgst + ln.igst, **{k: getattr(ln, k) for k in (
        "id", "section", "list", "supplier_gstin", "supplier_name", "doc_type", "doc_no", "doc_date", "taxable", "cgst", "sgst",
        "igst", "reverse_charge", "reason_code", "original_no")})


async def detail(session: AsyncSession, document_id: int) -> RegisterDetail:
    from app.modules.sales.service import user_names
    d = await session.get(ItcDocument, document_id, populate_existing=True)
    if d is None:
        raise NotFoundError("Input credit record not found")
    facts, entries = await _facts(session, [d])
    f, mine = facts[d.id], entries[d.id]
    row = _row(f, await engine.filed_months(session))
    names = await user_names(session, {e.created_by for e in mine})
    checks = decisions.checks(f, row.claim_month or decisions.claim_month(f)) if f.balance.now[PENDING].total else []
    return RegisterDetail(
        row=row, recorded=Tax.of(d).out(), states={k: v.out() for k, v in f.balance.now.items() if k != REMOVED},
        filed={k: v.out() for k, v in f.balance.posted.items() if k != REMOVED}, checks=checks,
        can_confirm=(decisions.suggested(f) if all(c.ok for c in checks) else NONE).out(),
        needs_reason=decisions.differs(f, await matching.tolerance(session)),
        differences=matching.differences(f.line, d) if f.line is not None else {}, match_id=f.match.id if f.match else None,
        line=_line_out(f.line, f.line_period) if f.line is not None else None,
        open_reasons=[ReasonOut(entry_id=r.id, cause=r.cause, cause_name=decisions.CAUSE_NAMES[r.cause], amount=Tax.of(r).out(),
                                period=r.period, reason=r.reason) for r in f.balance.reasons],
        entries=[EntryOut(id=e.id, kind=e.kind, from_state=e.from_state, to_state=e.to_state, cause=e.cause,
                          cause_name=decisions.CAUSE_NAMES[e.cause], amount=Tax.of(e).out(), period=e.period, status=e.status,
                          reason=e.reason, entry_date=e.entry_date, created_at=e.created_at,
                          created_by_name=names.get(e.created_by, "")) for e in mine])


# ------------------------------------------------------------------ GSTR-2B of a month
class Suggestion(BaseModel):
    document_id: int
    ref: str
    supplier_name: str
    supplier_gstin: str
    doc_no: str
    doc_date: dt.date | None
    tax: Decimal
    why: str


class CompareRow(BaseModel):
    """One GSTR-2B line, or one of our documents that no GSTR-2B has."""
    key: str
    result: str
    line: LineOut | None
    document_id: int | None
    documents: int = 0
    ref: str = ""
    supplier_name: str
    supplier_gstin: str
    doc_no: str
    doc_date: dt.date | None
    our_taxable: Decimal | None = None
    our_tax: Decimal | None = None
    difference: Decimal | None = None          # GST: GSTR-2B less our record
    match_id: int | None = None
    decision: str = ""
    reason: str = ""
    automatic: bool = True
    already_reversed: Decimal = _ZERO          # a credit note whose GST was given back in an earlier month
    portal_action: str = ""                    # what the portal's own screen could be told; never sent by the ERP
    suggestions: list[Suggestion] = []


class Summary(BaseModel):
    result: str
    count: int
    tax: Decimal


class Comparison(BaseModel):
    period: str
    uploaded: bool
    rows: list[CompareRow]
    summary: list[Summary]


_ACTION = {"exact": "Accept", LATER: "Accept", AMENDMENT: "Check, then accept", DIFFERENCE: "Keep pending until it is settled",
           PROBABLE: "Keep pending until it is settled", ONLY_2B: "Keep pending until it is entered", NOT_OURS: "Reject",
           HOLD: "Keep pending", DUPLICATE: "Keep pending until it is decided"}


def _why(ln, d: ItcDocument) -> str:
    out = []
    if ln.supplier_gstin != d.supplier_gstin:
        out.append("another GSTIN of the same PAN")
    if ln.doc_key != d.doc_key:
        out.append("another invoice number")
    if ln.doc_date != d.doc_date:
        out.append("another date")
    if not matching.close(ln, d, _ZERO):
        out.append("other amounts")
    return ", ".join(out) or "the same invoice twice"


async def compare(session: AsyncSession, period: str) -> Comparison:
    pairs = await matching.current_lines(session, matching.Gstr2bImport.period == period)
    lines = [ln for ln, _ in pairs]
    decided: dict[int, list[ItcMatch]] = {}
    for m in await matching.active_matches(session, matching.M.gstr2b_document_id.in_([ln.id for ln in lines])) if lines else []:
        decided.setdefault(m.gstr2b_document_id, []).append(m)
    ours = list((await session.execute(select(ItcDocument).where(
        ItcDocument.status == ACTIVE, ItcDocument.entry_date <= last_day(period)))).scalars())
    linked = {m.itc_document_id: m for m in await matching.active_matches(session, matching.M.itc_document_id.is_not(None))}
    by_id = {d.id: d for d in ours}
    late = {i for i in linked if i not in by_id}
    if late:
        by_id.update({d.id: d for d in (await session.execute(select(ItcDocument).where(ItcDocument.id.in_(late)))).scalars()})
    free = [d for d in ours if d.id not in linked and d.supplier_gstin and d.route != REVERSE]
    balances = {i: engine.balance(e) for i, e in (await engine.entries_of(session, [d.id for d in free])).items()}
    free = [d for d in free if d.doc_type == CN or balances[d.id].in_play.total]
    lowered = await _lowered(session, [i for i in linked if i in by_id and by_id[i].doc_type == CN], by_id, period)
    within = await matching.tolerance(session)
    open_lines = [ln for ln in lines if ln.id not in decided and ln.list in matching.CREDIT_LISTS]
    same = {}
    for ln in lines:
        if ln.list in matching.CREDIT_LISTS and not ln.original_no:
            same[matching.line_identity(ln)] = same.get(matching.line_identity(ln), 0) + 1
    replaced = await matching.amended(session, {ln.supplier_gstin for ln in lines})
    rows = []
    for ln in lines:
        gone = not ln.original_no and matching.line_identity(ln) in replaced
        row = _compare_line(ln, period, decided.get(ln.id, []), by_id, free if ln in open_lines and not gone else [], within,
                            same.get(matching.line_identity(ln), 0) > 1 and not ln.original_no)
        if gone and row.match_id is None and ln.list in matching.CREDIT_LISTS:
            row.result, row.portal_action = REPLACED, ""
        if row.document_id in lowered:
            row.already_reversed = lowered[row.document_id]
            row.portal_action = (f"Accept, and declare that ₹{row.already_reversed:,.2f} of its GST is already reversed" if row.already_reversed
                                 else row.portal_action)
        rows.append(row)
    asked = {s.document_id for r in rows for s in r.suggestions}
    for d in free:
        if d.id in asked:
            continue
        rows.append(CompareRow(key=f"d{d.id}", result=ONLY_ERP, line=None, document_id=d.id, documents=1, ref=d.source_ref,
                               supplier_name=d.supplier_name, supplier_gstin=d.supplier_gstin, doc_no=d.doc_no, doc_date=d.doc_date,
                               our_taxable=d.taxable, our_tax=Tax.of(d).total))
    summary: dict[str, Summary] = {}
    for r in rows:
        s = summary.setdefault(r.result, Summary(result=r.result, count=0, tax=_ZERO))
        s.count += 1
        kind = r.line.doc_type if r.line else by_id[r.document_id].doc_type
        s.tax += (r.line.tax if r.line else r.our_tax or _ZERO) * (-1 if kind == CN else 1)
    return Comparison(period=period, uploaded=bool(pairs) or await _uploaded(session, period), rows=rows, summary=list(summary.values()))


async def _lowered(session: AsyncSession, ids: list[int], by_id: dict[int, ItcDocument], period: str) -> dict[int, Decimal]:
    """{credit note: the GST given back for it in a month before this GSTR-2B}. The portal must not take it off again."""
    notes = {by_id[i].credit_note_id: i for i in ids}
    out = dict.fromkeys(ids, _ZERO)
    if notes:
        for e in (await session.execute(select(ItcEntry).where(
                ItcEntry.credit_note_id.in_(notes), ItcEntry.to_state == REDUCED, ItcEntry.from_state.in_((CLAIMED, TEMPORARY)),
                ItcEntry.status != WITHDRAWN, ItcEntry.period < period))).scalars():
            out[notes[e.credit_note_id]] += Tax.of(e).total
    return out


async def _uploaded(session: AsyncSession, period: str) -> bool:
    G = matching.Gstr2bImport
    return (await session.execute(select(G.id).where(G.period == period, G.status == CURRENT))).scalar_one_or_none() is not None


def _compare_line(ln, period: str, found: list[ItcMatch], by_id: dict[int, ItcDocument], free: list[ItcDocument], within: Decimal,
                  twice: bool) -> CompareRow:
    docs = [by_id[m.itc_document_id] for m in found if m.itc_document_id in by_id]
    row = CompareRow(key=f"l{ln.id}", result=ONLY_2B, line=_line_out(ln, period), document_id=docs[0].id if docs else None,
                     documents=len(docs), ref=", ".join(d.source_ref for d in docs), supplier_name=ln.supplier_name,
                     supplier_gstin=ln.supplier_gstin, doc_no=ln.doc_no, doc_date=ln.doc_date)
    if ln.list in (REJECTED, REVERSED):
        row.result = ln.list
        return row
    if found:
        m = found[0]
        row.match_id, row.decision, row.reason, row.automatic = m.id, m.decision, m.reason, m.automatic
        row.result = m.result if docs else m.decision
        if docs:
            row.our_taxable = sum((d.taxable for d in docs), _ZERO)
            row.our_tax = sum((Tax.of(d).total for d in docs), _ZERO)
            row.difference = matching.line_tax(ln).total - row.our_tax
    elif twice:
        row.result = DUPLICATE
    if not found:
        near = [d for d in free if matching.result_of(ln, d, period, within)]
        row.suggestions = [Suggestion(document_id=d.id, ref=d.source_ref, supplier_name=d.supplier_name, supplier_gstin=d.supplier_gstin,
                                      doc_no=d.doc_no, doc_date=d.doc_date, tax=Tax.of(d).total, why=_why(ln, d)) for d in near[:10]]
        if near and not twice:
            row.result = DUPLICATE if len([d for d in near if matching.document_identity(d) == matching.line_identity(ln)]) > 1 else PROBABLE
    row.portal_action = "" if ln.list == UNAVAILABLE and row.result == "exact" else _ACTION.get(row.result, "")
    return row


# ------------------------------------------------------------------ what a month's return will carry
class MonthCredit(BaseModel):
    period: str
    planned: bool                              # the GSTR-3B is not recorded yet
    claimed: TaxOut
    reversed: TaxOut
    reclaimed: TaxOut
    lost: TaxOut


async def month_credit(session: AsyncSession, period: str) -> MonthCredit:
    out = dict.fromkeys(("claimed", "reversed", "reclaimed", "lost"), NONE)
    waiting = False
    for e in (await session.execute(select(ItcEntry).where(ItcEntry.period == period, ItcEntry.kind == MOVE,
                                                           ItcEntry.status != WITHDRAWN))).scalars():
        key = {(ELIGIBLE, CLAIMED): "claimed", (CLAIMED, TEMPORARY): "reversed", (TEMPORARY, CLAIMED): "reclaimed",
               (CLAIMED, PERMANENT): "lost"}.get((e.from_state, e.to_state))
        if key:
            out[key] = out[key].plus(Tax.of(e))
            waiting |= e.status == PLANNED
    return MonthCredit(period=period, planned=waiting, **{k: v.out() for k, v in out.items()})

