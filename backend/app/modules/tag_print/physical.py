"""Physical readiness: the guard, P0 confirmation, the three-state print gate and the replay gate.

P0 V2 design sections 11.5 B2, 11.8, 13-17, with the owner's P5 clarifications (2026-12-17).

**States** (derived on every check from the saved configuration and the append-only records;
nothing is stored as a flag):

* ``BLOCKED`` - no schema-2 configuration with the required geometry, no active P0
  confirmation for its F1e, or the layout does not fit (missing or invalid layout choices,
  section 15.2 A). TEST ONLY and real printing are refused.
* ``TEST_ONLY_ALLOWED`` - active P0 and a valid current layout. TEST ONLY labels are allowed; real
  printing and reprinting are refused until P6 (only when ``tag_print_require_p6`` is on).
* ``REAL_PRINT_ALLOWED`` - by owner decision (2026-12-21) the same conditions as above are enough. With the
  setting ``tag_print_require_p6`` switched on, additionally an unrevoked P6 acceptance whose F2 equals the current F2
  in the same confirmation lineage, with every referenced risk record active. Under a LIMITED
  acceptance only the first 20 real labels (the pilot, 20.5.1) can be requested until the owner has
  recorded their inspection.

**Locking.** Every print request (each attempt) and every readiness-changing write takes the guard
row as the FIRST statement of its transaction (``acquire_guard``). Lock order: the guard, then the
purchases, then the items (P4's order, unchanged). Only readiness-changing writes bump
``state_generation``; prints and replays take the lock without changing anything. Validity never
reads the generation (see ``physical_models``).

**Client fingerprints are never proof.** The server loads the saved version and computes F1v, F1e
and F2 itself; a client F1e on a confirmation is only a concurrency token (409 on mismatch).
"""
import datetime as dt
import json
from dataclasses import dataclass, field

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.config import settings
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.tag_print import catalog, fingerprints, geometry, p6_rules, renderer, service
from app.modules.tag_print.catalog import TagPrintConfigV2
from app.modules.tag_print.geometry import Effective
from app.modules.tag_print.models import KIND_LABELS, TagPrintConfigVersion, TagPrintRequest
from app.modules.tag_print.outcome_models import TagPrintOutcome
from app.modules.tag_print.physical_models import (
    BASIS_MEASURED, BASIS_OWNER, KIND_INITIAL, KIND_REPLACEMENT, TagPrintHardwareLimitResolution,
    TagPrintOwnerRiskAcceptance, TagPrintPhysicalAcceptance, TagPrintPhysicalConfirmation, TagPrintPhysicalGuard,
    TagPrintPhysicalRevocation, TagPrintPostAcceptanceVerification, TagPrintRequestPhysical,
)
from app.modules.tag_print.physical_schema import PRINTER_MODEL
from app.rbac.models import Role, User

PERM_CONFIRM = "tag_print_physical:confirm"
PERM_ACCEPT = "tag_print_physical:accept"

BLOCKED, TEST_ONLY_ALLOWED, REAL_PRINT_ALLOWED = "BLOCKED", "TEST_ONLY_ALLOWED", "REAL_PRINT_ALLOWED"
ENTITY_CONFIRMATION = "tag_print_physical_confirmation"
ENV_HEADER = "X-Tag-Print-Env"
SUPPORTED_BRANDS = ("Google Chrome", "Microsoft Edge")          # O-4 (approved): current stable desktop
REASON_MIN, REASON_MAX = 10, 500

ACK_MEASURED = ("I have physically measured these dimensions and checked this geometry against the actual tag "
                "stock.")
ACK_OWNER_BASELINE = ("I approve the recorded baseline values for the current tag stock as the owner-approved working "
                      "baseline. Values marked estimated come from photo analysis; no new measurement was performed "
                      "for this confirmation. P6 printer calibration and acceptance are still required before real "
                      "inventory labels are printed.")
ACKNOWLEDGEMENTS = {BASIS_MEASURED: ACK_MEASURED, BASIS_OWNER: ACK_OWNER_BASELINE}


# ---------------------------------------------------------------------------------------------
# Errors (documented in the design; nothing is written when any of them is raised)
# ---------------------------------------------------------------------------------------------
class NotConfigured(ConflictError):
    code = "tag_print_not_configured"


class StaleConfigVersion(ConflictError):
    code = "config_version_stale"


class PhysicalUnconfirmed(ConflictError):
    code = "tag_print_physical_unconfirmed"


class PhysicalUnaccepted(ConflictError):
    code = "tag_print_physical_unaccepted"


class PilotVerificationPending(ConflictError):
    code = "pilot_verification_pending"


class PrintOutcomeUnresolved(ConflictError):
    code = "print_outcome_unresolved"


class LayoutInvalid(ConflictError):
    code = "tag_print_layout_invalid"


class RendererVersionRequired(ConflictError):
    code = "renderer_version_required"


class RendererVersionMismatch(ConflictError):
    code = "renderer_version_mismatch"


class EnvironmentUnsupported(ConflictError):
    code = "print_environment_unsupported"


