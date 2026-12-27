"""GST months: review, the filings recorded by the Admin, corrections of a wrongly filed document, and notes on open points
(GST Phase 1B, sections 3.15, 3.16 and 3.19).

A month ends by its date. Every step here locks the month's row first, as every save that issues a document does, so a
month cannot be closed while a document is being saved in it. The accountant files on the portal; the ERP only records
what was filed, with the figures and the exact list of documents of that moment. A recorded filing never changes.
"""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.gstin import normalise
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import corrections, options, periods, reconcile, registers, returns
from app.modules.gst.dealer_models import RECEIVED
from app.modules.gst.document_models import (
    GSTR1_FILED,
    GSTR3B_FILED,
    ISSUED,
    OPEN,
    REVIEWED,
    SI,
    GstDocument,
    GstPeriod,
)
from app.modules.gst.return_models import (
    C_OPEN,
    C_REPORTED,
    C_WITHDRAWN,
    EXPLAINED,
    FILED_WRONG,
    GSTR1,
    GSTR1A,
    GSTR3B,
    MISSED_SALE,
    OUTWARD,
    POSITION,
    R_GSTR1A,
    R_LATER,
    SUMMARY,
    GstCorrection,
    GstExceptionNote,
    GstFilingDocument,
    GstPeriodFiling,
)
from app.modules.gst.returns import FIGURES, Figures, Month
from app.modules.gst.statutory import ENTITY as POINT
from app.modules.gst.statutory import POINTS
from app.modules.itc import engine as itc
from app.modules.itc import filing as credit_filing
from app.modules.itc.models import ELIGIBLE, PLANNED, ItcDocument, ItcEntry
from app.modules.schemes.models import GIFT_ISSUED, SchemeGiftIssue

ENTITY = "gst_period"
FORM_NAMES = {GSTR1: "GSTR-1", GSTR1A: "GSTR-1A", GSTR3B: "GSTR-3B"}
NO_EFFECT = "Issued too late to lower the GST (after 30 November of the next year)"
NOT_IN_GSTR1 = "Left out of GSTR-1"
_ZERO = Decimal("0")


# ------------------------------------------------------------------ reading
class FilingOut(BaseModel):
    form: str
    arn: str
    filed_on: dt.date
    figures: Figures
    portal: Figures
    difference: Figures
    open_exceptions: int
    reason: str
    created_at: dt.datetime
    created_by_name: str


class MonthRow(BaseModel):
    period: str
    status: str                                # open | ended | reviewed | gstr1_filed | gstr3b_filed
    version: int
    documents: int
    total: Figures                             # sales GST of the month's documents
    gstr1_due: dt.date
    gstr3b_due: dt.date
    late: str = ""                             # the return that is past its usual date
    filings: list[FilingOut] = []
    reviewed_at: dt.datetime | None = None
    reviewed_by_name: str = ""
    note: str = ""


class MonthDetail(MonthRow):
    checks: list[reconcile.Check]
    exceptions: list[reconcile.ExceptionRow]
    # What may be done now, and why not: the screen only shows what the server says.
    may_review: bool
    review_blockers: list[str]


def status_of(row: GstPeriod | None, period: str, today: dt.date) -> str:
    if row is not None and row.status != OPEN:
        return row.status
    return "ended" if periods.ended(period, today) else OPEN


def _due(period: str, day: int) -> dt.date:
    return returns.first_day(returns.next_month(period)).replace(day=day)


def _late(status: str, period: str, today: dt.date) -> str:
    if status in (OPEN, GSTR3B_FILED):
        return ""
    if status != GSTR1_FILED and today > _due(period, 11):
        return "GSTR-1"
    return "GSTR-3B" if today > _due(period, 20) else ""


async def register_months(session: AsyncSession, today: dt.date | None = None) -> list[str]:
    """Every month from the register's start to today, oldest first; none before the start."""
    today = today or business_today()
    start = await options.register_start(session)
    out = []
    if start is not None:
        p = periods.month_of(start)
        while p <= periods.month_of(today):
            out.append(p)
            p = returns.next_month(p)
    return out


async def check_month(session: AsyncSession, period: str) -> None:
    if period not in await register_months(session):
        raise NotFoundError("This month is not in the GST register.")


