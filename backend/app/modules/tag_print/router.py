"""Tag Print Configuration settings API (Design v5, Tag Printing P3) and print requests (P4).

The settings endpoints need ``tag_print_settings:manage``; the saved versions can also be read
with ``tag_print_log:read``. Printing needs ``tag_print:print`` / ``tag_print:reprint`` (checked
for every label), the history ``tag_print_log:read``. Admin holds all. The Bill Print permission
``print_settings:manage`` grants nothing here.

* ``GET  /tag-print/config``                 current saved configuration (version 0 = defaults,
                                                never saved), the approved default template,
                                                the field catalogue, the warnings and the
                                                (provisional) physical limits
* ``PUT  /tag-print/config``                 Save Settings: ``{base_version, config}`` -> new version
* ``GET  /tag-print/config/defaults``        Restore Defaults preview: the approved template with
                                                the saved Shop Code and physical settings; NOT saved
* ``POST /tag-print/config/positions``       the numbered positions an unsaved configuration would have
* ``GET  /tag-print/config/versions``        saved versions, newest first
* ``GET  /tag-print/config/versions/{v}``    one saved version, exactly as stored

P4 (every write needs an ``Idempotency-Key`` header: a new key per deliberate action, the same
key only to retry it; 201 = accepted now, 200 = replay of the stored result, ``replayed: true``):

* ``GET  /tag-print/layout``                 the current saved layout for the print page
* ``GET  /tag-print/candidates``             advisory: printable or not, print or reprint
* ``POST /tag-print/requests``               print and/or reprint inventory labels
* ``POST /tag-print/requests/test``          one TEST ONLY label (no inventory item)
* ``GET  /tag-print/requests/status``        whether the caller's request with this key was recorded
* ``GET  /tag-print/requests/unresolved``    every request whose outcome is not known, of every user
* ``POST /tag-print/requests/{id}/handover`` recorded before the print dialog opens: once per request, ever
* ``POST /tag-print/requests/{id}/resume``   the labels of the caller's request that never opened the dialog
* ``POST /tag-print/requests/{id}/outcome``  what came out, label by label: one final record. In a pilot, a label
                                                that did not come out ends the acceptance
* ``GET  /tag-print/requests``, ``/{id}``     accepted requests (history)
* ``GET  /tag-print/log``                    one row per inventory label requested (history)

P4a (read-only; needs BOTH ``tag_print_settings:manage`` and ``inventory:read``):

* ``GET  /tag-print/preview``                one item's label data (``product_id`` or ``tag_number``),
                                                the same mapping as printing; records nothing

P5 physical readiness gate (P0 V2 design sections 14.3 and 15; increment 1):

* ``GET  /tag-print/physical/readiness``     BLOCKED / TEST_ONLY_ALLOWED / REAL_PRINT_ALLOWED, the
                                                server fingerprints, blockers and effective limits
                                                (manage, print, reprint or log:read)
* ``POST /tag-print/physical/confirmations`` P0 confirmation (``tag_print_physical:confirm``)
* ``POST /tag-print/physical/confirmations/{id}/revoke``  ends the lineage (same permission)
* ``POST /tag-print/physical/test-runs``     record a P6 test run (``tag_print_physical:accept``); the
                                                server derives the layout and the outcome. A run
                                                never allows real printing
* ``POST /tag-print/physical/owner-risk-acceptances`` and ``/{id}/revoke``  O-8 / O-9: the owner only
* ``POST /tag-print/physical/acceptances``   the P6 acceptance: the only record that allows real printing
                                                (``tag_print_physical:accept``); 200 if already active
* ``POST /tag-print/physical/acceptances/{id}/revoke``        stops real printing (same permission)
* ``POST /tag-print/physical/acceptances/{id}/verification``  the 20-label pilot inspection: the owner only
* ``GET  /tag-print/physical/history``       every P0 and P6 record (manage or log:read)

"The owner" means the named owner with the owner passphrase in ``X-Tag-Owner-Passphrase`` (``owner.py``); saving
a layout choice as ``owner_approved`` needs it too. Being an Admin is not enough.

``POST /requests``, ``/requests/test`` (and their replays), ``/handover`` and ``/resume`` also need the untrusted
compatibility headers ``X-Tag-Renderer-Version`` and ``X-Tag-Print-Env``; the request body and its
fingerprint are unchanged.
"""
import datetime as dt

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_user, require_permission
from app.common.list_query import MAX_PAGE_SIZE
from app.core.database import get_session
from app.core.exceptions import NotFoundError, PermissionDeniedError
from app.modules.tag_print import catalog, geometry, outcomes, p6, p6_rules, physical, printing, renderer, service, slots
from app.modules.tag_print.owner import OwnerProof, owner_proof
from app.rbac.models import User

