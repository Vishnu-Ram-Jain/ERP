"""What a person decides about input credit (GST Phase 2, sections 3 and 4). Every step needs ``gst:itc``, a reason, the
lock of the GST month it is reported in and the lock of the documents, and is written to the audit log.

``checks`` says what is still missing before GST may be confirmed as eligible; the program never confirms by itself.
"""
from dataclasses import dataclass
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import months, periods
from app.modules.gst import service as gst
from app.modules.gst.returns import first_day, next_month
from app.modules.itc import engine, matching, payments, unpaid
from app.modules.itc.amounts import NONE, Tax
from app.modules.itc.models import (
    ACTIVE,
    AVAILABLE,
    BLOCKED,
    CLAIMED,
    DIFFERENCE,
    ELIGIBLE,
    FOR_GOOD,
    HOLD,
    LINKED,
    MISTAKE,
    NOT_FILED,
    NOT_OURS,
    NOT_RECEIVED,
    PENDING,
    PROBABLE,
    REVERSE,
    PLANNED,
    TEMPORARY,
    Gstr2bDocument,
    Gstr2bImport,
    ItcDocument,
    ItcMatch,
)
from app.modules.itc.register import ENTITY

NO_CREDIT_TYPES = ("composition", "unregistered")
MANUAL_HOLDS = (NOT_FILED, NOT_RECEIVED, MISTAKE)
CAUSE_NAMES = {
    "recorded": "Recorded", "amended": "Our record was changed", "confirmed": "Confirmed as eligible", "filed": "Claimed in GSTR-3B",
    "unpaid_180": "Not paid within 180 days", "supplier_not_filed": "The supplier did not file GSTR-3B", "not_received": "Goods or service not received",
    "mistake": "Claimed by mistake", "cured": "The reason has ended", "credit_note": "Supplier's credit note", "correction": "Corrected",
    "gift": "Given as a gift", "personal": "Not for the business", "time_limit": "Time limit passed", "place_of_supply": "Place of supply",
    "blocked_by_law": "Blocked by law", "on_the_bill": "Marked on the bill as not claimable"}


class Check(BaseModel):
    code: str
    ok: bool
    text: str


@dataclass
class Facts:
    """Everything a decision on one document looks at, read under its lock."""
    doc: ItcDocument
    balance: engine.Balance
    match: ItcMatch | None
    line: Gstr2bDocument | None
    line_period: str | None
    others: Tax                                # what other documents already take from the same line
    twins: int                                 # other documents or lines with the same invoice, not decided yet
    planned: Tax                               # confirmed, in a return that is not recorded yet
    shop_registered: bool = True
    limit: Tax | None = None                   # the most that may stand as credit: the supplier's unpaid and returned part taken off
    standing: payments.Standing | None = None


def claim_month(f: Facts) -> str:
    """The first month this credit belongs in: that of the GSTR-2B line, never before our own record."""
    start = periods.month_of(f.doc.entry_date)
    if f.doc.route == REVERSE:
        return max(start, f.doc.liability_period or start)
    return max(start, f.line_period or start)


def in_time(doc: ItcDocument, period: str) -> bool:
    """The return of ``period`` can be filed, at the earliest, on the day after the month ends."""
    return doc.claim_limit is None or first_day(next_month(period)) <= doc.claim_limit