async def rows(session: AsyncSession, wanted: list[str]) -> list[MonthRow]:
    from app.modules.sales.service import user_names
    today = business_today()
    have = {p.period: p for p in (await session.execute(select(GstPeriod).where(GstPeriod.period.in_(wanted))
                                                        .execution_options(populate_existing=True))).scalars()}
    filings: dict[int, list[GstPeriodFiling]] = {}
    for f in (await session.execute(select(GstPeriodFiling).where(GstPeriodFiling.period_id.in_([p.id for p in have.values()]))
                                    .order_by(GstPeriodFiling.id))).scalars():
        filings.setdefault(f.period_id, []).append(f)
    names = await user_names(session, {p.reviewed_by for p in have.values()} | {f.created_by for v in filings.values() for f in v})
    D = GstDocument
    counts: dict[str, tuple[int, Figures]] = {}
    for d in (await session.execute(select(D).where(D.reporting_period.in_(wanted), D.statutory.is_(True), D.status == ISSUED,
                                                    D.gst_effective.is_(True)))).scalars():
        n, x = counts.get(d.reporting_period, (0, Figures()))
        counts[d.reporting_period] = (n + 1, x if d.doc_type == SI else x.plus(d, returns.sign(d)))
    out = []
    for p in wanted:
        row = have.get(p)
        status = status_of(row, p, today)
        n, x = counts.get(p, (0, Figures()))
        out.append(MonthRow(
            period=p, status=status, version=row.version if row is not None else 0, documents=n, total=x,
            gstr1_due=_due(p, 11), gstr3b_due=_due(p, 20), late=_late(status, p, today),
            filings=[_filing_out(f, names) for f in filings.get(row.id, [])] if row is not None else [],
            reviewed_at=row.reviewed_at if row is not None else None,
            reviewed_by_name=names.get(row.reviewed_by, "") if row is not None else "", note=row.note if row is not None else ""))
    return out


def _filing_out(f: GstPeriodFiling, names: dict[int, str]) -> FilingOut:
    ours, portal = Figures.of(f.figures["total"]), Figures.of(f.portal_totals)
    return FilingOut(form=f.form, arn=f.arn, filed_on=f.filed_on, figures=ours, portal=portal, difference=portal.plus(ours, -1),
                     open_exceptions=len(f.open_exceptions), reason=f.reason, created_at=f.created_at,
                     created_by_name=names.get(f.created_by, ""))


async def detail(session: AsyncSession, period: str) -> MonthDetail:
    await check_month(session, period)
    m = await returns.month(session, period)
    row = (await rows(session, [period]))[0]
    checks = await reconcile.checks(session, m)
    found = await reconcile.exceptions(session, m, checks)
    blockers = review_blockers(row.status, checks, found)
    return MonthDetail(**row.model_dump(), checks=checks, exceptions=found,
                       may_review=row.status == "ended" and not blockers, review_blockers=blockers)


def review_blockers(status: str, checks: list[reconcile.Check], found: list[reconcile.ExceptionRow]) -> list[str]:
    if status == OPEN:
        return ["The month is still running."]
    out = [f"Check {c.no} does not agree: {c.title}." for c in checks if c.state == reconcile.DIFFERS]
    for kind, what in ((reconcile.BLOCKING, "blocking point(s) must be put right"),
                       (reconcile.STATUTORY, "point(s) wait for the accountant's written position")):
        if n := sum(e.stops_review and e.type == kind and e.code != "check_failed" for e in found):
            out.append(f"{n} {what}.")
    return out