router = APIRouter(prefix="/tag-print", tags=["tag-print"])

CAN_MANAGE = require_permission("tag_print_settings:manage")
CAN_READ_VERSIONS = require_permission("tag_print_settings:manage", printing.PERM_LOG)
CAN_PRINT_OR_REPRINT = require_permission(printing.PERM_PRINT, printing.PERM_REPRINT)
CAN_PRINT = require_permission(printing.PERM_PRINT)
CAN_READ_LOG = require_permission(printing.PERM_LOG)
CAN_READ_READINESS = require_permission("tag_print_settings:manage", printing.PERM_PRINT, printing.PERM_REPRINT,
                                        printing.PERM_LOG)
CAN_READ_PHYSICAL_HISTORY = require_permission("tag_print_settings:manage", printing.PERM_LOG)
CAN_CONFIRM = require_permission(physical.PERM_CONFIRM)
CAN_ACCEPT = require_permission(physical.PERM_ACCEPT)


def require_all_permissions(*required: str):
    """Like ``require_permission`` but EVERY code is needed (``*`` passes): the item preview shows
    inventory data, so managing the configuration alone is not enough."""

    async def checker(user: User = Depends(get_current_user)) -> User:
        codes = user.effective_permission_codes
        missing = [code for code in required if "*" not in codes and code not in codes]
        if missing:
            raise PermissionDeniedError("You do not have permission to perform this action.",
                                        details={"missing_permissions": missing})
        return user

    return checker


CAN_PREVIEW = require_all_permissions("tag_print_settings:manage", "inventory:read")


class CatalogFieldOut(BaseModel):
    key: str
    label: str
    kind: str
    default_enabled: bool
    default_caption: str
    has_source: bool
    source: str


class WarningOut(BaseModel):
    code: str
    message: str
    fields: list[str] = []


class TagPrintConfigOut(BaseModel):
    version: int
    saved_at: dt.datetime | None
    saved_by_user_id: int | None
    saved_by_name: str | None
    config_sha256: str | None
    config: dict
    defaults: dict
    catalog: list[CatalogFieldOut]
    warnings: list[WarningOut]
    limits: dict                      # printer limits in force (schema 2)
    config_schema: int = catalog.CONFIG_SCHEMA          # schema of ``config`` (always 2: a draft for a V1 row)
    upgraded_from_schema: int | None = None             # 1 when the latest SAVED version is schema 1
    legacy_physical_v1: dict | None = None              # that row's V1 physical block (read-only reference)
    positions: dict | None = None                       # numbered positions of the saved safe regions (slots.py)


class TagPrintConfigIn(BaseModel):
    base_version: int = Field(ge=0)
    config: dict


class PositionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: dict


class RestoredDefaultsOut(BaseModel):
    base_version: int
    persisted: bool = False
    restored: list[str] = ["template"]
    kept: list[str] = ["shop", "physical"]
    config: dict
    warnings: list[WarningOut]


