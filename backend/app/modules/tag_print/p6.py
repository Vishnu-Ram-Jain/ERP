"""P6 records (P0 V2 design sections 11.6, 14.3 and 20). Real printing needs ALL of these; each is a separate,
append-only, audited action:

1. a **test run** that passed on the current layout (``record_test_run``);
2. the **owner risk records** it needs (``record_risk``): O-9 for a limited run, O-8 while the printer manual's
   dimension b is not clarified. Only the owner in person can record them (``owner.py``);
3. the **acceptance** (``accept``), with the evidence: the only record that allows real printing;
4. under a limited acceptance, the **pilot**: ``physical.gate`` refuses real labels beyond the first 20 until the
   owner has recorded their inspection (``record_verification``). One failed label ends the acceptance.

**A new pilot needs a new validation and a new decision of the owner.** However an acceptance ended (failed pilot, a
label that did not come out, withdrawal, a withdrawn risk record), another one needs a full run on TEST ONLY labels
printed AFTER that end. A run supports one acceptance (the database enforces it too) and an O-9 record serves one. The
used labels of every ended pilot stay counted in its history.

A run records what was tested on paper. The server reads the run's TEST ONLY requests and takes the
fingerprints, the layout and the configuration from THEIR link rows, checks every recorded number
(``p6_rules``) and derives the outcome. Runs of every outcome are stored, append-only and audited.

**A run never allows real printing.** Only a P6 acceptance does, and that is a separate action.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.tag_print import catalog, fingerprints, p6_rules, physical, service
from app.modules.tag_print.models import KIND_TEST, TagPrintLog, TagPrintRequest
from app.modules.tag_print.owner import OwnerProof
from app.modules.tag_print.physical_models import (
    RUN_FULL, RUN_SPOT, TagPrintOwnerRiskAcceptance, TagPrintPhysicalAcceptance, TagPrintPhysicalRevocation,
    TagPrintPhysicalTestRun, TagPrintPostAcceptanceVerification, TagPrintRequestPhysical,
)
from app.rbac.models import User

ENTITY_RUN = "tag_print_physical_test_run"
ENTITY_RISK = "tag_print_owner_risk_acceptance"
ENTITY_ACCEPTANCE = "tag_print_physical_acceptance"
ENTITY_VERIFICATION = "tag_print_post_acceptance_verification"
RATIONALE_MIN, RATIONALE_MAX = 10, 2000


class TestRunInvalid(ValidationError):
    __test__ = False                      # not a pytest class
    code = "test_run_invalid"


class RunNotPassed(ValidationError):
    code = "acceptance_run_not_passed"


class OwnerDecisionNotApproved(ValidationError):
    code = "owner_decision_not_approved"


class ScopeInvalid(ValidationError):
    code = "scope_invalid"


class RationaleRequired(ValidationError):
    code = "rationale_required"


class OwnerRiskRequired(ValidationError):
    code = "owner_risk_acceptance_required"


class EvidenceIncomplete(ValidationError):
    code = "acceptance_evidence_incomplete"


class PilotInspectionInvalid(ValidationError):
    code = "pilot_inspection_invalid"


class RiskAlreadyRecorded(ConflictError):
    code = "owner_risk_already_recorded"


class NotLimited(ConflictError):
    code = "acceptance_not_limited"


class PilotAlreadyRecorded(ConflictError):
    code = "pilot_already_recorded"


async def _links(session: AsyncSession, ids: list[int]) -> list[TagPrintRequestPhysical]:
    """The link rows of the run's requests: all TEST ONLY, all made with one layout and one P0 lineage."""
    if not ids or len(set(ids)) != len(ids):
        raise TestRunInvalid("List the TEST ONLY requests that were printed for this run, each once.",
                             details={"test_request_ids": ids})
    tests = set((await session.execute(select(TagPrintRequest.id).where(
        TagPrintRequest.id.in_(ids), TagPrintRequest.kind == KIND_TEST))).scalars())
    links = list((await session.execute(select(TagPrintRequestPhysical).where(
        TagPrintRequestPhysical.request_id.in_(tests)).order_by(TagPrintRequestPhysical.request_id))).scalars())
    unusable = sorted(set(ids) - {link.request_id for link in links})
    if unusable:
        raise TestRunInvalid("Only TEST ONLY requests made after the measurements were confirmed can support a run. "
                             "Not usable: " + ", ".join(f"#{i}" for i in unusable) + ".",
                             details={"request_ids": unusable})
    if len({(link.f2, link.layout_sha256, link.lineage_id) for link in links}) != 1:
        raise TestRunInvalid("These TEST ONLY requests were not all printed with the same tag layout and printer "
                             "settings. Record a separate run for each.",
                             details={"requests": [{"request_id": link.request_id, "config_version": link.config_version,
                                                    "f2": link.f2} for link in links]})
    return links