async def paper_3b(session: AsyncSession, m: Month) -> returns.Gstr3b:
    """The provisional GSTR-3B with everything it does not settle (section 3.18)."""
    out = returns.gstr3b(m, await returns.gstr1(session, m))
    bought = await registers.purchases(session, m.period)
    end = returns.last_day(m.period)
    advances = await reconcile.repair_advances(session, m.period)
    waiting = await registers.waiting_returns(session, min(end, business_today()))
    silver = await reconcile.silver_without_invoice(session, m.period)
    received = [r for r in bought if r.kind == "silver"]
    goods = [r for r in bought if r.kind == "purchase"]
    gifts = (await session.execute(select(func.count()).select_from(SchemeGiftIssue).where(
        SchemeGiftIssue.status == GIFT_ISSUED, SchemeGiftIssue.product_id.is_not(None),
        SchemeGiftIssue.issue_date.between(returns.first_day(m.period), end)))).scalar_one()

    def total(items) -> Decimal | None:
        items = [i for i in items if i is not None]
        return sum(items, _ZERO) if items else None
    M = returns.Missing
    out.missing = [
        M(code="purchases", text="GST on purchases, recorded but not confirmed as credit", count=len(goods),
          value=total(r.taxable for r in goods), tax=total(r.tax for r in goods)),
        M(code=RECEIVED, text="GST on silver received from dealers, recorded but not confirmed as credit", count=len(received),
          value=total(r.taxable for r in received), tax=total(r.tax for r in received)),
        M(code="dealer_notes", text="Purchase returns waiting for the dealer's credit note", count=len(waiting),
          value=total(v for _, v, _ in waiting), tax=total(t for *_, t in waiting)),
        M(code="gifts", text="Credit to reverse on pieces given as gifts (see the Gift Register)", count=gifts),
        M(code="expenses", text="GST on expenses: the ERP does not record it yet"),
        M(code="repair_advances", text="Repair advances held over the month end, with the GST inside", count=len(advances),
          value=total(a.amount for a in advances), tax=total(a.tax for a in advances)),
        M(code="silver_without_invoice", text="Silver given to dealers without a Metal Invoice", count=len(silver)),
    ]
    return out


# ------------------------------------------------------------------ steps
def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


async def _locked(session: AsyncSession, period: str, version: int) -> GstPeriod:
    """The month's row, locked. ``version``: what the screen showed (0 = no row yet)."""
    await check_month(session, period)
    row = await periods.lock(session, period)
    if version and row.version != version:
        raise ConflictError("This month was changed meanwhile by someone else. Load it again. Nothing was saved.")
    return row


async def review(session: AsyncSession, period: str, version: int, note: str, actor: int) -> None:
    row = await _locked(session, period, version)
    if row.status != OPEN:
        raise ConflictError(f"{period} is already {'reviewed' if row.status == REVIEWED else 'filed'}.")
    m = await returns.month(session, period)
    checks = await reconcile.checks(session, m)
    blockers = review_blockers(status_of(row, period, business_today()), checks, await reconcile.exceptions(session, m, checks))
    if blockers:
        raise ConflictError("This month cannot be marked as reviewed. " + " ".join(blockers))
    row.status, row.version, row.note, row.updated_by = REVIEWED, row.version + 1, note.strip(), actor
    row.reviewed_at, row.reviewed_by = dt.datetime.now(dt.timezone.utc), actor
    await _audit(session, row, "review", OPEN, note, actor)
    await session.commit()


async def reopen(session: AsyncSession, period: str, version: int, reason: str, actor: int) -> None:
    row = await _locked(session, period, version)
    if row.status != REVIEWED:
        raise ConflictError("Only a reviewed month can go back; a filed month never does.")
    row.status, row.version, row.note, row.updated_by = OPEN, row.version + 1, reason, actor
    row.reviewed_at = row.reviewed_by = None
    await _audit(session, row, "reopen", REVIEWED, reason, actor)
    await session.commit()


async def _audit(session: AsyncSession, row: GstPeriod, action: str, before: str, reason: str, actor: int, **more) -> None:
    await session.flush()
    await record_audit(session, actor_user_id=actor, action=action, entity_type=ENTITY, entity_id=row.id, before={"status": before},
                       after={"period": row.period, "status": row.status, "reason": reason, **more})


async def _filings(session: AsyncSession, period: str) -> dict[str, GstPeriodFiling]:
    return {f.form: f for f in (await session.execute(select(GstPeriodFiling).join(GstPeriod, GstPeriod.id == GstPeriodFiling.period_id)
                                                      .where(GstPeriod.period == period))).scalars()}