class RequestLayoutStale(ConflictError):
    code = "print_request_layout_stale"


class FingerprintMismatch(ConflictError):
    code = "physical_fingerprint_mismatch"


class ConfirmationSuperseded(ConflictError):
    code = "confirmation_superseded"


class AlreadyRevoked(ConflictError):
    code = "already_revoked"


class MeasurementsIncomplete(ValidationError):
    code = "physical_measurements_incomplete"


class GeometryInconsistent(ValidationError):
    code = "physical_geometry_inconsistent"


class AcknowledgementRequired(ValidationError):
    code = "acknowledgement_required"


class EstimateRequiresOwnerBaseline(ValidationError):
    code = "estimate_requires_owner_baseline"


class EstimateNotOwnerApproved(ValidationError):
    code = "estimate_not_owner_approved"


class UnconfirmedMeasurement(ValidationError):
    code = "unconfirmed_measurement"


class BasisInvalid(ValidationError):
    code = "physical_basis_invalid"


class ReasonRequired(ValidationError):
    code = "reason_required"


class LabelContentRefused(ValidationError):
    code = "label_content_overflow"           # replaced per instance by the first failure's code


class OwnerAuthorityRequired(PermissionDeniedError):
    code = "owner_authority_required"


class OwnerAuthorityAmbiguous(PermissionDeniedError):
    code = "owner_authority_ambiguous"


class OwnerVerificationRequired(PermissionDeniedError):
    code = "owner_verification_required"


NOT_CONFIGURED = ("Tag printing is not set up yet: save the tag's physical measurements in the Tag Print "
                  "Configuration first. Nothing was recorded.")
STALE = ("The Tag Print Configuration was changed after this page was opened. Reload to print with the "
         "current configuration. Nothing was recorded.")
NOTHING = " Nothing was recorded."


# ---------------------------------------------------------------------------------------------
# Guard
# ---------------------------------------------------------------------------------------------
async def acquire_guard(session: AsyncSession, *, bump: bool) -> int:
    """MUST be the first statement of the transaction. ``bump=False`` takes the lock and changes
    nothing (prints, replays); ``bump=True`` also advances the physical-state generation (writes
    that can change readiness). Returns the generation in force for this transaction."""
    col = TagPrintPhysicalGuard.state_generation
    stmt = (update(TagPrintPhysicalGuard).where(TagPrintPhysicalGuard.id == 1)
            .values(state_generation=col + 1 if bump else col).returning(col)
            .execution_options(synchronize_session=False))
    return int((await session.execute(stmt)).scalar_one())


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def _plain(obj) -> dict:
    """JSON-safe copy for audit rows (datetimes as ISO 8601 strings)."""
    return json.loads(json.dumps(obj, default=lambda v: v.isoformat() if hasattr(v, "isoformat") else str(v)))


async def _ids(session: AsyncSession, column) -> set[int]:
    return set((await session.execute(select(column).where(column.is_not(None)))).scalars())


# ---------------------------------------------------------------------------------------------
# Effective printer limits (section 11.5 B2) and the limit basis (section 11.5 F)
# ---------------------------------------------------------------------------------------------
async def effective_limits(session: AsyncSession, printer) -> Effective:
    model, serial, firmware = printer.printer_model, printer.printer_serial, printer.printer_firmware
    if None in (model, serial, firmware) or model != PRINTER_MODEL:
        return Effective()                                   # no resolution applies
    rows = (await session.execute(select(TagPrintHardwareLimitResolution).where(
        TagPrintHardwareLimitResolution.printer_model == model,
        TagPrintHardwareLimitResolution.printer_serial == serial.strip()))).scalars().all()
    revoked = await _ids(session, TagPrintPhysicalRevocation.resolution_id)
    governing: dict[str, tuple[int, float, bool]] = {}
    for key in geometry.RELAXABLE:
        applying = [r for r in rows if r.limit_key == key and (
            r.firmware_scope_kind == "all_firmware" or firmware.strip() in [v.strip() for v in r.firmware_versions])]
        if applying:
            r = max(applying, key=lambda x: (x.statement_date, x.id))
            governing[key] = (r.id, float(r.resolved_value_mm), r.id in revoked)
    return Effective(governing)


def limit_basis(eff: Effective, phys) -> dict:
    g, out = phys.geometry, {}
    relied_on = {"roll_width_max_mm": geometry.val(g.liner_width_mm),
                 "print_width_max_mm": geometry.val(g.body_width_mm)}
    for key in geometry.RELAXABLE:
        gov, conservative = eff.governing.get(key), geometry.LIMITS[key].conservative_mm
        v = relied_on[key]
        if gov is not None and not gov[2] and ((v is not None and v > conservative) or gov[1] < conservative):
            out[key] = {"basis": "resolution", "id": gov[0], "value_mm": gov[1]}
        else:
            out[key] = {"basis": "conservative"}
    return out