def checks(f: Facts, period: str) -> list[Check]:
    d, out = f.doc, []

    def add(code: str, ok: bool, good: str, bad: str) -> None:
        out.append(Check(code=code, ok=ok, text=good if ok else bad))
    add("shop", f.shop_registered, "The shop's GSTIN is recorded", "The shop's GSTIN is not recorded")
    add("open", d.status == ACTIVE, "The record is active", "The record was cancelled")
    if d.route == REVERSE:
        add("liability", bool(d.liability_period), f"The tax to pay is recorded for {d.liability_period}",
            "The reverse charge tax is not recorded")
        add("liability_first", bool(d.liability_period) and period >= (d.liability_period or ""),
            "The tax is paid in this return or an earlier one", f"The tax is due in {d.liability_period}: credit cannot come before it")
    else:
        add("details", bool(d.supplier_gstin and d.doc_no and d.doc_date), "The supplier's GSTIN, invoice number and date are recorded",
            "Missing: " + ", ".join(n for n, v in (("the supplier's GSTIN", d.supplier_gstin), ("the invoice number", d.doc_no),
                                                   ("the invoice date", d.doc_date)) if not v))
        add("supplier", d.supplier_type not in NO_CREDIT_TYPES, "The supplier can charge GST",
            f"A {d.supplier_type} supplier cannot pass on GST credit")
        month = f"{first_day(f.line_period):%b %Y}" if f.line_period else ""
        add("gstr2b", f.line is not None, f"Found in the GSTR-2B of {month}", "Not found in an uploaded GSTR-2B")
        if f.line is not None:
            add("available", f.line.list == AVAILABLE, "GSTR-2B says the credit is available",
                "GSTR-2B says the credit is not available" + (f" (reason {f.line.reason_code})" if f.line.reason_code else ""))
        add("single", f.twins == 0, "Entered once and reported once",
            "The same invoice appears twice: decide on the other one first")
        if f.standing is not None and f.standing.waiting.total:
            add("returned", bool(suggested(f).total), f"{f.standing.waiting.total:,.2f} of the GST waits for the credit note of returned goods",
                "The GST of the returned goods waits for the supplier's credit note")
        if d.last_day_180 is not None and business_today() > d.last_day_180:
            s = f.standing
            open_part = bool(s and s.unpaid)
            add("paid", bool(suggested(f).total) or not open_part,
                f"Older than 180 days: only the paid part counts ({s.unpaid:,.2f} is unpaid)" if open_part else "The supplier is paid",
                f"Older than 180 days and {s.unpaid if s else 0:,.2f} is unpaid: it can be claimed when the supplier is paid")
    add("time", in_time(d, period), "Within the time limit", f"The time limit was {d.claim_limit:%d-%m-%Y}" if d.claim_limit else "")
    add("not_held", not f.balance.pending_held, "Nothing holds it back", "Held back until its reason is settled")
    return out


def suggested(f: Facts) -> Tax:
    """The GST that may be confirmed: what is pending, never more than the line of the GSTR-2B has left after what this record
    and others already took from it."""
    left = f.balance.claimable
    if f.limit is not None:
        left = left.lower(f.limit.minus(f.balance.now[CLAIMED]).minus(f.balance.now[ELIGIBLE]).above_zero())
    if f.doc.route == REVERSE:
        return left
    return left.lower(Tax.of(f.line).minus(f.others).minus(_taken(f.balance)).above_zero()) if f.line is not None else NONE


def differs(f: Facts, within: Decimal) -> bool:
    if f.line is None:
        return False
    return not matching.close(f.line, f.doc, within) or f.line.supplier_gstin != f.doc.supplier_gstin or f.match.result in (
        DIFFERENCE, PROBABLE)


def _taken(b: engine.Balance) -> Tax:
    return b.now[ELIGIBLE].plus(b.now[CLAIMED]).plus(b.now[TEMPORARY])


async def facts(session: AsyncSession, docs: list[ItcDocument], entries: dict[int, list] | None = None) -> dict[int, Facts]:
    """Read once for many documents."""
    ids = [d.id for d in docs]
    matches = {m.itc_document_id: m for m in await matching.active_matches(session, matching.M.itc_document_id.in_(ids))} if ids else {}
    line_ids = {m.gstr2b_document_id for m in matches.values()}
    pairs = await matching.current_lines(session, matching.L.id.in_(line_ids)) if line_ids else []
    lines = {ln.id: (ln, imp.period) for ln, imp in pairs}
    sharing = await matching.active_matches(session, matching.M.gstr2b_document_id.in_(line_ids)) if line_ids else []
    entries = dict(entries or {})
    missing = {*ids, *(m.itc_document_id for m in sharing if m.itc_document_id)} - set(entries)
    entries.update(await engine.entries_of(session, missing))
    balances = {i: engine.balance(e) for i, e in entries.items()}
    twins = await _twins(session, docs, matches)
    registered = await gst.registration_on(session, business_today())
    limits = await unpaid.limits(session, [d for d in docs if balances[d.id].claimable.total])
    out = {}
    for d in docs:
        m = matches.get(d.id)
        ln, period = lines.get(m.gstr2b_document_id, (None, None)) if m else (None, None)
        others = NONE
        for x in sharing if ln is not None else ():
            if x.gstr2b_document_id == ln.id and x.itc_document_id not in (None, d.id):
                others = others.plus(_taken(balances[x.itc_document_id]))
        out[d.id] = Facts(d, balances[d.id], m, ln, period, others, twins.get(d.id, 0),
                          engine.Register(session, d, entries[d.id], 0).planned_claims(), bool(registered), *limits.get(d.id, ()))
    return out


