"""What came out of the printer: the reconciliation of print requests (owner request 2026-12-20).

A request is *not opened* until its labels are handed to the browser's print dialog (``printing.handover``, once
ever), then *awaiting outcome* until a person has looked at the printer and reported each label (``report``, once
ever), then *closed*. The server cannot see the printer, so it never guesses in between:

* while a real-label request is not closed, none of its items can be requested again, by anyone, from any computer;
* while a pilot request is not closed, no other pilot label can be requested (``physical.gate``);
* a TEST ONLY label that was handed over is reported before the next one is requested.

After the report, another label for an item is a new, deliberate request: counted, and recorded as a reprint.

**Pilot** (owner decision 2026-12-20): a label that did not come out, or whose result nobody knows, ends the pilot
like a failed inspection. The acceptance is revoked in the same transaction, the labels stay counted, and a new
pilot needs a new test run and a new decision of the owner.
"""
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.tag_print import p6, physical, service
from app.modules.tag_print.models import KIND_LABELS, KIND_TEST, TagPrintLog, TagPrintRequest
from app.modules.tag_print.outcome_models import (
    NOT_PRINTED, PRINTED, RESULTS, UNKNOWN, TagPrintHandover, TagPrintOutcome,
)
from app.modules.tag_print.physical_models import (
    TagPrintPhysicalAcceptance, TagPrintPhysicalRevocation, TagPrintRequestPhysical,
)
from app.rbac.models import User

PERM_REPRINT = "tag_print:reprint"
NOT_OPENED, AWAITING, CLOSED = "not_opened", "awaiting_outcome", "closed"
ENTITY = "tag_print_request"


class OutcomeAlreadyReported(ConflictError):
    code = "print_outcome_already_reported"


class OutcomeInvalid(ValidationError):
    code = "print_outcome_invalid"


async def records(session: AsyncSession, request_id: int) -> tuple[TagPrintHandover | None, TagPrintOutcome | None]:
    return await session.get(TagPrintHandover, request_id), await session.get(TagPrintOutcome, request_id)


def state(handover: TagPrintHandover | None, outcome: TagPrintOutcome | None) -> str:
    return CLOSED if outcome is not None else AWAITING if handover is not None else NOT_OPENED


def outcome_out(o: TagPrintOutcome | None) -> dict | None:
    return None if o is None else {
        "dialog_opened": o.dialog_opened, "results": o.results, "printed": o.printed_count,
        "not_printed": o.not_printed_count, "unknown": o.unknown_count, "reason": o.reason,
        "ended_acceptance_id": o.ended_acceptance_id, "reported_by_user_id": o.reported_by_user_id,
        "reported_by": o.reporter_snapshot, "reported_at": o.reported_at}


# ---------------------------------------------------------------------------------------------
# Open requests
# ---------------------------------------------------------------------------------------------
def _open():
    """Requests that still need an answer. A TEST ONLY label that was never handed over printed nothing and holds no
    item, and requests from before the physical gate (no link row) are history only."""
    return (select(TagPrintRequest)
            .join(TagPrintRequestPhysical, TagPrintRequestPhysical.request_id == TagPrintRequest.id)
            .outerjoin(TagPrintHandover, TagPrintHandover.request_id == TagPrintRequest.id)
            .outerjoin(TagPrintOutcome, TagPrintOutcome.request_id == TagPrintRequest.id)
            .where(TagPrintOutcome.request_id.is_(None),
                   or_(TagPrintRequest.kind == KIND_LABELS, TagPrintHandover.request_id.is_not(None))))


async def refuse_open_items(session: AsyncSession, product_ids: list[int]) -> None:
    """Under the guard: none of these items may be in a request whose outcome is not known."""
    rows = (await session.execute(
        _open().join(TagPrintLog, TagPrintLog.request_id == TagPrintRequest.id)
        .where(TagPrintLog.product_id.in_(product_ids))
        .with_only_columns(TagPrintRequest.id, TagPrintLog.product_id, TagPrintLog.tag_number)
        .order_by(TagPrintRequest.id, TagPrintLog.position))).all()
    if rows:
        ids = sorted({r[0] for r in rows})
        raise physical.PrintOutcomeUnresolved(
            "It is not known yet whether these labels came out: " + ", ".join(sorted({r[2] for r in rows}))
            + " (request " + ", ".join(f"#{i}" for i in ids) + "). Report that first." + physical.NOTHING,
            details={"request_ids": ids, "labels": [
                {"request_id": r, "product_id": p, "tag_number": t} for r, p, t in rows]})


async def refuse_open_test(session: AsyncSession) -> None:
    ids = list((await session.execute(_open().where(TagPrintRequest.kind == KIND_TEST)
                                      .with_only_columns(TagPrintRequest.id).order_by(TagPrintRequest.id))).scalars())
    if ids:
        raise physical.PrintOutcomeUnresolved(
            "It is not known yet whether the TEST ONLY label of request " + ", ".join(f"#{i}" for i in ids)
            + " came out. Report that first." + physical.NOTHING, details={"request_ids": ids})


def _may_report(user: User, rec: TagPrintRequest) -> bool:
    codes = user.effective_permission_codes
    return rec.user_id == user.id or "*" in codes or PERM_REPRINT in codes


