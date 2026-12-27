"""What must be settled about credit before a month's GSTR-3B is recorded (GST Phase 2, owner safeguard 3). Nobody can pass
over these points, the Admin included: a reversal that is due and undecided, interest whose method nobody confirmed or
whose amount nobody reviewed, and a credit note reversed by hand while its table in the return is not confirmed.

Only the return waits. Sales, purchases and payments are never stopped by this.
"""
import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import options
from app.modules.gst.document_models import NOTE_TABLE
from app.modules.itc import engine, interest, matching, unpaid
from app.modules.itc.amounts import Tax
from app.modules.itc.models import CLAIMED, MOVE, NOTE, PLANNED, REDUCED, Gstr2bImport, ItcDocument, ItcEntry

IN_2B = "4A5"                                  # the portal has already taken it off the credit it shows
REVIEW, ADJUST = "review_interest", "adjust_interest"      # the actions in the audit history
TABLES = {"4a5": "4A5", "4b1": "4B1", "4b2": "4B2"}


class Problem(BaseModel):
    code: str
    text: str
    document_id: int | None = None
    entry_id: int | None = None
    ref: str = ""


class Adjustment(BaseModel):
    """The interest of a 180-day reversal that an authorised person changed: the ERP's own figure stays beside it."""
    calculated: Decimal
    adjusted: Decimal
    difference: Decimal                        # adjusted less calculated
    reason: str
    filed_on: dt.date
    actor_user_id: int | None
    at: dt.datetime


@dataclass
class Adjusted:
    """Every adjustment of one reversal, oldest first, and the one in force: None when the ERP's figure was confirmed after it."""
    every: list[Adjustment] = field(default_factory=list)
    now: Adjustment | None = None


async def adjustments(session: AsyncSession, entries: dict[int, int]) -> dict[int, Adjusted]:
    """Read from the audit history. ``entries``: {entry id: document id}."""
    out = {i: Adjusted() for i in entries}
    if entries:
        for log in (await session.execute(select(AuditLog).where(
                AuditLog.entity_type == "itc_document", AuditLog.entity_id.in_(set(entries.values())),
                AuditLog.action.in_((REVIEW, ADJUST))).order_by(AuditLog.id))).scalars():
            a = log.after
            if (mine := out.get(a["entry_id"])) is None:
                continue
            mine.now = None if log.action == REVIEW else Adjustment(
                calculated=a["calculated"], adjusted=a["interest"], difference=a["difference"], reason=a["reason"],
                filed_on=a["filed_on"], actor_user_id=log.actor_user_id, at=log.created_at)
            if mine.now is not None:
                mine.every.append(mine.now)
    return out


async def _plans(session: AsyncSession, period: str) -> list[tuple[ItcEntry, ItcDocument]]:
    return [tuple(r) for r in (await session.execute(
        select(ItcEntry, ItcDocument).join(ItcDocument, ItcDocument.id == ItcEntry.document_id)
        .where(ItcEntry.period == period, ItcEntry.status == PLANNED, ItcEntry.kind == MOVE, ItcEntry.from_state == CLAIMED)
        .order_by(ItcEntry.id).execution_options(populate_existing=True))).all()]


async def _notes_in_2b(session: AsyncSession, note_ids: set[int], period: str) -> set[int]:
    """The credit notes that the GSTR-2B of the same month already shows."""
    if not note_ids:
        return set()
    M, L = matching.M, matching.L
    return set((await session.execute(
        select(ItcDocument.credit_note_id).join(M, M.itc_document_id == ItcDocument.id).join(L, L.id == M.gstr2b_document_id)
        .join(Gstr2bImport, Gstr2bImport.id == L.import_id)
        .where(ItcDocument.credit_note_id.in_(note_ids), M.status == "active", M.decision == "linked",
               Gstr2bImport.status == "current", Gstr2bImport.period == period))).scalars())