class VersionSummaryOut(BaseModel):
    version: int
    base_version: int
    saved_at: dt.datetime
    saved_by_user_id: int
    saved_by_name: str | None
    config_sha256: str


class VersionPageOut(BaseModel):
    items: list[VersionSummaryOut]
    total: int
    page: int
    page_size: int


class VersionOut(VersionSummaryOut):
    config_schema: int
    config: dict


async def _warnings(session: AsyncSession, cfg) -> tuple[list[WarningOut], dict]:
    eff = await physical.effective_limits(session, cfg.physical.printer)
    _, physical_warnings = geometry.save_check(cfg.physical, eff, cfg.template)
    return ([WarningOut(**w) for w in catalog.warnings(cfg)] + [WarningOut(**w) for w in physical_warnings],
            geometry.limits_out(eff))


async def _out(session: AsyncSession) -> TagPrintConfigOut:
    cur = await service.current(session)
    row = cur.row
    names = await service.user_names(session, {row.saved_by_user_id} if row else set())
    warnings, limits = await _warnings(session, cur.config)
    return TagPrintConfigOut(
        version=cur.version, saved_at=row.saved_at if row else None,
        saved_by_user_id=row.saved_by_user_id if row else None,
        saved_by_name=names.get(row.saved_by_user_id) if row else None,
        config_sha256=row.config_sha256 if row else None,
        config=row.config if row is not None and cur.upgraded_from_schema is None else catalog.dump(cur.config),
        defaults={"template": catalog.default_template(), "slots": slots.DEFAULT_SLOTS},
        positions=slots.out(geometry.derive(cur.config.physical)),
        catalog=[CatalogFieldOut(**c) for c in catalog.catalog_out()],
        warnings=warnings, limits=limits, upgraded_from_schema=cur.upgraded_from_schema,
        legacy_physical_v1=cur.legacy_physical_v1)


def _summary(row, names: dict[int, str]) -> dict:
    return {"version": row.version, "base_version": row.base_version, "saved_at": row.saved_at,
            "saved_by_user_id": row.saved_by_user_id, "saved_by_name": names.get(row.saved_by_user_id),
            "config_sha256": row.config_sha256}


@router.get("/config", response_model=TagPrintConfigOut)
async def get_config(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    return await _out(session)


@router.put("/config", response_model=TagPrintConfigOut)
async def save_config(body: TagPrintConfigIn, session: AsyncSession = Depends(get_session),
                      user: User = Depends(CAN_MANAGE), proof: OwnerProof | None = Depends(owner_proof)):
    await service.save(session, body.config, base_version=body.base_version, actor=user.id, proof=proof)
    return await _out(session)


@router.post("/config/positions")
async def draft_positions(body: PositionsIn, _: User = Depends(CAN_MANAGE)):
    """Saves nothing: lets the margins form move the fields with their positions before saving."""
    return slots.out(geometry.derive(catalog.validate(body.config).physical))


@router.get("/config/defaults", response_model=RestoredDefaultsOut)
async def restore_defaults_preview(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_MANAGE)):
    cur = await service.current(session)
    restored = service.restored_defaults(cur)
    warnings, _ = await _warnings(session, restored)
    return RestoredDefaultsOut(base_version=cur.version, config=catalog.dump(restored), warnings=warnings)


@router.get("/config/versions", response_model=VersionPageOut)
async def list_versions(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=MAX_PAGE_SIZE),
                        session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ_VERSIONS)):
    rows, total = await service.list_versions(session, page, page_size)
    names = await service.user_names(session, {r.saved_by_user_id for r in rows})
    return VersionPageOut(items=[VersionSummaryOut(**_summary(r, names)) for r in rows],
                          total=total, page=page, page_size=page_size)


@router.get("/config/versions/{version}", response_model=VersionOut)
async def get_version(version: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(CAN_READ_VERSIONS)):
    row = await service.get_version(session, version)
    names = await service.user_names(session, {row.saved_by_user_id})
    return VersionOut(**_summary(row, names), config_schema=row.config_schema, config=row.config)