async def _twins(session: AsyncSession, docs: list[ItcDocument], matches: dict[int, ItcMatch]) -> dict[int, int]:
    """How many other records or undecided GSTR-2B lines carry the same invoice."""
    gstins = {d.supplier_gstin for d in docs if d.supplier_gstin}
    if not gstins:
        return {}
    ours: dict[tuple, list[int]] = {}
    rows = list((await session.execute(select(ItcDocument).where(ItcDocument.status == ACTIVE, ItcDocument.supplier_gstin.in_(gstins))
                                       )).scalars())
    for d in rows:
        ours.setdefault(matching.document_identity(d), []).append(d.id)
    lines = await matching.current_lines(session, matching.L.supplier_gstin.in_(gstins), matching.L.list.in_(matching.CREDIT_LISTS))
    decided = {m.gstr2b_document_id for m in await matching.active_matches(
        session, matching.M.gstr2b_document_id.in_([ln.id for ln, _ in lines]))} if lines else set()
    loose: dict[tuple, int] = {}
    replaced = {matching.original_identity(ln) for ln, _ in lines if ln.original_no}
    for ln, _ in lines:
        if ln.id not in decided and not ln.original_no and matching.line_identity(ln) not in replaced:
            loose[matching.line_identity(ln)] = loose.get(matching.line_identity(ln), 0) + 1
    twins_of = [i for v in ours.values() if len(v) > 1 for i in v]
    spent = {i for i, e in (await engine.entries_of(session, twins_of)).items() if not engine.balance(e).in_play.total}
    out = {}
    for d in docs:
        if not d.doc_key or not d.supplier_gstin:
            continue
        key = matching.document_identity(d)
        others = sum(i != d.id and i not in spent for i in ours.get(key, []))
        free = loose.get(key, 0)
        # Without a line of its own, one free line is simply the one to join; two are a duplicate.
        out[d.id] = others + (free if d.id in matches else max(free - 1, 0))
    return out


# ------------------------------------------------------------------ helpers
def _reason(reason: str) -> str:
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError("Enter the reason (at least 5 characters).", details={"field_errors": {"reason": "required"}})
    return reason


async def _document(session: AsyncSession, document_id: int) -> ItcDocument:
    d = await session.get(ItcDocument, document_id)
    if d is None:
        raise NotFoundError("Input credit record not found")
    return d


async def _begin(session: AsyncSession, document_id: int, period: str | None, actor: int) -> tuple[engine.Register, Facts, str]:
    """Lock the month, then the document (with those sharing its GSTR-2B line), and read everything again."""
    d = await _document(session, document_id)
    f = (await facts(session, [d]))[d.id]
    # Without a choice: the claim's own month, or the one of a later step that is not filed yet.
    steps = [e.period for e in (await engine.entries_of(session, [d.id]))[d.id] if e.status == PLANNED and e.to_state == TEMPORARY]
    month = period or await engine.open_month(session, max([claim_month(f), *steps]))
    await months.check_month(session, month)
    await engine.lock_unfiled(session, month)
    ids = {d.id}
    if f.match is not None:
        ids |= {m.itc_document_id for m in await matching.active_matches(
            session, matching.M.gstr2b_document_id == f.match.gstr2b_document_id) if m.itc_document_id}
    regs = await engine.opened(session, ids, actor)
    reg = regs[d.id]
    f = (await facts(session, [reg.doc], {i: r.entries for i, r in regs.items()}))[d.id]
    return reg, f, month


async def _audit(session: AsyncSession, reg: engine.Register, action: str, amount: Tax, period: str, reason: str, **more) -> None:
    await record_audit(session, actor_user_id=reg.actor, action=action, entity_type=ENTITY, entity_id=reg.doc.id,
                       after={"doc_no": reg.doc.doc_no, "source": reg.doc.source_ref, "period": period, "reason": reason, **amount.text(),
                              **more})


# ------------------------------------------------------------------ confirm
async def confirm(session: AsyncSession, document_id: int, actor: int, *, period: str | None = None, reason: str = "",
                  expected: Tax | None = None) -> None:
    """The GST is eligible and is claimed in the GSTR-3B of ``period``. A difference from the GSTR-2B needs a reason; the
    lower tax is claimed and the rest stays pending. ``expected``: the amount the screen showed."""
    reg, f, month = await _begin(session, document_id, period, actor)
    bad = [c.text for c in checks(f, month) if not c.ok]
    if month < claim_month(f):
        bad.append(f"This credit belongs to {claim_month(f)} or a later month")
    if bad:
        raise ConflictError(f"{f.doc.doc_no or f.doc.source_ref} cannot be confirmed yet: {'; '.join(bad)}. Nothing was saved.")
    amount = suggested(f)
    if not amount.total:
        raise ConflictError(f"There is no GST left to confirm on {f.doc.doc_no or f.doc.source_ref}.")
    if expected is not None and expected != amount:
        raise ConflictError(f"The GST that can be confirmed is now {amount.total:,.2f}. Load the page again. Nothing was saved.")
    if differs(f, await matching.tolerance(session)):
        reason = _reason(reason)
    await reg.confirm(amount, month, reason.strip())
    await _audit(session, reg, "confirm", amount, month, reason)