def _clean(item: dict) -> dict:
    tested_at = item["tested_at"]
    return {**item, "tested_at": tested_at.astimezone(dt.timezone.utc).isoformat() if tested_at else None}


async def record_test_run(session: AsyncSession, user: User, *, kind: str, config_version: int, f2: str,
                          printer_serial: str | None, scanner_serial: str | None, environment: dict,
                          checklist: list[dict], test_request_ids: list[int]) -> dict:
    """``config_version`` and ``f2`` are only concurrency tokens, compared with what the server derives.
    The tested layout need not be the latest one (exploratory runs), but only a run of the current F2
    can support an acceptance (``matches_current``)."""
    actor = user.id
    try:
        generation = await physical.acquire_guard(session, bump=True)
        links = await _links(session, test_request_ids)
        link = links[-1]                                       # the newest request of the run
        if config_version != link.config_version:
            raise physical.StaleConfigVersion(
                "The run's TEST ONLY requests used another configuration version. Reload and check the run." + physical.NOTHING,
                details={"run_version": link.config_version})
        if f2 != link.f2:
            raise physical.FingerprintMismatch(
                "The run's TEST ONLY requests used another tag layout. Reload and check the run." + physical.NOTHING,
                details={"run_f2": link.f2})
        cfg = catalog.parse((await service.get_version(session, link.config_version)).config)
        now = physical._now()
        saved_serial = cfg.physical.printer.printer_serial
        if saved_serial is not None and printer_serial is not None and printer_serial != saved_serial:
            raise TestRunInvalid("The printer serial differs from the one saved in the printer settings."
                                 + physical.NOTHING, details={"printer_serial": saved_serial})
        late = [i["item"] for i in checklist if i["tested_at"] and i["tested_at"] > now + dt.timedelta(minutes=5)]
        if late:
            raise TestRunInvalid("A test cannot have been done in the future: " + ", ".join(late) + "."
                                 + physical.NOTHING, details={"items": {k: ["The date is in the future."] for k in late}})
        ctx = p6_rules.Context(kind, cfg, test_request_ids)
        items, refused = p6_rules.check([_clean(i) for i in checklist], ctx)
        if refused:
            raise TestRunInvalid(
                "The run was not recorded: the measurements do not support the result of " + ", ".join(refused)
                + ". Correct them, or record what actually happened (FAIL, PARTIAL, BLOCKED or NOT_RUN).",
                details={"items": refused})
        current = await physical.evaluate(session)
        limited = kind != RUN_SPOT or (current.acceptance is not None and current.f2 == link.f2
                                       and current.acceptance.scope == "limited")
        run = TagPrintPhysicalTestRun(
            kind=kind, config_version=link.config_version, f1v=link.f1v, f2=link.f2,
            layout_sha256=link.layout_sha256, layout_snapshot=cfg.physical.layout.model_dump(mode="json"),
            renderer_version=link.renderer_version, lineage_id=link.lineage_id, printer_serial=printer_serial,
            scanner_serial=scanner_serial, environment=environment, checklist=items,
            outcome=p6_rules.outcome(items, limited_allowed=limited), test_request_ids=sorted(test_request_ids),
            recorded_by_user_id=actor, recorded_at=now, guard_generation=generation)
        session.add(run)
        await session.flush()
        out = run_out(run, current)
        await record_audit(session, actor_user_id=actor, action="tag_print_physical.test_run", entity_type=ENTITY_RUN,
                           entity_id=run.id, before=None, after=physical._plain({
                               **{k: v for k, v in out.items() if k not in ("checklist", "open_items", "layout_snapshot",
                                                                            "matches_current")},
                               "results": {i["item"]: i["result"] for i in items}}))
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


def run_out(run: TagPrintPhysicalTestRun, current: physical.Readiness) -> dict:
    return {"id": run.id, "kind": run.kind, "outcome": run.outcome, "config_version": run.config_version,
            "f1v": run.f1v, "f2": run.f2, "layout_sha256": run.layout_sha256, "layout_snapshot": run.layout_snapshot,
            "renderer_version": run.renderer_version, "lineage_id": run.lineage_id,
            "printer_serial": run.printer_serial, "scanner_serial": run.scanner_serial,
            "environment": run.environment, "checklist": run.checklist,
            "open_items": p6_rules.open_items(run.checklist), "test_request_ids": run.test_request_ids,
            "recorded_by_user_id": run.recorded_by_user_id, "recorded_at": run.recorded_at,
            "guard_generation": run.guard_generation,
            "matches_current": current.f2 == run.f2 and current.confirmation is not None
            and current.confirmation.lineage_id == run.lineage_id}