# ---------------------------------------------------------------------------------------------
# Readiness (derived; evaluated after the guard by every gate decision)
# ---------------------------------------------------------------------------------------------
@dataclass
class Pilot:
    """The controlled pilot of a limited acceptance (20.5.1): how many of its real labels are used."""
    acceptance_id: int
    requested: int
    passed: bool
    unresolved: list[int] = field(default_factory=list)   # its requests whose outcome nobody has reported yet

    @property
    def remaining(self) -> int:
        return max(0, p6_rules.PILOT_LABELS - self.requested)

    @property
    def status(self) -> str:
        return "passed" if self.passed else "open" if self.remaining else "awaiting_inspection"

    def out(self) -> dict:
        return {"acceptance_id": self.acceptance_id, "limit": p6_rules.PILOT_LABELS, "requested": self.requested,
                "remaining": self.remaining, "status": self.status, "unresolved_requests": self.unresolved}


@dataclass
class Readiness:
    state: str = BLOCKED
    config_version: int = 0
    row: TagPrintConfigVersion | None = None
    cfg: TagPrintConfigV2 | None = None
    schema: int | None = None
    configured: bool = False
    not_configured_reason: str | None = None
    eff: Effective = field(default_factory=Effective)
    limit_basis: dict | None = None
    f1v: str | None = None
    f1e: str | None = None
    f2: str | None = None
    layout_sha256: str | None = None
    derived: geometry.Derived | None = None
    missing: list = field(default_factory=list)
    estimated: list = field(default_factory=list)
    unconfirmed: list = field(default_factory=list)
    layout_issues: list = field(default_factory=list)
    confirmation: TagPrintPhysicalConfirmation | None = None
    acceptance: TagPrintPhysicalAcceptance | None = None
    pilot: Pilot | None = None                    # only under a limited acceptance
    p6_required: bool = field(default_factory=lambda: settings.tag_print_require_p6)

    @property
    def real_print_allowed(self) -> bool:
        return self.state == REAL_PRINT_ALLOWED and (
            not self.p6_required or self.pilot is None or self.pilot.passed or (self.pilot.remaining > 0 and not self.pilot.unresolved))

    @property
    def blockers(self) -> list[dict]:
        out = []
        if not self.configured:
            out.append({"code": NotConfigured.code, "reason": self.not_configured_reason,
                        "message": NOT_CONFIGURED.replace(" Nothing was recorded.", "")})
            return out
        if self.confirmation is None:
            out.append({"code": PhysicalUnconfirmed.code,
                        "message": "The tag measurements have not been confirmed (P0) for the saved version."})
        out += [{**i, "code": LayoutInvalid.code, "issue": i["code"]} for i in self.layout_issues]
        if not self.p6_required:
            return out
        if self.acceptance is None:
            out.append({"code": PhysicalUnaccepted.code, "real_print_only": True,
                        "message": "Real inventory labels are refused until the physical printing acceptance (P6) "
                                   "matches the saved version."})
        elif self.pilot is not None and self.pilot.status == "awaiting_inspection":
            out.append({"code": PilotVerificationPending.code, "real_print_only": True,
                        "message": f"Limited acceptance: all {p6_rules.PILOT_LABELS} pilot labels are used. Real labels "
                                   "are refused until the owner has recorded their inspection."})
        if self.pilot is not None and not self.pilot.passed and self.pilot.unresolved:
            out.append({"code": PrintOutcomeUnresolved.code, "real_print_only": True,
                        "requests": self.pilot.unresolved, "message": pilot_unresolved(self.pilot)})
        return out


def pilot_unresolved(pilot: Pilot) -> str:
    return ("It is not known yet what came out for pilot request "
            + ", ".join(f"#{i}" for i in pilot.unresolved) + ". Report it before any other pilot label is printed.")


async def _active_confirmation(session: AsyncSession, f1e: str) -> TagPrintPhysicalConfirmation | None:
    """The unrevoked lineage head whose F1e equals ``f1e`` (R-1); a superseded or revoked row never counts."""
    rows = (await session.execute(select(TagPrintPhysicalConfirmation)
                                  .where(TagPrintPhysicalConfirmation.f1e == f1e)
                                  .order_by(TagPrintPhysicalConfirmation.id.desc()))).scalars().all()
    if not rows:
        return None
    replaced = await _ids(session, TagPrintPhysicalConfirmation.replaces_confirmation_id)
    revoked = await _ids(session, TagPrintPhysicalRevocation.confirmation_id)
    return next((c for c in rows if c.id not in replaced and c.id not in revoked), None)


async def _active_acceptance(session: AsyncSession, f2: str, lineage_id: int) -> TagPrintPhysicalAcceptance | None:
    """Only the NEWEST acceptance of this layout and lineage can be in force: ending it never brings an older one
    back."""
    a = (await session.execute(select(TagPrintPhysicalAcceptance).where(
        TagPrintPhysicalAcceptance.f2 == f2, TagPrintPhysicalAcceptance.lineage_id == lineage_id)
        .order_by(TagPrintPhysicalAcceptance.id.desc()).limit(1))).scalar_one_or_none()
    if a is None:
        return None
    revoked = await _ids(session, TagPrintPhysicalRevocation.acceptance_id)
    revoked_risks = await _ids(session, TagPrintPhysicalRevocation.risk_acceptance_id)
    existing_risks = set((await session.execute(select(TagPrintOwnerRiskAcceptance.id))).scalars())
    refs = set(a.risk_acceptance_ids or [])
    return a if a.id not in revoked and refs <= existing_risks and not refs & revoked_risks else None