# =============================================================================================
# P4: print requests and history
# =============================================================================================
class LayoutOut(BaseModel):
    version: int
    saved_at: dt.datetime
    config_sha256: str
    shop: dict
    template: dict
    physical: dict
    config_schema: int | None = None
    renderer_version: int | None = None
    readiness_state: str | None = None
    derived: dict | None = None


class CandidateOut(BaseModel):
    product_id: int
    tag_number: str | None
    printable: bool
    reason: str | None
    would_be: Literal["print", "reprint"]
    last_requested_at: dt.datetime | None


class CandidatesOut(BaseModel):
    config_version: int
    items: list[CandidateOut]


class LabelOut(BaseModel):
    position: int
    product_id: int | None              # None only for the test label
    tag_number: str                     # the item's stored Tag Number (QR payload); TEST ONLY for a test
    action: Literal["print", "reprint", "test"]
    values: dict[str, str]              # switched-on fields that print, in catalogue order
    suppressed: dict[str, str]          # switched-on fields that print nothing, with the reason


class PrintRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: int
    product_ids: list[int]
    reason: str | None = None


class TestRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: int


class PrintRequestOut(BaseModel):
    request_id: int
    replayed: bool
    kind: Literal["labels", "test"]
    requested_at: dt.datetime
    user_id: int
    config_version: int
    config_sha256: str
    reason: str | None
    test_only: bool
    marking: str | None = None
    layout: dict
    labels: list[LabelOut]
    renderer_version: int | None = None     # P5: the server's renderer version (requests recorded before P5: none)
    pilot: bool = False                     # P6 pilot labels: hold for inspection, do not attach or release


class RequestSummaryOut(BaseModel):
    request_id: int
    kind: str
    requested_at: dt.datetime
    user_id: int
    user_name: str | None
    config_version: int
    reason: str | None
    label_count: int
    print_count: int
    reprint_count: int


class RequestPageOut(BaseModel):
    items: list[RequestSummaryOut]
    total: int
    page: int
    page_size: int


class RequestLabelOut(LabelOut):
    current_status: str | None          # the item's stock status today (information only)


class RequestDetailOut(BaseModel):
    request_id: int
    kind: str
    requested_at: dt.datetime
    user_id: int
    user_name: str | None
    config_version: int
    config_sha256: str
    reason: str | None
    label_count: int
    test_only: bool
    layout: dict
    labels: list[RequestLabelOut]
    state: Literal["not_opened", "awaiting_outcome", "closed"]
    handed_over_at: dt.datetime | None
    outcome: dict | None


class HandoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page_token: str = Field(max_length=64)


class LabelResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: int
    result: Literal["printed", "not_printed", "unknown"]


class OutcomeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: list[LabelResultIn] = Field(min_length=1, max_length=200)
    reason: str | None = Field(default=None, max_length=1000)


class LogRowOut(BaseModel):
    log_id: int
    request_id: int
    requested_at: dt.datetime
    user_id: int
    user_name: str | None
    action: Literal["print", "reprint"]
    position: int
    product_id: int
    tag_number: str
    config_version: int
    reason: str | None
    values: dict[str, str]
    suppressed: dict[str, str]
    current_status: str | None


class PreviewFieldOut(BaseModel):
    value: str | None                   # what this field would print for the item (formatted)
    reason: str | None                  # why it prints nothing (None when it has a value)


class PreviewLabelOut(BaseModel):
    values: dict[str, str]              # exactly what a print request would return now for this item
    suppressed: dict[str, str]


class PreviewOut(BaseModel):
    product_id: int
    tag_number: str | None
    status: str | None                  # stock status today (in_stock, sold, voided, reversed, deleted)
    printable: bool                     # could be printed now (the server decides again on a request)
    reason: str | None                  # why not, when not printable
    config_version: int                 # the saved configuration used (0 = the approved defaults)
    fields: dict[str, PreviewFieldOut]  # EVERY catalogue field, switched on or not, catalogue order
    label: PreviewLabelOut              # the saved template applied: switched-on fields only