# ---------------------------------------------------------------------------------------------
# What the acceptance and the risk records share
# ---------------------------------------------------------------------------------------------
async def _current(session: AsyncSession, config_version: int, f2: str) -> physical.Readiness:
    """The saved layout, printable and with P0 active; ``config_version`` and ``f2`` are concurrency tokens."""
    r = await physical.evaluate(session)
    if not r.configured:
        raise physical.NotConfigured(physical.NOT_CONFIGURED, details={"reason": r.not_configured_reason})
    if config_version != r.config_version:
        raise physical.StaleConfigVersion("The Tag Print Configuration was saved again. Reload and review it."
                                          + physical.NOTHING, details={"current_version": r.config_version})
    if r.confirmation is None:
        raise physical.PhysicalUnconfirmed("The tag measurements of the saved configuration are not confirmed (P0)."
                                           + physical.NOTHING, details={"state": r.state})
    if r.layout_issues:
        raise physical.LayoutInvalid("The saved tag layout cannot be printed: "
                                     + " ".join(i["message"] for i in r.layout_issues) + physical.NOTHING,
                                     details={"issues": r.layout_issues})
    if f2 != r.f2:
        raise physical.FingerprintMismatch("The tag layout or printer settings changed. Reload and review them."
                                           + physical.NOTHING, details={"current_f2": r.f2})
    return r


async def _last_end(session: AsyncSession) -> int | None:
    """The guard generation at which the latest acceptance ended, whatever its layout: revoked (a withdrawal, a failed
    pilot or a label that did not come out) or a risk record it relied on was withdrawn."""
    used = {i for ids in (await session.execute(select(TagPrintPhysicalAcceptance.risk_acceptance_ids))).scalars()
            for i in ids or []}
    rows = (await session.execute(select(
        TagPrintPhysicalRevocation.acceptance_id, TagPrintPhysicalRevocation.risk_acceptance_id,
        TagPrintPhysicalRevocation.guard_generation))).all()
    return max((g for acceptance, risk, g in rows if acceptance is not None or risk in used), default=None)


async def _spent(session: AsyncSession, runs: list[TagPrintPhysicalTestRun]) -> dict[int, str]:
    """The runs that are no fresh validation any more, and why."""
    used = set((await session.execute(select(TagPrintPhysicalAcceptance.test_run_id))).scalars())
    ended_at = await _last_end(session)
    wanted = {i for r in runs for i in r.test_request_ids}
    printed_at = dict((await session.execute(select(
        TagPrintRequestPhysical.request_id, TagPrintRequestPhysical.guard_generation)
        .where(TagPrintRequestPhysical.request_id.in_(wanted)))).tuples().all())

    def why(run: TagPrintPhysicalTestRun) -> str | None:
        if run.id in used:
            return "run_used"
        if ended_at is not None and any(printed_at.get(i, -1) < ended_at for i in run.test_request_ids or [0]):
            return "printed_before_end"
        return None
    return {r.id: w for r in runs if (w := why(r)) is not None}


async def _passed_run(session: AsyncSession, run_id: int, r: physical.Readiness) -> TagPrintPhysicalTestRun:
    """A full run that passed on the current layout and lineage, never used for an acceptance, with test labels
    printed after every earlier acceptance ended."""
    run = await session.get(TagPrintPhysicalTestRun, run_id)
    if run is None:
        raise NotFoundError(f"Test run {run_id} does not exist.")
    if run.f2 != r.f2 or run.lineage_id != r.confirmation.lineage_id:
        raise physical.FingerprintMismatch("This test run was made with another tag layout or another confirmation of "
                                           "the measurements. A new full run is needed." + physical.NOTHING,
                                           details={"run_f2": run.f2, "current_f2": r.f2})
    if run.kind != RUN_FULL or run.outcome not in ("passed_full", "passed_limited"):
        raise RunNotPassed(f"Test run {run.id} cannot support an acceptance: it is {run.kind}, {run.outcome}."
                           + physical.NOTHING, details={"kind": run.kind, "outcome": run.outcome})
    why = (await _spent(session, [run])).get(run.id)
    if why == "run_used":
        raise RunNotPassed(f"Test run {run.id} already supported an acceptance. A new acceptance needs a new full run with "
                           "new TEST ONLY labels." + physical.NOTHING, details={why: True})
    if why is not None:
        raise RunNotPassed("An acceptance ended after these test labels were printed. A new full run with new TEST "
                           "ONLY labels is needed." + physical.NOTHING, details={why: True})
    return run