async def take_back(session: AsyncSession, document_id: int, reason: str, actor: int) -> None:
    reason = _reason(reason)
    d = await _document(session, document_id)
    plans = [e for e in (await engine.entries_of(session, [d.id]))[d.id] if e.status == "planned" and e.to_state == CLAIMED]
    for p in sorted({e.period for e in plans}):
        await engine.lock_unfiled(session, p)
    reg = (await engine.opened(session, [d.id], actor))[d.id]
    back = await reg.unconfirm(reason)
    if not back.total:
        raise ConflictError("There is no confirmed GST waiting to be claimed. A claim in a recorded return is corrected by a reversal.")
    await _audit(session, reg, "unconfirm", back, plans[0].period if plans else "", reason)


# ------------------------------------------------------------------ never claimable, given back, claimed again
async def block(session: AsyncSession, document_id: int, amount: Tax | None, cause: str, reason: str, actor: int, *,
                period: str | None = None, given_back: bool = False) -> None:
    """GST that can never be claimed. What is not claimed yet is blocked; what is claimed is given back for good.
    ``given_back``: it is the part that was already given back."""
    reason = _reason(reason)
    if cause not in FOR_GOOD:
        raise ValidationError("Choose why this GST can never be claimed.", details={"field_errors": {"cause": "choose"}})
    reg, f, month = await _begin(session, document_id, period, actor)
    b = f.balance
    if reg.doc.route == REVERSE and cause == "place_of_supply":
        raise ConflictError("This reason does not apply to reverse charge.")
    amount = amount or b.in_play
    if not amount.total or not amount.within(b.in_play):
        raise ConflictError(f"Only {b.in_play.total:,.2f} of this GST is still open. Nothing was saved.")
    if given_back and not amount.within(b.now[TEMPORARY]):
        raise ConflictError(f"Only {b.now[TEMPORARY].total:,.2f} of this GST stands given back. Nothing was saved.")
    free = NONE if given_back else b.now[PENDING].plus(b.now[ELIGIBLE]).plus(reg.planned_claims())
    first = amount.lower(free)
    if first.total:
        await reg.block(first, cause, month, reason)
    await reg.lose(amount.minus(first), cause, month, reason, given_back=given_back)
    await _audit(session, reg, "block", amount, month, reason, cause=cause)


async def unblock(session: AsyncSession, document_id: int, amount: Tax | None, reason: str, actor: int, *, period: str | None = None) -> None:
    """A blocking decision was wrong: the GST is pending again and is checked like any other."""
    reason = _reason(reason)
    reg, f, month = await _begin(session, document_id, period, actor)
    amount = amount or f.balance.now[BLOCKED]
    if not amount.total:
        raise ConflictError("No GST of this record is blocked.")
    await reg.unblock(amount, month, reason)
    await _audit(session, reg, "unblock", amount, month, reason)


async def reverse(session: AsyncSession, document_id: int, amount: Tax | None, cause: str, reason: str, actor: int, *,
                  period: str | None = None) -> None:
    """Give claimed credit back for now, for a reason that can end. Several reasons may hold the same credit."""
    reason = _reason(reason)
    if cause not in MANUAL_HOLDS:
        raise ValidationError("Choose the reason of the reversal.", details={"field_errors": {"cause": "choose"}})
    reg, f, month = await _begin(session, document_id, period, actor)
    b = f.balance
    if any(r.cause == cause for r in b.reasons):
        raise ConflictError("This reason is already recorded. End it first to change its amount.")
    taken = b.now[CLAIMED].plus(b.now[TEMPORARY])
    amount = amount or taken
    if not amount.total or not amount.within(taken):
        raise ConflictError(f"Only {taken.total:,.2f} of this GST was claimed. Nothing was saved.")
    # The amount is a part of the claimed credit; what is not claimed is held back with it.
    held = b.in_play.minus(taken).plus(amount)
    await reg.hold(held, cause, month, reason, calculation={"claimed": taken.text(), "given_back": amount.text()})
    await _audit(session, reg, "reverse", amount, month, reason, cause=cause)


