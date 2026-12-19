"""P6 records (P0 V2 design sections 11.6, 14.3 and 20). This unit: the physical test runs.

A run records what was tested on paper. The server reads the run's TEST ONLY requests and takes the
fingerprints, the layout and the configuration from THEIR link rows, checks every recorded number
(``p6_rules``) and derives the outcome. Runs of every outcome are stored, append-only and audited.

**A run never allows real printing.** Only a P6 acceptance does, and that is a separate action.
"""
import datetime as dt

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ValidationError
from app.modules.tag_print import catalog, p6_rules, physical, service
from app.modules.tag_print.models import KIND_TEST, TagPrintRequest
from app.modules.tag_print.physical_models import RUN_SPOT, TagPrintPhysicalTestRun, TagPrintRequestPhysical
from app.rbac.models import User

ENTITY_RUN = "tag_print_physical_test_run"


class TestRunInvalid(ValidationError):
    __test__ = False                      # not a pytest class
    code = "test_run_invalid"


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


async def history_out(session: AsyncSession) -> dict:
    """The physical history: confirmations and revocations, and the P6 test runs, newest first."""
    current = await physical.evaluate(session)
    runs = (await session.execute(select(TagPrintPhysicalTestRun)
                                  .order_by(TagPrintPhysicalTestRun.id.desc()))).scalars().all()
    return {**await physical.history_out(session), "test_runs": [run_out(r, current) for r in runs]}