async def pilot_of(session: AsyncSession, a: TagPrintPhysicalAcceptance) -> Pilot | None:
    """Counted from the append-only link rows on every check: a label stays used whatever became of it, and a
    replay adds no row."""
    if a.scope != p6_rules.LIMITED:
        return None
    requests = (await session.execute(
        select(TagPrintRequest.id, TagPrintRequest.label_count, TagPrintOutcome.request_id)
        .join(TagPrintRequestPhysical, TagPrintRequestPhysical.request_id == TagPrintRequest.id)
        .outerjoin(TagPrintOutcome, TagPrintOutcome.request_id == TagPrintRequest.id)
        .where(TagPrintRequestPhysical.acceptance_id == a.id, TagPrintRequest.kind == KIND_LABELS)
        .order_by(TagPrintRequest.id))).all()
    passed = (await session.execute(select(TagPrintPostAcceptanceVerification.id).where(
        TagPrintPostAcceptanceVerification.acceptance_id == a.id,
        TagPrintPostAcceptanceVerification.outcome == "passed").limit(1))).first() is not None
    return Pilot(acceptance_id=a.id, requested=sum(n for _, n, _ in requests), passed=passed,
                 unresolved=[i for i, _, reported in requests if reported is None])


def provenance(cfg: TagPrintConfigV2) -> tuple[list[str], list[str]]:
    """(estimated keys, unconfirmed keys) among the geometry measurements present."""
    ms = geometry.measurements(cfg.physical)
    return ([k for k, m in ms.items() if m.status == "estimated"],
            [k for k, m in ms.items() if m.status == "unconfirmed"])


async def evaluate(session: AsyncSession) -> Readiness:
    r = Readiness()
    row = await service.latest_row(session)
    if row is None:
        r.not_configured_reason = "no_configuration"
        return r
    r.row, r.config_version, r.schema = row, row.version, row.config_schema
    cfg = catalog.parse(row.config)
    if not catalog.is_v2(cfg):
        r.not_configured_reason = "schema_1"
        return r
    r.cfg = cfg
    r.eff = await effective_limits(session, cfg.physical.printer)
    r.estimated, r.unconfirmed = provenance(cfg)
    r.missing = geometry.missing_required(cfg.physical)
    if r.missing:
        r.not_configured_reason = "measurements_missing"
        return r
    r.configured = True
    r.limit_basis = limit_basis(r.eff, cfg.physical)
    r.f1v = fingerprints.f1v(cfg.physical, r.limit_basis)
    r.f1e = fingerprints.f1e(cfg.physical, r.f1v)
    r.f2 = fingerprints.f2(cfg.physical, cfg.template, r.f1v, renderer.LABEL_RENDERER_VERSION)
    r.layout_sha256 = fingerprints.layout_sha256(cfg.physical)
    r.derived = geometry.derive(cfg.physical)
    r.layout_issues = geometry.geometric_fit(cfg, r.eff)
    r.confirmation = await _active_confirmation(session, r.f1e)
    if r.confirmation is not None:
        r.acceptance = await _active_acceptance(session, r.f2, r.confirmation.lineage_id)
        if r.acceptance is not None:
            r.pilot = await pilot_of(session, r.acceptance)
    if r.confirmation is None or r.layout_issues:
        r.state = BLOCKED
    elif r.p6_required and r.acceptance is None:
        r.state = TEST_ONLY_ALLOWED
    else:
        r.state = REAL_PRINT_ALLOWED
    return r


# ---------------------------------------------------------------------------------------------
# Compatibility signals (untrusted; they catch accidental drift, not deliberate spoofing)
# ---------------------------------------------------------------------------------------------
def check_renderer(token: str | None) -> None:
    server = renderer.LABEL_RENDERER_VERSION
    if token is None or not token.strip():
        raise RendererVersionRequired(
            f"This page did not say which label renderer it uses ({renderer.HEADER} header). Reload the page."
            + NOTHING, details={"server_version": server, "action": "reload"})
    if token.strip() != str(server):
        raise RendererVersionMismatch(
            "This page uses an older label renderer. Reload the page before printing." + NOTHING,
            details={"server_version": server, "client_version": token.strip()[:20], "action": "reload"})


def check_environment(raw: str | None) -> dict:
    """O-4 (approved): current stable desktop Google Chrome or Microsoft Edge only."""
    msg = ("Tag printing is supported only in desktop Google Chrome or Microsoft Edge." + NOTHING)
    try:
        env = json.loads(raw) if raw else None
    except ValueError:
        env = None
    brands = [b.get("brand") for b in env.get("brands", []) if isinstance(b, dict)] if isinstance(env, dict) else []
    if not isinstance(env, dict) or env.get("mobile") is not False or not set(brands) & set(SUPPORTED_BRANDS):
        raise EnvironmentUnsupported(msg, details={"supported": list(SUPPORTED_BRANDS), "header": ENV_HEADER,
                                                   "reason": "missing" if not raw else "unsupported"})
    return env