class LogPageOut(BaseModel):
    items: list[LogRowOut]
    total: int
    page: int
    page_size: int


def _signals(renderer_version: str | None, env: str | None) -> printing.Signals:
    return printing.Signals(renderer=renderer_version, env=env)


def _accepted(response: Response, result: dict, replayed: bool) -> dict:
    if replayed:
        response.status_code = 200
        response.headers["Idempotent-Replayed"] = "true"
    return result


@router.get("/layout", response_model=LayoutOut)
async def get_layout(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await printing.layout(session)


@router.get("/candidates", response_model=CandidatesOut)
async def get_candidates(product_ids: list[int] = Query(default=[]), tag_number: str | None = None,
                         session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await printing.candidates(session, product_ids, tag_number)


@router.post("/requests", response_model=PrintRequestOut, status_code=201)
async def post_request(body: PrintRequestIn, response: Response,
                       idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                       renderer_version: str | None = Header(default=None, alias=renderer.HEADER),
                       print_env: str | None = Header(default=None, alias=physical.ENV_HEADER),
                       session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT_OR_REPRINT)):
    """Print and/or reprint inventory labels. The server classifies every label from the accepted
    history and checks the matching permission for each; the whole request is refused otherwise."""
    result, replayed = await printing.request_labels(
        session, user, idempotency_key, config_version=body.config_version, product_ids=body.product_ids,
        reason=body.reason, sig=_signals(renderer_version, print_env))
    return _accepted(response, result, replayed)


@router.post("/requests/test", response_model=PrintRequestOut, status_code=201)
async def post_test_request(body: TestRequestIn, response: Response,
                            idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                            renderer_version: str | None = Header(default=None, alias=renderer.HEADER),
                            print_env: str | None = Header(default=None, alias=physical.ENV_HEADER),
                            session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT)):
    """One TEST ONLY label with the saved configuration; no inventory item, no label history row."""
    result, replayed = await printing.request_test(session, user, idempotency_key,
                                                   config_version=body.config_version,
                                                   sig=_signals(renderer_version, print_env))
    return _accepted(response, result, replayed)


@router.get("/requests", response_model=RequestPageOut)
async def list_requests(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                        kind: Literal["labels", "test"] | None = None, user_id: int | None = None,
                        date_from: dt.date | None = None, date_to: dt.date | None = None,
                        session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ_LOG)):
    items, total = await printing.list_requests(session, page=page, page_size=page_size, kind=kind,
                                                user_id=user_id, date_from=date_from, date_to=date_to)
    return RequestPageOut(items=items, total=total, page=page, page_size=page_size)