def _identity(user: User, proof: OwnerProof | None = None) -> dict:
    out = {"user_id": user.id, "username": user.username, "full_name": user.full_name, "role_name": user.role.name,
           "is_superuser": user.is_superuser}
    return out if proof is None else {**out, "verified_by": "owner_passphrase", "owner_key_id": proof.key_id}


def _rationale(raw: str | None, field: str) -> str:
    text = (raw or "").strip()
    if not RATIONALE_MIN <= len(text) <= RATIONALE_MAX:
        msg = f"A written reason of {RATIONALE_MIN} to {RATIONALE_MAX} characters is required."
        raise RationaleRequired(msg, details={"field_errors": {field: msg}})
    return text


def _acknowledged(given: str, expected: str, field: str) -> str:
    if (given or "").strip() != expected:
        raise physical.AcknowledgementRequired("The exact acknowledgement is required." + physical.NOTHING,
                                               details={"field": field, "expected": expected})
    return expected


# ---------------------------------------------------------------------------------------------
# Owner risk records (20.6)
# ---------------------------------------------------------------------------------------------
def _risk_scope(decision_ref: str, r: physical.Readiness, run: TagPrintPhysicalTestRun) -> dict:
    """What the record covers NOW, worked out by the server. A record is in scope while this is unchanged."""
    if decision_ref == "O-8":
        p = r.cfg.physical.printer
        return {"printer_model": p.printer_model, "printer_serial": p.printer_serial,
                "printer_firmware": p.printer_firmware, "stock_baseline": r.confirmation.decision_ref or "measured",
                "discrepancy_id": "U10"}
    return {"f2": r.f2, "test_run_id": run.id, "limited_items": list(p6_rules.LIMITABLE),
            "reason": p6_rules.LIMITATION_REASON}


async def _usable_risks(session: AsyncSession, decision_ref: str, scope: dict) -> set[int]:
    """Unrevoked records of exactly this scope. An O-9 record serves one acceptance only."""
    spent = await physical._ids(session, TagPrintPhysicalRevocation.risk_acceptance_id)
    if decision_ref == "O-9":
        for ids in (await session.execute(select(TagPrintPhysicalAcceptance.risk_acceptance_ids))).scalars():
            spent |= set(ids or [])
    rows = (await session.execute(select(TagPrintOwnerRiskAcceptance).where(
        TagPrintOwnerRiskAcceptance.decision_ref == decision_ref))).scalars().all()
    return {x.id for x in rows if x.scope == scope and x.id not in spent}


async def record_risk(session: AsyncSession, user: User, proof: OwnerProof | None, *, decision_ref: str, config_version: int, f2: str,
                      test_run_id: int, rationale: str, acknowledgement: str) -> dict:
    try:
        generation = await physical.acquire_guard(session, bump=True)
        await physical.require_owner_authority(session, user, proof)
        decision = p6_rules.OWNER_RISK_ACCEPTANCES.get(decision_ref)
        if decision is None:
            raise OwnerDecisionNotApproved(f"Decision {decision_ref} is not approved for use in the application.")
        r = await _current(session, config_version, f2)
        run = await _passed_run(session, test_run_id, r)
        if decision_ref == "O-9" and run.outcome != "passed_limited":
            raise ScopeInvalid("This run passed in full: no limited acceptance is needed." + physical.NOTHING)
        scope = _risk_scope(decision_ref, r, run)
        unsaved = [k for k, v in scope.items() if v is None]
        if unsaved:
            raise ScopeInvalid("Save the printer's model, serial number and firmware first: the decision is about one "
                               "printer." + physical.NOTHING, details={"missing": unsaved})
        if await _usable_risks(session, decision_ref, scope):
            raise RiskAlreadyRecorded(f"An unused {decision_ref} record already covers this." + physical.NOTHING)
        wanted = p6_rules.U10_ITEMS if decision_ref == "O-8" else p6_rules.LIMITABLE
        items = [i for i in run.checklist if i["item"] in wanted]
        discrepancy = {"text": decision["discrepancy"]}
        if decision_ref == "O-9":
            discrepancy["scope_missing"] = {i["item"]: i["scope_missing"] for i in items}
        risk = TagPrintOwnerRiskAcceptance(
            decision_ref=decision_ref, scope=scope, discrepancy=discrepancy,
            evidence={"test_run_id": run.id, "items": items}, rationale=_rationale(rationale, "rationale"),
            acknowledgement=_acknowledged(acknowledgement, decision["acknowledgement"], "acknowledgement"),
            approved_by_user_id=user.id, approver_snapshot=_identity(user, proof), approved_at=physical._now(),
            guard_generation=generation)
        session.add(risk)
        await session.flush()
        out = risk_out(risk)
        await record_audit(session, actor_user_id=user.id, action="tag_print_owner_risk.accept",
                           entity_type=ENTITY_RISK, entity_id=risk.id, before=None, after=physical._plain(out))
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