async def manual_note_table(session: AsyncSession) -> str | None:
    """The table the accountant confirmed for a note reversed by hand; None = not confirmed."""
    return TABLES.get(await options.value_on(session, NOTE_TABLE, business_today()) or "")


async def note_tables(session: AsyncSession, plans: list[tuple[ItcEntry, ItcDocument]], period: str) -> dict[int, str | None]:
    """{planned credit note reversal: its table, or None while the accountant has not confirmed it}."""
    mine = [e for e, _ in plans if e.to_state == REDUCED and e.cause == NOTE]
    shown = await _notes_in_2b(session, {e.credit_note_id for e in mine}, period)
    by_hand = await manual_note_table(session)
    return {e.id: IN_2B if e.credit_note_id in shown else by_hand for e in mine}


async def problems(session: AsyncSession, period: str, filed_on: dt.date | None = None) -> list[Problem]:
    """``filed_on``: the day the return is filed; the due date stands in for it before."""
    out = []
    for c in await unpaid.due_reversals(session, period):
        out.append(Problem(code="undecided_180", document_id=c.doc.id, ref=c.doc.source_ref,
                           text=f"{c.doc.source_ref}, {c.doc.supplier_name}: {c.proposal.change.total:,.2f} of its GST has to be given back "
                                "(180 days). Decide it first."))
    plans = await _plans(session, period)
    owing = {e.id: d for e, d in plans if interest.needs_interest(e)}
    if owing:
        worked = await interest.of_entries(session, owing, {period: filed_on} if filed_on else None)
        made = await adjustments(session, {i: d.id for i, d in owing.items()})
        for i, d in owing.items():
            x = worked[i]
            if x.chosen is None:
                text = "the interest method is not confirmed by the GST consultant (Settings → GST → Options)."
            elif x.chosen.interest is None:
                text = f"the interest is not known. {x.chosen.problem}"
            elif x.entry.interest is None:
                text = "nobody has reviewed the interest yet."
            elif (a := made[i].now) is not None:
                if a.calculated == x.chosen.interest:
                    continue
                text = (f"the interest was adjusted to {a.adjusted:,.2f} when the ERP worked out {a.calculated:,.2f}, but on "
                        f"{x.given_back_on:%d-%m-%Y} that is {x.chosen.interest:,.2f}. Review it again for that day.")
            elif x.entry.interest != x.chosen.interest:
                text = (f"the interest was reviewed as {x.entry.interest:,.2f}, but on {x.given_back_on:%d-%m-%Y} it is "
                        f"{x.chosen.interest:,.2f}. Review it again for that day.")
            else:
                continue
            out.append(Problem(code="interest", document_id=d.id, entry_id=i, ref=d.source_ref, text=f"{d.source_ref}: {text}"))
    waiting = [i for i, table in (await note_tables(session, plans, period)).items() if table is None]
    for e, d in plans:
        if e.id in waiting:
            out.append(Problem(code="note_table", document_id=d.id, entry_id=e.id, ref=d.source_ref,
                               text=f"{d.source_ref}: {Tax.of(e).total:,.2f} is reversed for a credit note that the GSTR-2B of this month "
                                    "does not show. Its table in GSTR-3B awaits the accountant's confirmation (Settings → GST → Options)."))
    return out