async def end_reason(session: AsyncSession, document_id: int, entry_id: int, reason: str, actor: int, *, period: str | None = None
                     ) -> Tax:
    """The reason of a reversal is settled. Only what no other reason still holds is claimed again."""
    reason = _reason(reason)
    reg, f, month = await _begin(session, document_id, period, actor)
    r = next((x for x in reg.balance.reasons if x.id == entry_id), None)
    if r is None:
        raise NotFoundError("This reason is not open any more.")
    await reg.cure(r, month, reason)
    back = await reg.settle("cured", month, reason)
    await _audit(session, reg, "end_reason", back, month, reason, cause=r.cause, still_held=len(reg.balance.reasons))
    return back


# ------------------------------------------------------------------ lines of the GSTR-2B
async def _line(session: AsyncSession, line_id: int) -> tuple[Gstr2bDocument, Gstr2bImport]:
    found = await matching.current_lines(session, matching.L.id == line_id)
    if not found:
        raise NotFoundError("This GSTR-2B line is not in the current file any more.")
    return found[0]


async def link(session: AsyncSession, line_id: int, document_id: int, reason: str, actor: int) -> None:
    reason = _reason(reason)
    ln, imp = await _line(session, line_id)
    await periods.lock(session, imp.period)
    reg = (await engine.opened(session, [document_id], actor))[document_id]
    d = reg.doc
    if ln.list not in matching.CREDIT_LISTS:
        raise ConflictError("A rejected or reversed line cannot be joined to a purchase.")
    if d.status != ACTIVE or ln.doc_type != d.doc_type or ln.reverse_charge != (d.route == REVERSE):
        raise ConflictError("These two are not the same kind of document. Nothing was saved.")
    if ln.supplier_gstin != d.supplier_gstin and (not d.supplier_gstin or ln.supplier_gstin[2:12] != d.supplier_gstin[2:12]):
        raise ConflictError("The GSTINs belong to different suppliers. Nothing was saved.")
    if any(m.decision != LINKED for m in await matching.active_matches(session, matching.M.gstr2b_document_id == line_id)):
        raise ConflictError("This line already has a decision. Undo it first.")
    was = await matching.match_of(session, d.id)
    if was is not None:
        raise ConflictError("This record is already joined to a GSTR-2B line. Undo that first.")
    result = matching.result_of(ln, d, imp.period, await matching.tolerance(session)) or PROBABLE
    await matching.add(session, ln, d, LINKED, result, actor, automatic=False, reason=reason)


async def decide(session: AsyncSession, line_id: int, decision: str, reason: str, actor: int) -> None:
    """"Not ours", or "hold": decided later."""
    reason = _reason(reason)
    if decision not in (NOT_OURS, HOLD):
        raise ValidationError("Choose a decision.")
    ln, imp = await _line(session, line_id)
    await periods.lock(session, imp.period)
    now = await matching.active_matches(session, matching.M.gstr2b_document_id == line_id)
    if any(m.decision == LINKED for m in now):
        raise ConflictError("This line is joined to a purchase. Undo that first.")
    for m in now:
        await matching.undo(session, m, reason, actor)
    await matching.add(session, ln, None, decision, "", actor, automatic=False, reason=reason)


async def undo_match(session: AsyncSession, match_id: int, reason: str, actor: int) -> None:
    reason = _reason(reason)
    m = await session.get(ItcMatch, match_id)
    if m is None or m.status != ACTIVE:
        raise NotFoundError("This decision is not open any more.")
    if m.itc_document_id is not None:
        d = await _document(session, m.itc_document_id)
        plans = {e.period for e in (await engine.entries_of(session, [d.id]))[d.id] if e.status == "planned"}
        for p in sorted(plans):
            await engine.lock_unfiled(session, p)
        reg = (await engine.opened(session, [d.id], actor))[d.id]
        if matching.final(reg):
            raise ConflictError("The GST of this record is claimed in a recorded return. Reverse the credit first.")
        await reg.unconfirm(reason)
    m = (await matching.active_matches(session, ItcMatch.id == match_id) or [None])[0]
    if m is None:
        raise ConflictError("This decision was changed meanwhile. Load the page again.")
    await matching.undo(session, m, reason, actor)


def discharged(doc: ItcDocument, filed: set[str]) -> bool:
    """Reverse charge tax counts as paid once the GSTR-3B it is due in is recorded: that return cannot be filed unpaid."""
    return bool(doc.liability_period) and doc.liability_period in filed