def risk_out(x: TagPrintOwnerRiskAcceptance) -> dict:
    return {"id": x.id, "decision_ref": x.decision_ref, "scope": x.scope, "discrepancy": x.discrepancy,
            "evidence": x.evidence, "rationale": x.rationale, "acknowledgement": x.acknowledgement,
            "approved_by_user_id": x.approved_by_user_id, "approver": x.approver_snapshot,
            "approved_at": x.approved_at, "guard_generation": x.guard_generation}


async def _revoke(session: AsyncSession, user: User, row, target: str, reason: str, generation: int, *, action: str,
                  entity: str, before: dict) -> dict:
    """Stages one revocation and its audit entry; the caller commits."""
    if row.id in await physical._ids(session, getattr(TagPrintPhysicalRevocation, target)):
        raise physical.AlreadyRevoked("This record is already revoked.")
    rev = TagPrintPhysicalRevocation(**{target: row.id}, reason=reason, revoked_by_user_id=user.id,
                                     revoked_at=physical._now(), guard_generation=generation)
    session.add(rev)
    await session.flush()
    out = {"revocation_id": rev.id, target: row.id, "reason": reason, "revoked_at": rev.revoked_at,
           "revoked_by": _identity(user)}
    await record_audit(session, actor_user_id=user.id, action=action, entity_type=entity, entity_id=row.id,
                       before=physical._plain(before), after=physical._plain(out))
    return out


async def revoke_risk(session: AsyncSession, user: User, risk_id: int, reason: str | None) -> dict:
    """Ends every acceptance that relies on the record."""
    reason = physical._reason(reason)
    try:
        generation = await physical.acquire_guard(session, bump=True)
        await physical.require_sole_admin(session, user)
        risk = await session.get(TagPrintOwnerRiskAcceptance, risk_id)
        if risk is None:
            raise NotFoundError(f"Owner risk record {risk_id} does not exist.")
        out = await _revoke(session, user, risk, "risk_acceptance_id", reason, generation,
                            action="tag_print_owner_risk.revoke", entity=ENTITY_RISK, before=risk_out(risk))
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


# ---------------------------------------------------------------------------------------------
# The acceptance (20.1, 20.5)
# ---------------------------------------------------------------------------------------------
def _missing_evidence(r: physical.Readiness, run: TagPrintPhysicalTestRun, evidence: dict) -> list[str]:
    lay, printer = r.cfg.physical.layout, r.cfg.physical.printer
    out = [f"{k} is not approved by the owner" for k in fingerprints.LAYOUT_KEYS
           if getattr(lay, k) is None or getattr(lay, k).approval != "owner_approved"]
    out += [f"{k} is not saved in the printer settings" for k in (
        "printer_model", "printer_serial", "printer_firmware", "media_detection", "print_method")
        if getattr(printer, k) is None]
    if run.printer_serial is None or run.printer_serial != printer.printer_serial:
        out.append("the test run does not name this printer's serial number")
    if run.scanner_serial is None:
        out.append("the test run does not name the scanner's serial number")
    return out + [f"evidence {k} is missing" for k in p6_rules.EVIDENCE_ITEMS if k not in evidence]


async def _check_risks(session: AsyncSession, r: physical.Readiness, run: TagPrintPhysicalTestRun, ids: list[int],
                       needed: list[str]) -> None:
    """Exactly the records this acceptance needs, each active, in scope and (O-9) unused."""
    left, missing = set(ids), []
    for ref in needed:
        usable = await _usable_risks(session, ref, _risk_scope(ref, r, run)) & left
        if usable:
            left.discard(min(usable))
        else:
            missing.append(ref)
    if missing or left or len(set(ids)) != len(ids):
        raise OwnerRiskRequired(
            "This acceptance needs exactly these owner decisions, recorded for this printer and test run: "
            + (", ".join(needed) or "none") + "." + physical.NOTHING,
            details={"needed": needed, "missing": missing, "not_usable": sorted(left)})