async def record_filing(session: AsyncSession, period: str, *, form: str, arn: str, filed_on: dt.date, portal: Figures,
                        left_out: dict[int, str], reason: str, version: int, actor: int) -> None:
    """What the accountant filed on the portal. The figures and the document list of this moment are kept for good."""
    name = FORM_NAMES[form]
    row = await _locked(session, period, version)
    done = await _filings(session, period)
    today = business_today()
    if form in done:
        raise ConflictError(f"{name} of {period} is already recorded.")
    if not periods.ended(period, today):
        raise ConflictError(f"{period} has not ended yet.")
    if form != GSTR1 and GSTR1 not in done:
        raise ConflictError(f"Record GSTR-1 of {period} first.")
    if form == GSTR1A and row.status == GSTR3B_FILED:
        raise ConflictError("GSTR-1A is possible only before GSTR-3B.")
    if not returns.last_day(period) < filed_on <= today:
        _refuse("filed_on", "Enter the day it was filed: after the month ended, and not in the future.")
    if form != GSTR1A:
        before = [p for p in await register_months(session, today) if p < period]
        if before and form not in await _filings(session, before[-1]):
            raise ConflictError(f"Record {name} of {before[-1]} first.")
    m = await returns.month(session, period)
    if form == GSTR1:
        figures, listed, corrected = await _gstr1(session, m, left_out)
    elif form == GSTR1A:
        figures, listed, corrected = await _gstr1a(session, m, done[GSTR1])
    else:
        await _claims_in_time(session, period, filed_on)
        reversals = await credit_filing.before_filing(session, period, filed_on)
        figures, listed, corrected = await _gstr3b(session, m, done)
        figures["credit_reversals"] = reversals
    open_points = [e for e in await reconcile.exceptions(session, m) if e.stops_review and not e.carried] if form == GSTR1 else []
    if form == GSTR1 and (row.status != REVIEWED or open_points) and len(reason.strip()) < 5:
        _refuse("reason", f"{period} is not reviewed, or has open points. If it was filed all the same, enter the reason (at least "
                          "5 characters).")
    f = GstPeriodFiling(period_id=row.id, form=form, arn=arn, filed_on=filed_on, figures=figures,
                        portal_totals=portal.model_dump(mode="json"), open_exceptions=[e.model_dump(mode="json") for e in open_points],
                        reason=reason.strip(), created_by=actor)
    session.add(f)
    await session.flush()
    family = SUMMARY if form == GSTR3B else OUTWARD
    session.add_all([GstFilingDocument(filing_id=f.id, document_id=i, family=family, included=not why, return_table=table,
                                       left_out_reason=why) for i, table, why in listed])
    await session.flush()
    if form == GSTR3B:
        await itc.post_month(session, period, f.id)
    for c, status in corrected:
        before_c = corrections.values(c)
        c.status, c.updated_by = status, actor
        c.filing_id = f.id if status == C_REPORTED else None
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="reported" if status == C_REPORTED else "withdraw",
                           entity_type=corrections.ENTITY, entity_id=c.id, before=before_c, after=corrections.values(c))
    was = row.status
    row.status = {GSTR1: GSTR1_FILED, GSTR1A: row.status, GSTR3B: GSTR3B_FILED}[form]
    row.version, row.updated_by = row.version + 1, actor
    await _audit(session, row, "record_filing", was, reason.strip(), actor, form=form, arn=arn, filed_on=str(filed_on),
                 portal=portal.model_dump(mode="json"), documents=len(listed), open_exceptions=len(open_points))
    await session.commit()


async def _claims_in_time(session: AsyncSession, period: str, filed_on: dt.date) -> None:
    """Credit confirmed for this return whose time limit ended before the return was filed cannot be part of it."""
    late = (await session.execute(select(ItcDocument.source_ref).join(ItcEntry, ItcEntry.document_id == ItcDocument.id).where(
        ItcEntry.period == period, ItcEntry.status == PLANNED, ItcEntry.from_state == ELIGIBLE, ItcDocument.claim_limit < filed_on)
        .distinct().order_by(ItcDocument.source_ref))).scalars().all()
    if late:
        raise ConflictError(f"The time limit for input credit of {', '.join(late[:5])}{' and others' if len(late) > 5 else ''} ended "
                            f"before {filed_on:%d-%m-%Y}. Take back the confirmation first. Nothing was saved.")