async def before_filing(session: AsyncSession, period: str, filed_on: dt.date) -> list[dict]:
    """Refuse the filing while something is open. Otherwise fix the tables and return the working kept with the filing."""
    found = await problems(session, period, filed_on)
    if found:
        raise ConflictError(f"The GSTR-3B of {period} cannot be recorded yet. " + " ".join(p.text for p in found[:5])
                            + (f" And {len(found) - 5} more." if len(found) > 5 else ""),
                            details={"problems": [p.model_dump() for p in found]})
    plans = await _plans(session, period)
    await engine.lock(session, {d.id for _, d in plans})
    tables = await note_tables(session, plans, period)
    owing = [e.id for e, _ in plans if interest.needs_interest(e)]
    worked = await interest.of_entries(session, owing, {period: filed_on}) if owing else {}
    made = await adjustments(session, {e.id: d.id for e, d in plans if e.id in worked})
    out = []
    for e, d in plans:
        a = made[e.id].now if e.id in made else None
        if e.id in tables:
            e.report_table = tables[e.id]
        x = worked.get(e.id)
        out.append({"entry_id": e.id, "document": d.doc_no or d.source_ref, "ref": d.source_ref, "cause": e.cause, "to": e.to_state,
                    **Tax.of(e).text(), "table": e.report_table, "interest": f"{e.interest:.2f}" if e.interest is not None else None,
                    **({"interest_method": x.method, "interest_parts": [
                        {"amount": f"{p.amount:.2f}", "from": p.since.isoformat(), "to": p.until.isoformat(), "days": p.days,
                         "interest": f"{p.interest:.2f}"} for p in x.chosen.parts]} if x is not None else {}),
                    **({"interest_calculated": f"{a.calculated:.2f}", "interest_reason": a.reason} if a is not None else {})})
    await session.flush()
    return out


async def review_interest(session: AsyncSession, entry_id: int, filed_on: dt.date, expected: Decimal, actor: int, *,
                          adjusted: Decimal | None = None, reason: str = "") -> None:
    """A person has checked the interest of one reversal for the day the return is filed. ``adjusted``: another amount than the
    worked out one (``expected``), only for the 180 days and only with a reason; both are kept in the audit history."""
    reason = reason.strip()
    if adjusted == expected:
        adjusted = None
    if adjusted is not None and len(reason) < 5:
        raise ValidationError("Enter the reason for the adjustment (at least 5 characters).",
                              details={"field_errors": {"reason": "at least 5 characters"}})
    e = await session.get(ItcEntry, entry_id)
    if e is None or not (interest.needs_interest(e) or interest.may_owe(e)):
        raise NotFoundError("This reversal carries no interest.")
    await engine.lock_unfiled(session, e.period)
    await engine.lock(session, [e.document_id])
    await session.refresh(e)
    if e.status != PLANNED:
        raise ConflictError("This reversal is not open any more. Load the page again.")
    x = (await interest.of_entries(session, [e.id], {e.period: filed_on}))[e.id]
    if not interest.needs_interest(e):
        if adjusted is not None:
            raise ConflictError("Only the interest of the 180 days can be adjusted. Nothing was saved.")
        # Another reason than the 180 days: the person chooses which result applies. "None" is a note on the open point.
        if expected not in [r.interest for r in (x.a, x.b) if r.interest is not None]:
            raise ConflictError(f"Choose one of the two results for {filed_on:%d-%m-%Y}. Load the page again. Nothing was saved.")
    elif x.chosen is None:
        raise ConflictError("The GST consultant has not confirmed the interest method yet. The Admin enters it in Settings → GST → "
                            "Options. Until then both results are only for comparison.")
    elif x.chosen.interest is None:
        raise ConflictError(f"The interest is not known. {x.chosen.problem}")
    elif x.chosen.interest != expected:
        raise ConflictError(f"The interest for {filed_on:%d-%m-%Y} is now {x.chosen.interest:,.2f}. Load the page again. Nothing was saved.")
    before, e.interest = e.interest, expected if adjusted is None else adjusted
    await session.flush()
    await record_audit(session, actor_user_id=actor, action=REVIEW if adjusted is None else ADJUST, entity_type="itc_document", entity_id=e.document_id,
                       before={"interest": str(before) if before is not None else None},
                       after={"entry_id": e.id, "interest": str(e.interest), "method": x.method, "filed_on": filed_on.isoformat(),
                              **({} if adjusted is None else {
                                  "calculated": str(expected), "difference": str(adjusted - expected), "reason": reason,
                                  "parts": [{"amount": str(p.amount), "since": p.since.isoformat(), "until": p.until.isoformat(),
                                             "days": p.days, "interest": str(p.interest)} for p in x.chosen.parts]})})