# ---------------------------------------------------------------------------------------------
# The shared print gate (section 15.1) - called by every print path, after the guard
# ---------------------------------------------------------------------------------------------
async def gate(session: AsyncSession, *, config_version: int, real_labels: int, renderer_token: str | None,
               env: str | None) -> Readiness:
    """``real_labels``: how many real inventory labels the request prints (0 for TEST ONLY)."""
    check_renderer(renderer_token)                                                      # step 2
    r = await evaluate(session)
    if not r.configured:                                                                # step 3
        raise NotConfigured(NOT_CONFIGURED, details={"current_version": r.config_version,
                                                     "reason": r.not_configured_reason, "missing_fields": r.missing})
    if config_version != r.config_version:                                              # step 4
        raise StaleConfigVersion(STALE, details={"current_version": r.config_version})
    if r.confirmation is None:                                                          # step 5
        raise PhysicalUnconfirmed(
            "The tag measurements of the saved configuration have not been confirmed (P0). TEST ONLY and real "
            "labels are refused until they are." + NOTHING, details={"state": r.state, "current_version": r.config_version})
    p6 = bool(real_labels) and r.p6_required
    if p6 and r.acceptance is None:                                                     # step 6
        raise PhysicalUnaccepted(
            "Real inventory labels cannot be printed until the physical printing acceptance (P6) matches the saved "
            "configuration. TEST ONLY labels are allowed." + NOTHING,
            details={"state": r.state, "current_version": r.config_version})
    if p6 and r.pilot is not None and not r.pilot.passed and real_labels > r.pilot.remaining:
        left = r.pilot.remaining
        raise PilotVerificationPending(
            f"Limited acceptance: only the first {p6_rules.PILOT_LABELS} real labels can be printed until the owner has "
            f"recorded their inspection. {left} {'label remains' if left == 1 else 'labels remain'}, and this request "
            f"needs {real_labels}." + NOTHING, details=r.pilot.out())
    if p6 and r.pilot is not None and not r.pilot.passed and r.pilot.unresolved:
        raise PrintOutcomeUnresolved(pilot_unresolved(r.pilot) + NOTHING,
                                     details={"request_ids": r.pilot.unresolved, "pilot": True})
    check_environment(env)                                                              # step 7 (O-4)
    if r.layout_issues:                                                                 # step 8
        raise LayoutInvalid("The saved tag layout cannot be printed: " + " ".join(i["message"] for i in r.layout_issues)
                            + NOTHING, details={"issues": r.layout_issues})
    return r


def check_content(r: Readiness, labels: list[dict]) -> None:
    """Section 15.2 C (step 10): all or nothing for the batch."""
    failures = renderer.content_fit(r.cfg, r.derived, labels)
    if failures:
        err = LabelContentRefused(
            "Cannot print: " + str(len(failures)) + " field(s) cannot be printed as stored ("
            + ", ".join(sorted({f["code"] for f in failures})) + ")." + NOTHING,
            details={"failures": failures, "text_fit_validated": renderer.manifest_out()["text_fit_validated"]})
        err.code = failures[0]["code"]
        raise err


def link_row(request_id: int, r: Readiness, generation: int) -> TagPrintRequestPhysical:
    return TagPrintRequestPhysical(
        request_id=request_id, f1v=r.f1v, f1e=r.f1e, f2=r.f2, config_version=r.config_version,
        layout_sha256=r.layout_sha256, renderer_version=renderer.LABEL_RENDERER_VERSION,
        confirmation_id=r.confirmation.id, lineage_id=r.confirmation.lineage_id,
        # Only what the request relied on: no acceptance while P6 is not required.
        acceptance_id=r.acceptance.id if r.p6_required and r.acceptance is not None else None, environment_run_id=None,  # O-10
        guard_generation=generation)


# ---------------------------------------------------------------------------------------------
# Replay gate (section 16, D4): after key-reuse and permission checks; nothing is written
# ---------------------------------------------------------------------------------------------
async def replay_check(session: AsyncSession, rec: TagPrintRequest, renderer_token: str | None,
                       env: str | None) -> None:
    check_renderer(renderer_token)                                                      # a
    link = await session.get(TagPrintRequestPhysical, rec.id)
    stale = "This print request was recorded with a tag layout that is no longer current, so it cannot be sent again."
    if link is None:                                                                    # b
        raise RequestLayoutStale(stale + " It was recorded before physical confirmation existed. Start a new "
                                 "request." + NOTHING, details={"reason": "no_physical_fingerprint", "request_id": rec.id})
    if link.renderer_version != renderer.LABEL_RENDERER_VERSION:                        # c
        raise RequestLayoutStale(stale + NOTHING, details={"reason": "renderer_changed", "request_id": rec.id})
    r = await evaluate(session)
    if r.confirmation is None or r.confirmation.lineage_id != link.lineage_id:          # d
        raise PhysicalUnconfirmed("The tag measurements this request relied on are no longer confirmed. Nothing was "
                                  "sent again." + NOTHING, details={"request_id": rec.id, "state": r.state})
    if link.f2 != r.f2:                                                                 # e
        raise RequestLayoutStale(stale + NOTHING, details={"reason": "layout_changed", "request_id": rec.id})
    if rec.kind == KIND_LABELS:                                                         # f
        # The very acceptance it was printed under: a newer one never revives an older request, whose
        # labels would not count in the newer acceptance's pilot.
        # Without one (P6 not required then), it can be sent again only while P6 is still not required.
        if r.p6_required if link.acceptance_id is None else (r.acceptance is None or r.acceptance.id != link.acceptance_id):
            raise PhysicalUnaccepted("The physical printing acceptance this request relied on is no longer active. "
                                     "Nothing was sent again." + NOTHING, details={"request_id": rec.id})
    check_environment(env)                                                              # g