async def _gstr1(session: AsyncSession, m: Month, left_out: dict[int, str]):
    paper = await returns.gstr1(session, m)
    known = {d.id for d in m.counted}
    if unknown := set(left_out) - known:
        _refuse("left_out", f"Document {min(unknown)} is not one this month reports.")
    if any(len(v.strip()) < 5 for v in left_out.values()):
        _refuse("left_out", "Give a reason (at least 5 characters) for every document left out.")
    listed = [(d.id, m.tables[d.id], left_out.get(d.id, "").strip()) for d in m.counted]
    listed += [(d.id, m.tables[d.id], NO_EFFECT) for d in m.no_effect]
    corrected = []
    for c in (await session.execute(select(GstCorrection).where(
            GstCorrection.target_period == m.period, GstCorrection.status == C_OPEN, GstCorrection.route != R_GSTR1A)
            .order_by(GstCorrection.id).execution_options(populate_existing=True))).scalars():
        gone = c.kind == MISSED_SALE and not any(d.sale_id == c.sale_id and d.status == ISSUED for d in m.documents)
        corrected.append((c, C_WITHDRAWN if gone else C_REPORTED))         # a missed sale cancelled again in the same month
    return paper.model_dump(mode="json"), listed, corrected


async def _gstr1a(session: AsyncSession, m: Month, first: GstPeriodFiling):
    pairs = await returns.corrections(session, GstCorrection.period == m.period, GstCorrection.route == R_GSTR1A,
                                      GstCorrection.status == C_OPEN)
    if not pairs:
        raise ConflictError("Enter the corrections it contained first: GSTR-1A only corrects this month.")
    total = Figures()
    for c, d in pairs:
        total = total.plus(returns.change(c, d))
    out = set((await session.execute(select(GstFilingDocument.document_id).where(
        GstFilingDocument.filing_id == first.id, GstFilingDocument.included.is_(False)))).scalars())
    figures = {"period": m.period, "total": total.model_dump(mode="json"),
               "corrections": [{"id": c.id, "doc_no": d.doc_no, "filed": c.filed_figures, "correct": c.correct_figures,
                                "reason": c.reason} for c, d in pairs]}
    return figures, [(d.id, m.tables[d.id], "") for _, d in pairs if d.id in out], [(c, C_REPORTED) for c, _ in pairs]


async def _gstr3b(session: AsyncSession, m: Month, done: dict[str, GstPeriodFiling]):
    waiting = await returns.corrections(session, GstCorrection.period == m.period, GstCorrection.route == R_GSTR1A,
                                        GstCorrection.status == C_OPEN)
    if waiting:
        raise ConflictError(f"A GSTR-1A correction of {m.period} is still open ({waiting[0][1].doc_no}). Record GSTR-1A first, or "
                            "withdraw the correction.")
    inside = set((await session.execute(select(GstFilingDocument.document_id).where(
        GstFilingDocument.filing_id.in_([f.id for f in done.values()]), GstFilingDocument.included.is_(True)))).scalars())
    paper = (await paper_3b(session, m)).model_dump(mode="json")
    listed = [(d.id, "3.1d" if d.doc_type == SI else "3.1a", "" if d.id in inside else NOT_IN_GSTR1) for d in m.counted]
    listed += [(d.id, "3.1a", NO_EFFECT) for d in m.no_effect]
    return {**paper, "total": paper["outward"]}, listed, []


# ------------------------------------------------------------------ corrections
class CorrectionOut(BaseModel):
    id: int
    kind: str
    period: str
    doc_no: str
    document_id: int | None
    sale_id: int | None
    party_name: str
    filed: Figures
    filed_gstin: str
    correct: Figures
    change: Figures
    route: str
    target_period: str
    status: str
    reason: str
    accountant_reference: str
    created_at: dt.datetime
    created_by_name: str