@router.get("/requests/status")
async def get_request_status(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
                             session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await printing.request_status(session, user, idempotency_key)


@router.get("/requests/unresolved")
async def get_unresolved(session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await outcomes.unresolved_out(session, user)


@router.post("/requests/{request_id}/handover")
async def post_handover(request_id: int, body: HandoverIn,
                        renderer_version: str | None = Header(default=None, alias=renderer.HEADER),
                        print_env: str | None = Header(default=None, alias=physical.ENV_HEADER),
                        session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await printing.handover(session, user, request_id, body.page_token, _signals(renderer_version, print_env))


@router.post("/requests/{request_id}/resume", response_model=PrintRequestOut)
async def post_resume(request_id: int, renderer_version: str | None = Header(default=None, alias=renderer.HEADER),
                      print_env: str | None = Header(default=None, alias=physical.ENV_HEADER),
                      session: AsyncSession = Depends(get_session), user: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await printing.resume(session, user, request_id, _signals(renderer_version, print_env))


@router.post("/requests/{request_id}/outcome", status_code=201)
async def post_outcome(request_id: int, body: OutcomeIn, session: AsyncSession = Depends(get_session),
                       user: User = Depends(CAN_PRINT_OR_REPRINT)):
    return await outcomes.report(session, user, request_id, results=[r.model_dump() for r in body.results],
                                 reason=body.reason)


@router.get("/requests/{request_id}", response_model=RequestDetailOut)
async def get_request(request_id: int, session: AsyncSession = Depends(get_session),
                      _: User = Depends(CAN_READ_LOG)):
    return await printing.get_request(session, request_id)


@router.get("/log", response_model=LogPageOut)
async def list_log(page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=MAX_PAGE_SIZE),
                   tag_number: str | None = None, product_id: int | None = None, user_id: int | None = None,
                   action: Literal["print", "reprint"] | None = None,
                   date_from: dt.date | None = None, date_to: dt.date | None = None,
                   session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ_LOG)):
    items, total = await printing.list_log(session, page=page, page_size=page_size, tag_number=tag_number,
                                           product_id=product_id, user_id=user_id, action=action,
                                           date_from=date_from, date_to=date_to)
    return LogPageOut(items=items, total=total, page=page, page_size=page_size)


@router.get("/preview", response_model=PreviewOut)
async def get_preview(product_id: int | None = Query(default=None, ge=1), tag_number: str | None = None,
                      session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PREVIEW)):
    """Read-only label data of one inventory item for the configuration preview (P4a). Writes nothing."""
    return await printing.preview(session, product_id, tag_number)


# =============================================================================================
# P5: the shared Tag Print Preview (read-only) and the bundled label fonts
# =============================================================================================
@router.get("/print-preview")
async def get_print_preview(product_ids: list[int] = Query(default=[]), session: AsyncSession = Depends(get_session),
                            _: User = Depends(CAN_PRINT_OR_REPRINT)):
    """The saved configuration version, the advisory classification of every selected item and ONE
    representative label (the first printable item, selection order). Writes nothing; printing
    is a separate ``POST /requests`` that checks every label again."""
    return await printing.prepare_labels(session, product_ids)


@router.get("/print-preview/test")
async def get_print_preview_test(session: AsyncSession = Depends(get_session), _: User = Depends(CAN_PRINT)):
    """The TEST ONLY label of the saved version, for the preview. Writes nothing."""
    return await printing.prepare_test(session)


@router.get("/fonts/{file}")
async def get_font(file: str, _: User = Depends(CAN_READ_READINESS)):
    """The exact bytes of a bundled label font (``renderer.BUNDLED_FONTS``) that loaded and passed its
    checks. The client verifies ``X-Content-SHA256`` against the manifest before using it."""
    entry = next((f for f in renderer.MANIFEST["fonts"] if f.get("file") == file and "sha256" in f), None)
    if entry is None:
        raise NotFoundError(f"No bundled label font named {file!r}.")
    data = (renderer.FONT_DIR / entry["file"]).read_bytes()
    return Response(content=data, media_type="font/ttf",
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-SHA256": entry["sha256"]})


# =============================================================================================
# P5: physical readiness (P0 confirmation and the P6 records)
# =============================================================================================
class ConfirmationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: int = Field(ge=0)
    f1e: str = Field(min_length=64, max_length=64)       # concurrency token only: the server recomputes F1e
    basis: Literal["measured", "owner_baseline"]
    decision_ref: Literal["D8"] | None = None
    acknowledgement: str = Field(max_length=1000)
    notes: str | None = Field(default=None, max_length=500)


class RevokeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=1000)


@router.get("/physical/readiness")
async def get_readiness(session: AsyncSession = Depends(get_session), user: User = Depends(CAN_READ_READINESS)):
    """Advisory: the state the gate would decide now. Every print request decides again under the guard."""
    return await physical.readiness_out(session, user)


@router.post("/physical/confirmations", status_code=201)
async def post_confirmation(body: ConfirmationIn, response: Response, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CAN_CONFIRM)):
    result, created = await physical.confirm(
        session, user, config_version=body.config_version, f1e=body.f1e, basis=body.basis,
        decision_ref=body.decision_ref, acknowledgement=body.acknowledgement, notes=body.notes)
    if not created:
        response.status_code = 200
    return result