# ---------------------------------------------------------------------------------------------
# P0 confirmation and revocation
# ---------------------------------------------------------------------------------------------
def _reason(raw: str | None) -> str:
    text = (raw or "").strip()
    if not REASON_MIN <= len(text) <= REASON_MAX or not text.isprintable():
        msg = f"A reason of {REASON_MIN} to {REASON_MAX} printable characters is required."
        raise ReasonRequired(msg, details={"field_errors": {"reason": msg}})
    return text


async def _heads_for_f1v(session: AsyncSession, f1v: str) -> list[TagPrintPhysicalConfirmation]:
    rows = (await session.execute(select(TagPrintPhysicalConfirmation)
                                  .where(TagPrintPhysicalConfirmation.f1v == f1v))).scalars().all()
    replaced = await _ids(session, TagPrintPhysicalConfirmation.replaces_confirmation_id)
    revoked = await _ids(session, TagPrintPhysicalRevocation.confirmation_id)
    revoked_lineages = {c.lineage_id for c in rows if c.id in revoked}
    return [c for c in rows if c.id not in replaced and c.lineage_id not in revoked_lineages]


def confirmation_out(c: TagPrintPhysicalConfirmation, *, status: str | None = None) -> dict:
    return {"id": c.id, "lineage_id": c.lineage_id, "kind": c.kind, "replaces_confirmation_id": c.replaces_confirmation_id,
            "config_version": c.config_version, "f1v": c.f1v, "f1e": c.f1e, "basis": c.basis,
            "decision_ref": c.decision_ref, "estimated_keys": c.estimated_keys, "acknowledgement": c.acknowledgement,
            "entered_by_user_id": c.entered_by_user_id, "entered_at": c.entered_at,
            "confirmed_by_user_id": c.confirmed_by_user_id, "confirmed_at": c.confirmed_at, "notes": c.notes,
            "guard_generation": c.guard_generation, **({"status": status} if status else {})}