async def list_corrections(session: AsyncSession, period: str | None = None) -> list[CorrectionOut]:
    from app.modules.sales.service import user_names
    C = GstCorrection
    stmt = select(C, GstDocument).join(GstDocument, GstDocument.id == C.document_id).order_by(C.id.desc())
    if period:
        stmt = stmt.where((C.period == period) | (C.target_period == period))
    pairs = (await session.execute(stmt.execution_options(populate_existing=True))).all()
    names = await user_names(session, {c.created_by for c, _ in pairs})
    return [CorrectionOut(id=c.id, kind=c.kind, period=c.period, doc_no=d.doc_no, document_id=c.document_id,
                          sale_id=c.sale_id or d.sale_id, party_name=d.party_name, filed=Figures.of(c.filed_figures),
                          filed_gstin=c.filed_figures.get("party_gstin", ""), correct=Figures.of(c.correct_figures),
                          change=returns.change(c, d) if c.kind == FILED_WRONG else Figures(), route=c.route,
                          target_period=c.target_period, status=c.status, reason=c.reason, accountant_reference=c.accountant_reference,
                          created_at=c.created_at, created_by_name=names.get(c.created_by, "")) for c, d in pairs]


async def correct_filing(session: AsyncSession, *, document_id: int, filed: Figures, filed_gstin: str | None, target: str | None,
                         reason: str, accountant_reference: str, actor: int) -> int:
    """The document is right, the return was not. The route follows from what is filed already (section 3.16)."""
    d = await session.get(GstDocument, document_id)
    if d is None or not d.statutory:
        raise NotFoundError("Document not found")
    if d.status != ISSUED or d.doc_type == SI or not d.gst_effective:
        raise ConflictError("Only an issued invoice or note that a return reports can be corrected here.")
    period = d.reporting_period
    today = business_today()
    if target is not None and (target <= period or target not in await register_months(session, today)):
        _refuse("target_period", "Choose a later month, up to the running one.")
    # Months are locked oldest first, here and in every other step.
    row = await _locked(session, period, 0)
    if target is not None:
        await periods.lock(session, target)
    if row.status not in (GSTR1_FILED, GSTR3B_FILED):
        raise ConflictError(f"GSTR-1 of {period} is not filed yet: correct the draft on the portal instead.")
    done = await _filings(session, period)
    gstin = d.party_gstin if filed_gstin is None else normalise(filed_gstin)
    if Figures().plus(d).agrees(filed) and gstin == d.party_gstin:
        _refuse("filed", "What was filed is the same as the document. There is nothing to correct.")
    if any(getattr(filed, k) < 0 for k in FIGURES):
        _refuse("filed", "Enter the amounts as they are on the portal, without a minus.")
    if row.status == GSTR1_FILED and GSTR1A not in done and gstin == d.party_gstin:
        route, where = R_GSTR1A, period        # a buyer's GSTIN cannot be changed in GSTR-1A
    else:
        route, where = R_LATER, target or await _next_open(session, period, today)
        if target is None:
            await periods.lock(session, where)
        if GSTR1 in await _filings(session, where):
            _refuse("target_period", f"GSTR-1 of {where} is already filed. Choose a later month.")
    open_one = (await session.execute(select(GstCorrection.id).where(
        GstCorrection.document_id == d.id, GstCorrection.status == C_OPEN, GstCorrection.kind == FILED_WRONG))).scalar_one_or_none()
    if open_one is not None:
        raise ConflictError(f"{d.doc_no} already has an open correction. Withdraw it first.")
    c = await corrections.add(session, GstCorrection(
        kind=FILED_WRONG, period=period, document_id=d.id, sale_id=d.sale_id,
        filed_figures={**filed.model_dump(mode="json"), "party_gstin": gstin},
        correct_figures={**corrections.figures(d), "party_gstin": d.party_gstin}, route=route, target_period=where, reason=reason,
        accountant_reference=accountant_reference.strip(), created_by=actor, updated_by=actor))
    await session.commit()
    return c.id


async def _next_open(session: AsyncSession, period: str, today: dt.date) -> str:
    for p in await register_months(session, today):
        if p > period and GSTR1 not in await _filings(session, p):
            return p
    raise ConflictError("There is no later month to report the correction in yet.")