@router.post("/physical/confirmations/{confirmation_id}/revoke", status_code=201)
async def revoke_confirmation(confirmation_id: int, body: RevokeIn, session: AsyncSession = Depends(get_session),
                              user: User = Depends(CAN_CONFIRM)):
    return await physical.revoke_confirmation(session, user, confirmation_id, body.reason)


# One line of text without control characters; a blank one is refused (leave an optional field out instead).
Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500, pattern=r"^[^\x00-\x1f\x7f]+$")]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00-\x1f\x7f]+$")]


class RunItemIn(BaseModel):
    """One test of the checklist. ``measurements`` are checked by ``p6_rules`` for the item."""
    model_config = ConfigDict(extra="forbid")
    item: Literal[p6_rules.FULL_ITEMS]
    result: Literal["FULL_PASS", "PARTIAL", "NOT_RUN", "BLOCKED", "FAIL", "NOT_APPLICABLE"]
    scope_performed: Line | None = None
    scope_missing: Line | None = None
    blocked_by: Line | None = None
    na_reason: Line | None = None
    measurements: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[Line] = Field(default_factory=list, max_length=50)
    tested_by: Short | None = None
    tested_at: AwareDatetime | None = None
    note: Line | None = None


class RunEnvironmentIn(BaseModel):
    """What was used to print (section 20.4). The browser cannot read the driver: those are the operator's."""
    model_config = ConfigDict(extra="forbid")
    browser: Literal[physical.SUPPORTED_BRANDS]
    browser_version: Annotated[str, StringConstraints(pattern=r"^\d{1,5}(\.\d{1,6}){3}$")]      # the full version
    os_name: Short
    os_build: Short
    driver_name: Short
    driver_version: Short | None = None
    printer_port: Short | None = None
    stock_name: Short | None = None
    media_type: Short | None = None
    print_method: Short | None = None
    darkness: Short | None = None
    speed: Short | None = None
    dialog_settings: Line | None = None


class TestRunIn(BaseModel):
    __test__ = False
    model_config = ConfigDict(extra="forbid")
    kind: Literal["full", "spot_check"]
    config_version: int = Field(ge=1)                    # concurrency tokens: the server derives both from the
    f2: str = Field(min_length=64, max_length=64)        # run's TEST ONLY requests
    printer_serial: Short | None = None
    scanner_serial: Short | None = None
    environment: RunEnvironmentIn
    checklist: list[RunItemIn] = Field(min_length=1, max_length=len(p6_rules.FULL_ITEMS))
    test_request_ids: list[Annotated[int, Field(ge=1, strict=True)]] = Field(min_length=1, max_length=200)


@router.post("/physical/test-runs", status_code=201)
async def post_test_run(body: TestRunIn, session: AsyncSession = Depends(get_session), user: User = Depends(CAN_ACCEPT)):
    return await p6.record_test_run(
        session, user, kind=body.kind, config_version=body.config_version, f2=body.f2,
        printer_serial=body.printer_serial, scanner_serial=body.scanner_serial,
        environment=body.environment.model_dump(), checklist=[i.model_dump() for i in body.checklist],
        test_request_ids=body.test_request_ids)


class RiskIn(BaseModel):
    """The server works out the scope, the discrepancy and the evidence from the run."""
    model_config = ConfigDict(extra="forbid")
    decision_ref: Literal["O-8", "O-9"]
    config_version: int = Field(ge=1)
    f2: str = Field(min_length=64, max_length=64)
    test_run_id: int = Field(ge=1)
    rationale: str = Field(max_length=4000)
    acknowledgement: str = Field(max_length=1000)


class EvidenceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reference: Line
    note: Line | None = None


class ClarificationIn(BaseModel):
    """TVS-E's written answer about the manual's dimension b (U10-A), quoted exactly. The owner only."""
    model_config = ConfigDict(extra="forbid")
    reference: Line
    statement: str = Field(min_length=10, max_length=2000)
    statement_date: dt.date


class AcceptanceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config_version: int = Field(ge=1)
    f2: str = Field(min_length=64, max_length=64)
    test_run_id: int = Field(ge=1)
    evidence: dict[Literal[p6_rules.EVIDENCE_ITEMS], EvidenceIn]
    manufacturer_clarification: ClarificationIn | None = None
    risk_acceptance_ids: list[int] = Field(default_factory=list, max_length=10)
    acknowledgement: str = Field(max_length=1000)
    layout_acknowledgement: str = Field(max_length=1000)


class PilotLabelIn(BaseModel):
    """One inspected real label; ``p6_rules.check_pilot_label`` checks the measurements of a pass."""
    model_config = ConfigDict(extra="forbid")
    request_id: int = Field(ge=1)
    product_id: int = Field(ge=1)
    result: Literal["pass", "fail"]
    inspector: Short
    inspected_at: AwareDatetime
    measurements: dict[str, Any] = Field(default_factory=dict)
    evidence_refs: list[Line] = Field(default_factory=list, max_length=50)
    note: Line | None = None


class VerificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    results: list[PilotLabelIn] = Field(min_length=1, max_length=p6_rules.PILOT_LABELS)
    root_cause: str | None = Field(default=None, max_length=4000)


@router.post("/physical/owner-risk-acceptances", status_code=201)
async def post_owner_risk(body: RiskIn, session: AsyncSession = Depends(get_session),
                          user: User = Depends(CAN_ACCEPT), proof: OwnerProof | None = Depends(owner_proof)):
    return await p6.record_risk(session, user, proof, **body.model_dump())


@router.post("/physical/owner-risk-acceptances/{risk_id}/revoke", status_code=201)
async def revoke_owner_risk(risk_id: int, body: RevokeIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CAN_ACCEPT)):
    return await p6.revoke_risk(session, user, risk_id, body.reason)


@router.post("/physical/acceptances", status_code=201)
async def post_acceptance(body: AcceptanceIn, response: Response, session: AsyncSession = Depends(get_session),
                          user: User = Depends(CAN_ACCEPT), proof: OwnerProof | None = Depends(owner_proof)):
    result, created = await p6.accept(session, user, proof, **body.model_dump(mode="json"))
    if not created:
        response.status_code = 200
    return result


@router.post("/physical/acceptances/{acceptance_id}/revoke", status_code=201)
async def revoke_acceptance(acceptance_id: int, body: RevokeIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CAN_ACCEPT)):
    return await p6.revoke_acceptance(session, user, acceptance_id, body.reason)


@router.get("/physical/acceptances/{acceptance_id}/pilot-labels")
async def get_pilot_labels(acceptance_id: int, session: AsyncSession = Depends(get_session),
                           _: User = Depends(CAN_READ_PHYSICAL_HISTORY)):
    return await p6.pilot_labels_out(session, acceptance_id)


@router.post("/physical/acceptances/{acceptance_id}/verification", status_code=201)
async def post_verification(acceptance_id: int, body: VerificationIn, session: AsyncSession = Depends(get_session),
                            user: User = Depends(CAN_ACCEPT), proof: OwnerProof | None = Depends(owner_proof)):
    return await p6.record_verification(session, user, proof, acceptance_id, root_cause=body.root_cause,
                                        results=[x.model_dump() for x in body.results])


@router.get("/physical/history")
async def get_physical_history(session: AsyncSession = Depends(get_session),
                               _: User = Depends(CAN_READ_PHYSICAL_HISTORY)):
    return await p6.history_out(session)