async def confirm(session: AsyncSession, user: User, *, config_version: int, f1e: str, basis: str,
                  decision_ref: str | None, acknowledgement: str, notes: str | None) -> tuple[dict, bool]:
    """P0. Returns (result, created). 200 (created False) when the current head already has this F1e."""
    actor = user.id
    try:
        generation = await acquire_guard(session, bump=True)
        r = await evaluate(session)
        if r.row is not None and r.schema == catalog.LEGACY_SCHEMA:
            raise catalog.ConfigSchemaOutdated("The saved configuration is schema 1, which can never be confirmed. "
                                               "Save it as schema 2 first.", details={"current_version": r.config_version})
        if r.row is None:
            raise NotConfigured(NOT_CONFIGURED, details={"current_version": 0, "reason": "no_configuration"})
        if config_version != r.config_version:
            raise StaleConfigVersion(STALE, details={"current_version": r.config_version})
        if r.unconfirmed:
            raise UnconfirmedMeasurement("Unconfirmed values can never be confirmed: measure them first.",
                                         details={"fields": r.unconfirmed})
        if r.missing:
            raise MeasurementsIncomplete("Required measurements are missing: " + ", ".join(r.missing) + ".",
                                         details={"fields": r.missing})
        if f1e != r.f1e:
            raise FingerprintMismatch("The measurements changed after this dialog was opened. Reload and review "
                                      "them again.", details={"current_f1e": r.f1e, "current_version": r.config_version})
        if basis not in ACKNOWLEDGEMENTS:
            raise BasisInvalid("The basis must be 'measured' or 'owner_baseline'.", details={"basis": basis})
        estimated = r.estimated
        if basis == BASIS_MEASURED:
            if estimated:
                raise EstimateRequiresOwnerBaseline(
                    "Some values are estimates: confirm them as the owner baseline (D8), or measure them.",
                    details={"fields": estimated})
            if decision_ref is not None:
                raise BasisInvalid("A measured confirmation has no decision reference.", details={"decision_ref": decision_ref})
        else:
            if decision_ref != "D8":
                raise BasisInvalid("The owner baseline needs the decision reference 'D8'.", details={"decision_ref": decision_ref})
            if not estimated:
                raise BasisInvalid("No value is estimated: confirm with the basis 'measured'.")
            ms = geometry.measurements(r.cfg.physical)
            not_approved = [k for k in estimated if not geometry.baseline_matches("D8", k, ms[k])]
            if not_approved:
                raise EstimateNotOwnerApproved(
                    "These estimates do not match the owner-approved D8 baseline: measure them, or obtain a new owner "
                    "decision: " + ", ".join(not_approved) + ".", details={"fields": not_approved})
        blockers = [b for b in geometry.p0_blockers(r.cfg.physical, r.eff) if b["code"] != MeasurementsIncomplete.code]
        if blockers:
            raise GeometryInconsistent("The geometry cannot be confirmed: " + " ".join(b["message"] for b in blockers),
                                       details={"blockers": blockers})
        if (acknowledgement or "").strip() != ACKNOWLEDGEMENTS[basis]:
            raise AcknowledgementRequired("The confirmation needs the exact acknowledgement.",
                                          details={"expected": ACKNOWLEDGEMENTS[basis]})
        notes = (notes or "").strip() or None
        if notes is not None and (len(notes) > 500 or not notes.isprintable()):
            raise ValidationError("Notes must be at most 500 printable characters.",
                                  details={"field_errors": {"notes": "At most 500 printable characters."}})

        heads = await _heads_for_f1v(session, r.f1v)
        head = heads[0] if heads else None
        if head is not None and head.f1e == r.f1e:
            out = {"confirmation": confirmation_out(head), "kind": head.kind, "lineage_id": head.lineage_id,
                   "p6_continues": r.acceptance is not None, "created": False}
            await session.rollback()                     # nothing to write: undo the generation bump
            return out, False
        new_id = int((await session.execute(select(func.coalesce(func.max(TagPrintPhysicalConfirmation.id), 0))))
                     .scalar_one()) + 1
        kind = KIND_REPLACEMENT if head is not None else KIND_INITIAL
        lineage = head.lineage_id if head is not None else new_id
        now = _now()
        c = TagPrintPhysicalConfirmation(
            id=new_id, lineage_id=lineage, kind=kind, replaces_confirmation_id=head.id if head is not None else None,
            config_version=r.config_version, config_schema=2, f1v=r.f1v, f1e=r.f1e,
            confirmed_values=r.cfg.physical.geometry.model_dump(mode="json"), limit_basis=r.limit_basis,
            basis=basis, decision_ref=decision_ref if basis == BASIS_OWNER else None,
            estimated_keys=estimated if basis == BASIS_OWNER else [], acknowledgement=ACKNOWLEDGEMENTS[basis],
            entered_by_user_id=r.row.saved_by_user_id, entered_at=r.row.saved_at, confirmed_by_user_id=actor,
            confirmed_at=now, notes=notes, guard_generation=generation)
        session.add(c)
        await session.flush()
        p6 = kind == KIND_REPLACEMENT and await _active_acceptance(session, r.f2, lineage) is not None
        await record_audit(session, actor_user_id=actor, action="tag_print_physical.confirm",
                           entity_type=ENTITY_CONFIRMATION, entity_id=c.id, before=None,
                           after=_plain({**confirmation_out(c), "confirmed_values": c.confirmed_values,
                                         "limit_basis": c.limit_basis, "p6_continues": p6}))
        out = {"confirmation": confirmation_out(c), "kind": kind, "lineage_id": lineage, "p6_continues": p6,
               "created": True}
        await session.commit()
        return out, True
    except Exception:
        await session.rollback()
        raise


async def revoke_confirmation(session: AsyncSession, user: User, confirmation_id: int, reason: str | None) -> dict:
    actor = user.id
    reason = _reason(reason)
    try:
        generation = await acquire_guard(session, bump=True)
        c = await session.get(TagPrintPhysicalConfirmation, confirmation_id)
        if c is None:
            raise NotFoundError(f"Confirmation {confirmation_id} does not exist.")
        if confirmation_id in await _ids(session, TagPrintPhysicalRevocation.confirmation_id):
            raise AlreadyRevoked("This confirmation is already revoked.")
        if confirmation_id in await _ids(session, TagPrintPhysicalConfirmation.replaces_confirmation_id):
            raise ConfirmationSuperseded("Only the newest confirmation of a lineage (its head) can be revoked.")
        rev = TagPrintPhysicalRevocation(confirmation_id=c.id, reason=reason, revoked_by_user_id=actor,
                                         revoked_at=_now(), guard_generation=generation)
        session.add(rev)
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="tag_print_physical.revoke",
                           entity_type=ENTITY_CONFIRMATION, entity_id=c.id, before=_plain(confirmation_out(c)),
                           after={"revocation_id": rev.id, "reason": reason, "lineage_id": c.lineage_id,
                                  "lineage_ended": True})
        out = {"revocation_id": rev.id, "confirmation_id": c.id, "lineage_id": c.lineage_id, "reason": reason,
               "revoked_at": rev.revoked_at, "revoked_by_user_id": actor}
        await session.commit()
        return out
    except Exception:
        await session.rollback()
        raise