async def accept(session: AsyncSession, user: User, proof: OwnerProof | None, *, config_version: int, f2: str, test_run_id: int, evidence: dict,
                 manufacturer_clarification: dict | None, acknowledgement: str, layout_acknowledgement: str,
                 risk_acceptance_ids: list[int]) -> tuple[dict, bool]:
    """P6. Returns (acceptance, created); created is False when one is already active for this layout."""
    try:
        generation = await physical.acquire_guard(session, bump=True)
        r = await _current(session, config_version, f2)
        if r.acceptance is not None:
            out = acceptance_out(r.acceptance, "active", r.pilot)
            await session.rollback()                         # nothing to write: undo the generation bump
            return out, False
        run = await _passed_run(session, test_run_id, r)
        if manufacturer_clarification is not None:            # stands in for O-8, so it needs the same authority
            await physical.require_owner_authority(session, user, proof)
        missing = _missing_evidence(r, run, evidence)
        if missing:
            raise EvidenceIncomplete("The acceptance cannot be recorded: " + "; ".join(missing) + "."
                                     + physical.NOTHING, details={"missing": missing})
        scope = p6_rules.FULL if run.outcome == "passed_full" else p6_rules.LIMITED
        needed = ["O-8"] if manufacturer_clarification is None else []
        if scope == p6_rules.LIMITED:
            needed.append("O-9")
        await _check_risks(session, r, run, risk_acceptance_ids, needed)
        ack = _acknowledged(acknowledgement, p6_rules.ACKNOWLEDGEMENTS[scope], "acknowledgement")
        layout_ack = _acknowledged(layout_acknowledgement, p6_rules.ACKNOWLEDGEMENTS["layout"],
                                   "layout_acknowledgement")
        phys = r.cfg.physical
        rationale = {k: getattr(phys.layout, k).rationale for k in fingerprints.LAYOUT_KEYS}
        tested = {k: run.layout_snapshot[k]["rationale"] for k in fingerprints.LAYOUT_KEYS}
        a = TagPrintPhysicalAcceptance(
            confirmation_id=r.confirmation.id, lineage_id=r.confirmation.lineage_id, test_run_id=run.id,
            config_version=run.config_version, f1v=r.f1v, f2=r.f2, renderer_version=run.renderer_version,
            environment=run.environment, accepted_printer_settings=fingerprints.printer_values(phys),
            accepted_placement=fingerprints.placement(r.cfg.template),
            accepted_layout=fingerprints.layout_values(phys), accepted_config_version=r.config_version,
            accepted_rationale=rationale, tested_rationale=tested if tested != rationale else None, scope=scope,
            limitation={"limited_items": list(p6_rules.LIMITABLE), "reason": p6_rules.LIMITATION_REASON,
                        "pilot_labels": p6_rules.PILOT_LABELS} if scope == p6_rules.LIMITED else None,
            risk_acceptance_ids=sorted(risk_acceptance_ids),
            spec_discrepancies=[{
                "id": "U10", "operational": "operationally compatible on this unit",
                "manufacturer": "clarified by TVS-E" if manufacturer_clarification else
                                "manufacturer specification discrepancy unresolved; owner risk accepted (O-8)",
                "clarification": manufacturer_clarification, "test_run_id": run.id,
                "clarification_recorded_by": _identity(user, proof) if manufacturer_clarification else None}],
            evidence=evidence, acknowledgement=ack, layout_acknowledgement=layout_ack, accepted_by_user_id=user.id,
            accepted_at=physical._now(), guard_generation=generation)
        session.add(a)
        await session.flush()
        out = acceptance_out(a, "active", await physical.pilot_of(session, a))
        await record_audit(session, actor_user_id=user.id, action="tag_print_physical.accept",
                           entity_type=ENTITY_ACCEPTANCE, entity_id=a.id, before=None, after=physical._plain(out))
        await session.commit()
        return out, True
    except Exception:
        await session.rollback()
        raise


def acceptance_out(a: TagPrintPhysicalAcceptance, status: str, pilot: physical.Pilot | None) -> dict:
    """``status``: active, revoked, risk_revoked or not_current (another layout or confirmation is saved now)."""
    if pilot is not None:
        pilot = pilot.out() | ({"status": "ended", "remaining": 0}
                               if status in ("revoked", "risk_revoked") and not pilot.passed else {})
    return {"id": a.id, "status": status, "scope": a.scope, "limitation": a.limitation,
            "pilot": pilot, "confirmation_id": a.confirmation_id, "lineage_id": a.lineage_id,
            "test_run_id": a.test_run_id, "config_version": a.config_version,
            "accepted_config_version": a.accepted_config_version, "f2": a.f2, "renderer_version": a.renderer_version,
            "environment": a.environment, "printer_settings": a.accepted_printer_settings,
            "layout": a.accepted_layout, "rationale": a.accepted_rationale, "tested_rationale": a.tested_rationale,
            "risk_acceptance_ids": a.risk_acceptance_ids, "spec_discrepancies": a.spec_discrepancies,
            "evidence": a.evidence, "acknowledgement": a.acknowledgement,
            "layout_acknowledgement": a.layout_acknowledgement, "accepted_by_user_id": a.accepted_by_user_id,
            "accepted_at": a.accepted_at, "guard_generation": a.guard_generation}