async def withdraw(session: AsyncSession, correction_id: int, reason: str, actor: int) -> None:
    c = await session.get(GstCorrection, correction_id)
    if c is None:
        raise NotFoundError("Correction not found")
    for p in sorted({c.period, c.target_period}):
        await periods.lock(session, p)
    c = (await session.execute(select(GstCorrection).where(GstCorrection.id == correction_id)
                               .execution_options(populate_existing=True))).scalar_one()
    if c.kind != FILED_WRONG or c.status != C_OPEN:
        raise ConflictError("Only an open correction that you entered can be withdrawn.")
    before = corrections.values(c)
    c.status, c.updated_by = C_WITHDRAWN, actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="withdraw", entity_type=corrections.ENTITY, entity_id=c.id, before=before,
                       after={**corrections.values(c), "withdraw_reason": reason})
    await session.commit()


# ------------------------------------------------------------------ notes on open points
async def add_notes(session: AsyncSession, period: str, keys: list[str], *, state: str, note: str, given_by: str,
                    given_on: dt.date | None, reference: str, actor: int) -> None:
    """An explanation, or the accountant's written position, on one or more points shown for the month."""
    await check_month(session, period)
    if state == POSITION:
        if not given_by.strip():
            _refuse("given_by", "Enter who gave the position.")
        if given_on is None or given_on > business_today():
            _refuse("given_on", "Enter the day it was given.")
        if not reference.strip():
            _refuse("reference", "Enter where it is written (letter, e-mail or file).")
    found = {e.key: e for e in await reconcile.exceptions(session, await returns.month(session, period))}
    for key in dict.fromkeys(keys):
        e = found.get(key)
        if e is None:
            raise ConflictError("One of these points is not open any more. Load the page again. Nothing was saved.")
        if e.type == reconcile.BLOCKING and state == POSITION:
            raise ConflictError(f"“{e.title}” must be put right; a position does not settle it.")
        await _note(session, GstExceptionNote(
            period=e.period, code=e.code, entity_type=e.entity_type, entity_id=e.entity_id, amount=e.amount, state=state, note=note,
            created_by=actor, **_position(state, given_by, given_on, reference)))
    await session.commit()


def _position(state: str, given_by: str, given_on: dt.date | None, reference: str) -> dict:
    if state == EXPLAINED:
        return {}
    return {"given_by": given_by.strip(), "given_on": given_on, "reference": reference.strip()}


async def _note(session: AsyncSession, n: GstExceptionNote) -> None:
    session.add(n)
    await session.flush()
    await record_audit(session, actor_user_id=n.created_by, action="note", entity_type="gst_exception", entity_id=n.id,
                       after={k: getattr(n, k) if not isinstance(getattr(n, k), (dt.date, Decimal)) else str(getattr(n, k))
                              for k in ("period", "code", "entity_type", "entity_id", "amount", "state", "note", "given_by",
                                        "given_on", "reference")})


class PointOut(BaseModel):
    no: int
    title: str
    question: str
    done: str
    needed_for: str
    answered: bool
    note: str = ""
    given_by: str = ""
    given_on: dt.date | None = None
    reference: str = ""


async def points(session: AsyncSession) -> list[PointOut]:
    N = GstExceptionNote
    last = {n.entity_id: n for n in (await session.execute(select(N).where(N.entity_type == POINT).order_by(N.id))).scalars()}
    out = []
    for p in POINTS:
        n = last.get(p.no)
        out.append(PointOut(no=p.no, title=p.title, question=p.question, done=p.done, needed_for=p.needed_for,
                            answered=n is not None and n.state == POSITION, note=n.note if n else "", given_by=n.given_by if n else "",
                            given_on=n.given_on if n else None, reference=n.reference if n else ""))
    return out


async def answer_point(session: AsyncSession, no: int, *, note: str, given_by: str, given_on: dt.date, reference: str, actor: int
                       ) -> None:
    """The accountant's written answer to one point of the list, typed in by the Admin. It settles no month by itself: each
    case is still confirmed in its own month."""
    today = business_today()
    if no not in {p.no for p in POINTS}:
        raise NotFoundError("This point is not on the list.")
    if given_on > today:
        _refuse("given_on", "The day cannot be in the future.")
    await _note(session, GstExceptionNote(period=periods.month_of(today), code="statutory_point", entity_type=POINT, entity_id=no,
                                          state=POSITION, note=note, given_by=given_by.strip(), given_on=given_on,
                                          reference=reference.strip(), created_by=actor))
    await session.commit()