async def _open_pilot(session: AsyncSession, rec: TagPrintRequest) -> TagPrintPhysicalAcceptance | None:
    """The limited acceptance whose pilot this request belongs to, while that pilot can still be completed."""
    if rec.kind != KIND_LABELS:
        return None
    link = await session.get(TagPrintRequestPhysical, rec.id)
    a = await session.get(TagPrintPhysicalAcceptance, link.acceptance_id) if link and link.acceptance_id else None
    if a is None or a.id in await physical._ids(session, TagPrintPhysicalRevocation.acceptance_id):
        return None
    pilot = await physical.pilot_of(session, a)
    return a if pilot is not None and not pilot.passed else None


async def unresolved_out(session: AsyncSession, user: User) -> dict:
    """Every open request of every user, oldest first: what must be answered before its items are printed again."""
    recs = (await session.execute(_open().order_by(TagPrintRequest.id))).scalars().all()
    names, items = await service.user_names(session, {r.user_id for r in recs}), []
    for r in recs:
        handover, outcome = await records(session, r.id)
        items.append({
            "request_id": r.id, "kind": r.kind, "requested_at": r.requested_at, "user_id": r.user_id,
            "user_name": names.get(r.user_id), "config_version": r.config_version, "state": state(handover, outcome),
            "handed_over_at": handover.handed_over_at if handover else None,
            "labels": [{k: lb[k] for k in ("position", "product_id", "tag_number")} for lb in r.response["labels"]],
            "pilot": await _open_pilot(session, r) is not None,
            "mine": r.user_id == user.id, "can_report": _may_report(user, r)})
    return {"items": items}


# ---------------------------------------------------------------------------------------------
# The report
# ---------------------------------------------------------------------------------------------
def _results(rec: TagPrintRequest, given: list[dict]) -> list[dict]:
    labels = {lb["position"]: lb for lb in rec.response["labels"]}
    positions = [x["position"] for x in given]
    if sorted(positions) != sorted(labels) or any(x["result"] not in RESULTS for x in given):
        raise OutcomeInvalid("Say for every label of the request, once, whether it came out." + physical.NOTHING,
                             details={"positions": sorted(labels), "results": list(RESULTS)})
    return [{"position": x["position"], "product_id": labels[x["position"]]["product_id"],
             "tag_number": labels[x["position"]]["tag_number"], "result": x["result"]}
            for x in sorted(given, key=lambda x: x["position"])]


async def report(session: AsyncSession, user: User, request_id: int, *, results: list[dict], reason: str | None) -> dict:
    """The one, final record of what came out. The person who printed reports it, or a holder of the reprint
    permission when that person cannot."""
    missing_some = any(x["result"] != PRINTED for x in results)
    reason = physical._reason(reason) if missing_some else None
    try:
        generation = await physical.acquire_guard(session, bump=missing_some)      # it may end an acceptance
        rec = await session.get(TagPrintRequest, request_id)
        if rec is None:
            raise NotFoundError(f"Print request {request_id} does not exist.")
        if not _may_report(user, rec):
            raise PermissionDeniedError("Only the person who printed these labels, or someone who may reprint, can report "
                                        "what came out." + physical.NOTHING)
        handover, outcome = await records(session, rec.id)
        if outcome is not None:
            raise OutcomeAlreadyReported(f"What came out for request #{rec.id} is already recorded." + physical.NOTHING,
                                         details={"request_id": rec.id})
        stored = _results(rec, results)
        if handover is None and any(x["result"] != NOT_PRINTED for x in stored):
            raise OutcomeInvalid("This request never opened the print dialog, so no label can have come out."
                                 + physical.NOTHING, details={"state": NOT_OPENED})
        lost = [x["tag_number"] for x in stored if x["result"] != PRINTED]
        ended = await _open_pilot(session, rec) if lost else None
        out = TagPrintOutcome(
            request_id=rec.id, dialog_opened=handover is not None, results=stored,
            printed_count=len(stored) - len(lost), not_printed_count=sum(x["result"] == NOT_PRINTED for x in stored),
            unknown_count=sum(x["result"] == UNKNOWN for x in stored), reason=reason,
            ended_acceptance_id=ended.id if ended else None, reported_by_user_id=user.id,
            reporter_snapshot=p6._identity(user), reported_at=physical._now())
        session.add(out)
        await session.flush()
        void = []
        if ended is not None:
            # 20.5.1: no label of a pilot that cannot be completed is released, inspected or not.
            void = [{"request_id": lg.request_id, "product_id": lg.product_id, "tag_number": lg.tag_number}
                    for lg, _ in (await p6._pilot_labels(session, ended.id)).values()]
            await p6._revoke_acceptance(session, user, ended, (
                f"Pilot failed: request #{rec.id}, no label confirmed for " + ", ".join(lost))[:500], generation)
        result = {"request_id": rec.id, "state": CLOSED, "outcome": outcome_out(out), "pilot_ended": ended is not None,
                  "void_labels": void}
        await record_audit(session, actor_user_id=user.id, action="tag_print.outcome", entity_type=ENTITY,
                           entity_id=rec.id, before=None, after=physical._plain(result))
        await session.commit()
        return result
    except Exception:
        await session.rollback()
        raise