# ---------------------------------------------------------------------------------------------
# Owner authority (F-8, owner clarification 4): O-8 / O-9 and pilot verification records
# ---------------------------------------------------------------------------------------------
async def active_admin_count(session: AsyncSession) -> int:
    return int((await session.execute(
        select(func.count()).select_from(User).join(Role, Role.id == User.role_id)
        .where(Role.is_superuser.is_(True), User.is_active.is_(True), User.is_deleted.is_(False)))).scalar_one())


async def require_sole_admin(session: AsyncSession, user: User) -> None:
    """The ONLY active Admin: necessary for an owner decision, never sufficient. Enough by itself only to
    withdraw a risk record, which can only stop printing."""
    if not user.is_superuser:
        raise OwnerAuthorityRequired("Only the shop owner (Admin) can record this decision.")
    n = await active_admin_count(session)
    if n != 1:
        raise OwnerAuthorityAmbiguous(
            f"{n} active Admin users exist, so the owner's identity is ambiguous. Owner-only decisions stay blocked "
            "until exactly one active Admin remains.", details={"active_admins": n})


async def require_owner_authority(session: AsyncSession, user: User, proof) -> None:
    """The owner in person: the only active Admin AND this request's ``owner.OwnerProof`` (the named owner
    typed the owner passphrase for it)."""
    await require_sole_admin(session, user)
    if proof is None or proof.user_id != user.id:
        raise OwnerVerificationRequired("The owner passphrase is required for this decision. Nothing was recorded.")


# ---------------------------------------------------------------------------------------------
# Read-only views
# ---------------------------------------------------------------------------------------------
async def readiness_out(session: AsyncSession, user: User) -> dict:
    from app.modules.tag_print import owner                                  # owner imports this module
    r = await evaluate(session)
    admins = await active_admin_count(session)
    return {
        "state": r.state, "config_version": r.config_version, "config_schema": r.schema,
        "configured": r.configured, "not_configured_reason": r.not_configured_reason,
        "f1v": r.f1v, "f1e": r.f1e, "f2": r.f2, "layout_sha256": r.layout_sha256,
        "renderer": renderer.manifest_out(), "renderer_version": renderer.LABEL_RENDERER_VERSION,
        "geometry_model": geometry.GEOMETRY_MODEL,
        "lineage_id": r.confirmation.lineage_id if r.confirmation else None,
        "limit_basis": r.limit_basis, "effective_limits": r.eff.out(),
        "environment_status": {"supported_browsers": list(SUPPORTED_BRANDS), "version_change_policy": "O-10 open"},
        "derived": r.derived.out() if r.derived else None,
        "missing_fields": r.missing, "estimated_fields": r.estimated, "unconfirmed_fields": r.unconfirmed,
        "blockers": r.blockers, "layout_issues": r.layout_issues,
        "confirmation": confirmation_out(r.confirmation) if r.confirmation else None,
        "acceptance": {"id": r.acceptance.id, "f2": r.acceptance.f2, "scope": r.acceptance.scope,
                       "accepted_at": r.acceptance.accepted_at} if r.acceptance else None,
        "test_only_allowed": r.state in (TEST_ONLY_ALLOWED, REAL_PRINT_ALLOWED),
        "real_print_allowed": r.real_print_allowed, "p6_required": r.p6_required,
        "pilot": r.pilot.out() if r.pilot and r.p6_required else None,
        "owner_authority": {"active_admins": admins, "unambiguous": admins == 1,
                            "identity_configured": owner.configured(), "you_are_owner": owner.is_owner(user)},
        "acknowledgements": ACKNOWLEDGEMENTS, "p6_acknowledgements": p6_rules.ACKNOWLEDGEMENTS,
        "owner_risk_decisions": p6_rules.OWNER_RISK_ACCEPTANCES,
    }


async def history_out(session: AsyncSession) -> dict:
    rows = (await session.execute(select(TagPrintPhysicalConfirmation)
                                  .order_by(TagPrintPhysicalConfirmation.id.desc()))).scalars().all()
    replaced = await _ids(session, TagPrintPhysicalConfirmation.replaces_confirmation_id)
    revs = (await session.execute(select(TagPrintPhysicalRevocation)
                                  .order_by(TagPrintPhysicalRevocation.id.desc()))).scalars().all()
    revoked = {v.confirmation_id for v in revs if v.confirmation_id}
    revoked_lineages = {c.lineage_id for c in rows if c.id in revoked}

    def status(c):
        if c.id in revoked:
            return "revoked"
        if c.id in replaced:
            return "superseded"
        return "lineage_revoked" if c.lineage_id in revoked_lineages else "head"

    return {"confirmations": [confirmation_out(c, status=status(c)) for c in rows],
            "revocations": [{"id": v.id, "confirmation_id": v.confirmation_id, "acceptance_id": v.acceptance_id,
                             "resolution_id": v.resolution_id, "risk_acceptance_id": v.risk_acceptance_id,
                             "reason": v.reason, "revoked_by_user_id": v.revoked_by_user_id,
                             "revoked_at": v.revoked_at} for v in revs],
            "resolutions": []}