async def _acceptance(session: AsyncSession, acceptance_id: int) -> TagPrintPhysicalAcceptance:
    a = await session.get(TagPrintPhysicalAcceptance, acceptance_id)
    if a is None:
        raise NotFoundError(f"P6 acceptance {acceptance_id} does not exist.")
    return a


async def _revoke_acceptance(session: AsyncSession, user: User, a: TagPrintPhysicalAcceptance, reason: str,
                             generation: int) -> dict:
    return await _revoke(session, user, a, "acceptance_id", reason, generation, action="tag_print_physical.revoke",
                         entity=ENTITY_ACCEPTANCE, before={"acceptance_id": a.id, "scope": a.scope, "f2": a.f2})


async def revoke_acceptance(session: AsyncSession, user: User, acceptance_id: int, reason: str | None) -> dict:
    """Stops real printing at once."""
    reason = physical._reason(reason)
    try:
        generation = await physical.acquire_guard(session, bump=True)
        out = await _revoke_acceptance(session, user, await _acceptance(session, acceptance_id), reason, generation)
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


# ---------------------------------------------------------------------------------------------
# The pilot inspection (20.5.1)
# ---------------------------------------------------------------------------------------------
async def _pilot_labels(session: AsyncSession, acceptance_id: int) -> dict[tuple[int, int], tuple[TagPrintLog, int]]:
    """(request id, item id) -> (printed label, configuration version), for every real label of the acceptance."""
    rows = (await session.execute(
        select(TagPrintLog, TagPrintRequestPhysical.config_version)
        .join(TagPrintRequestPhysical, TagPrintRequestPhysical.request_id == TagPrintLog.request_id)
        .where(TagPrintRequestPhysical.acceptance_id == acceptance_id).order_by(TagPrintLog.id))).all()
    return {(log.request_id, log.product_id): (log, version) for log, version in rows}


async def pilot_labels_out(session: AsyncSession, acceptance_id: int) -> dict:
    """What the inspection form needs, read-only. The server's predicted widths are not sent: the inspector
    measures first, and the server compares."""
    a = await _acceptance(session, acceptance_id)
    pilot, configs, out = await physical.pilot_of(session, a), {}, []
    for log, version in (await _pilot_labels(session, a.id)).values() if pilot else ():
        if version not in configs:
            configs[version] = catalog.parse((await service.get_version(session, version)).config)
        values = log.printed_values["values"]
        out.append({"request_id": log.request_id, "product_id": log.product_id, "tag_number": log.tag_number,
                    "values": values, "measure_widths": p6_rules.widest_fields(values, configs[version]),
                    "rupee": "₹" in values.get("mrp", "")})
    return {"acceptance_id": a.id, "pilot": pilot.out() if pilot else None, "labels": out}


async def _inspected(session: AsyncSession, results: list[dict], printed: dict) -> list[dict]:
    """The inspected labels with what the server derived; refused when a pass is not proven."""
    now, configs, stored, refused = physical._now(), {}, [], {}
    for x in results:
        log, version = printed[(x["request_id"], x["product_id"])]
        if version not in configs:
            configs[version] = catalog.parse((await service.get_version(session, version)).config)
        problems, derived = p6_rules.check_pilot_label(x, log.tag_number, log.printed_values["values"],
                                                       configs[version])
        if x["inspected_at"] > now + dt.timedelta(minutes=5):
            problems.append("The inspection date is in the future.")
        if problems:
            refused[log.tag_number] = problems
        stored.append({**x, "inspected_at": x["inspected_at"].astimezone(dt.timezone.utc).isoformat(),
                       "tag_number": log.tag_number, "derived": derived})
    if refused:
        raise PilotInspectionInvalid(
            "The inspection was not recorded: check " + ", ".join(refused) + ". Correct the measurements, or mark the "
            "label as failed and say why.", details={"labels": refused})
    return stored


async def record_verification(session: AsyncSession, user: User, proof: OwnerProof | None, acceptance_id: int, *, results: list[dict],
                              root_cause: str | None) -> dict:
    """The owner's record of the pilot. All 20 labels pass: the limit ends, the acceptance stays limited. Any label
    fails: the acceptance is revoked in the same transaction (a failure may be recorded before 20 are printed)."""
    try:
        generation = await physical.acquire_guard(session, bump=True)
        await physical.require_owner_authority(session, user, proof)
        a = await _acceptance(session, acceptance_id)
        pilot = await physical.pilot_of(session, a)
        if pilot is None:
            raise NotLimited("Only a limited acceptance has a pilot.")
        if a.id in await physical._ids(session, TagPrintPhysicalRevocation.acceptance_id):
            raise physical.AlreadyRevoked("This acceptance is already revoked.")
        if pilot.passed:
            raise PilotAlreadyRecorded("The inspection of this pilot is already recorded.")
        printed = await _pilot_labels(session, a.id)
        given = [(x["request_id"], x["product_id"]) for x in results]
        unexpected = [list(k) for k in given if k not in printed]
        if unexpected or len(set(given)) != len(given):
            raise PilotInspectionInvalid("Record each real label of this acceptance once." + physical.NOTHING,
                                         details={"unexpected": unexpected})
        stored = await _inspected(session, results, printed)
        failed = [x["tag_number"] for x in stored if x["result"] == "fail"]
        missing = [log.tag_number for k, (log, _) in printed.items() if k not in given]
        if not failed and pilot.unresolved:                  # a failure may be recorded at any time
            raise physical.PrintOutcomeUnresolved(physical.pilot_unresolved(pilot) + physical.NOTHING,
                                                  details={"request_ids": pilot.unresolved, "pilot": True})
        if not failed and (len(printed) < p6_rules.PILOT_LABELS or missing):
            raise PilotInspectionInvalid(
                f"The pilot passes only when all {p6_rules.PILOT_LABELS} labels are printed and inspected. Printed: "
                f"{len(printed)}; not inspected: {len(missing)}." + physical.NOTHING,
                details={"printed": len(printed), "not_inspected": missing})
        v = TagPrintPostAcceptanceVerification(
            acceptance_id=a.id, results=stored, outcome="failed" if failed else "passed",
            root_cause=_rationale(root_cause, "root_cause") if failed else None, recorded_by_user_id=user.id,
            recorder_snapshot=_identity(user, proof), recorded_at=physical._now(), guard_generation=generation)
        session.add(v)
        await session.flush()
        # 20.5.1: no label of a failed pilot is released, inspected or not.
        void = [{"request_id": log.request_id, "product_id": log.product_id, "tag_number": log.tag_number}
                for log, _ in printed.values()] if failed else []
        out = {**verification_out(v), "acceptance_revoked": bool(failed), "void_labels": void}
        await record_audit(session, actor_user_id=user.id, action="tag_print_physical.verification",
                           entity_type=ENTITY_VERIFICATION, entity_id=v.id, before=None, after=physical._plain(out))
        if failed:
            await _revoke_acceptance(session, user, a, ("Pilot failed: " + ", ".join(failed))[:500], generation)
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


def verification_out(v: TagPrintPostAcceptanceVerification) -> dict:
    return {"id": v.id, "acceptance_id": v.acceptance_id, "outcome": v.outcome, "results": v.results,
            "root_cause": v.root_cause, "recorded_by_user_id": v.recorded_by_user_id, "recorder": v.recorder_snapshot,
            "recorded_at": v.recorded_at, "guard_generation": v.guard_generation}


async def history_out(session: AsyncSession) -> dict:
    """The physical history, newest first: P0 and every P6 record, including ended ones."""
    current = await physical.evaluate(session)
    revoked = await physical._ids(session, TagPrintPhysicalRevocation.acceptance_id)
    revoked_risks = await physical._ids(session, TagPrintPhysicalRevocation.risk_acceptance_id)

    async def newest(model) -> list:
        return list((await session.execute(select(model).order_by(model.id.desc()))).scalars())

    def status(a: TagPrintPhysicalAcceptance) -> str:
        if a.id in revoked:
            return "revoked"
        if set(a.risk_acceptance_ids or []) & revoked_risks:
            return "risk_revoked"
        return "active" if current.acceptance is not None and current.acceptance.id == a.id else "not_current"

    runs = await newest(TagPrintPhysicalTestRun)
    spent = await _spent(session, runs)
    return {**await physical.history_out(session),
            "test_runs": [{**run_out(x, current), "spent": x.id in spent} for x in runs],
            "owner_risk_acceptances": [{**risk_out(x), "status": "revoked" if x.id in revoked_risks else "recorded"}
                                       for x in await newest(TagPrintOwnerRiskAcceptance)],
            "acceptances": [acceptance_out(x, status(x), await physical.pilot_of(session, x))
                            for x in await newest(TagPrintPhysicalAcceptance)],
            "verifications": [verification_out(x) for x in await newest(TagPrintPostAcceptanceVerification)]}
