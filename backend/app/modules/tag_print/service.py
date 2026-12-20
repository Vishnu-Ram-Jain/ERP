"""Read and save the Tag Print Configuration (validated, versioned, immutable, audited).

Concurrency (Design v5, section 5.1): Save Settings sends the version the editor started from
(``base_version``). A save is accepted only if that is still the latest version, and it inserts
``base_version + 1``. Two saves from the same base: the second either sees the newer version and
is refused, or (when both read before either committed) loses on the unique ``version``
constraint and is refused the same way, so version numbers can never be duplicated or skipped.
Nothing is ever updated in place: every save is a new immutable row.

Restore Defaults and Discard Changes never write anything; only ``save`` persists.

Schemas (P0 V2 design section 12): a schema-1 latest version is never rewritten. Reading it gives a
schema-2 *draft* (``upgraded_from_schema = 1``, the V1 physical block as a read-only reference);
nothing is written until Save Settings. Saves are schema 2 only. A save takes the physical guard
first (it can change readiness), applies the cross-field physical rules against the effective
printer limits, and stamps measurement and layout-choice provenance on the server.
"""
import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.tag_print import catalog
from app.modules.tag_print.models import TagPrintConfigVersion
from app.rbac.models import User

ENTITY = "tag_print_config"
AUDIT_ACTION = "tag_print_config.save"


class ConfigVersionConflict(ConflictError):
    code = "config_version_conflict"


CONFLICT_MESSAGE = ("Someone saved the Tag Print Configuration after you opened it. Reload to see their "
                    "changes. Nothing was saved.")


class GeometryLocked(ValidationError):
    code = "physical_geometry_locked"


GEOMETRY_LOCKED_MESSAGE = (
    "The tag stock is locked: the owner-approved D8 baseline (TVS LP 46 NEO, the supplied rat-tail tag) is recorded, "
    "and its dimensions, provenance and line cannot be changed in the Tag Print Configuration. Nothing was saved.")


def _geometry_core(physical: dict) -> dict:
    """The geometry block without the server stamps, normalised through the schema."""
    from app.modules.tag_print.physical_schema import PhysicalV2
    g = PhysicalV2.model_validate(physical).model_dump(mode="json")["geometry"]
    return {k: _core(v) if isinstance(v, dict) else v for k, v in g.items()}


def check_geometry_lock(previous: dict | None, cfg: catalog.TagPrintConfigV2) -> None:
    """Once the complete D8 owner baseline is recorded, the geometry can never change again (owner
    instruction 2026-12-18: the hardware, the stock and the D8 dimensions are final). Before that,
    the rules of P5 increment 1 apply unchanged (the baseline is recorded once, by an administrator)."""
    from app.modules.tag_print import geometry
    from app.modules.tag_print.physical_schema import PhysicalV2
    if previous is None or previous.get("schema") != catalog.CONFIG_SCHEMA:
        return
    if not geometry.baseline_complete(PhysicalV2.model_validate(previous["physical"])):
        return
    if _geometry_core(previous["physical"]) != _geometry_core(catalog.dump(cfg)["physical"]):
        raise GeometryLocked(GEOMETRY_LOCKED_MESSAGE, details={"field_errors": {"physical.geometry": GEOMETRY_LOCKED_MESSAGE}})


class LayoutApprovalOwnerOnly(ValidationError):
    code = "layout_approval_owner_only"


async def check_layout_approval(session: AsyncSession, previous: dict | None, cfg: catalog.TagPrintConfigV2,
                                actor: int, proof) -> list[str]:
    """A layout choice saved as ``owner_approved`` that is new or changed (value, rationale or
    approval) needs the owner in person (``physical.require_owner_authority``). Returns those choices."""
    from app.modules.tag_print import physical
    from app.modules.tag_print.physical_schema import PhysicalV2
    before = {}
    if previous is not None and previous.get("schema") == catalog.CONFIG_SCHEMA:
        before = PhysicalV2.model_validate(previous["physical"]).model_dump(mode="json")["layout"]
    changed = []
    for key, choice in cfg.physical.layout:
        if choice is None or choice.approval != "owner_approved":
            continue
        old = before.get(key)
        if not (isinstance(old, dict) and old.get("approval") == "owner_approved"
                and _core(old) == _core(choice.model_dump(mode="json") | {"approval": "owner_approved"})):
            changed.append(key)
    if not changed:
        return []
    user = await session.get(User, actor)
    try:
        await physical.require_owner_authority(session, user, proof)
    except (physical.OwnerAuthorityRequired, physical.OwnerAuthorityAmbiguous, physical.OwnerVerificationRequired) as exc:
        msg = (f"Only the shop owner can approve layout choices ({', '.join(changed)}): {exc} "
               "Save them as candidates instead. Nothing was saved.")
        raise LayoutApprovalOwnerOnly(msg, details={"field_errors": {f"physical.layout.{k}": msg for k in changed}}) from exc
    return changed


@dataclass
class Current:
    version: int                          # 0 = never saved (the approved defaults)
    config: catalog.TagPrintConfigV2      # a schema-2 draft when the latest saved row is schema 1
    row: TagPrintConfigVersion | None
    upgraded_from_schema: int | None = None
    legacy_physical_v1: dict | None = None


def _iso(t: dt.datetime | None) -> str | None:
    if t is None:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    return t.astimezone(dt.timezone.utc).isoformat()


def upgrade_v1(row: TagPrintConfigVersion) -> dict:
    """The documented schema-1 -> schema-2 draft (section 12). Template, Shop Code and printer offsets
    are copied; the gap is copied as UNCONFIRMED (its provenance was never stated) with the V1 row's
    saver and time; width, height and flag split are NOT mapped (their geometry was undefined);
    everything else is unknown."""
    v1 = row.config
    phys = catalog.default_physical()
    phys["printer"]["offset_x_mm"] = v1["physical"]["offset_x_mm"]
    phys["printer"]["offset_y_mm"] = v1["physical"]["offset_y_mm"]
    gap = v1["physical"].get("gap_mm")
    if gap is not None:
        phys["geometry"]["gap_mm"] = {"value_mm": gap, "value_range_mm": None, "unit": "mm", "status": "unconfirmed",
                                      "method": None, "recorded_by_user_id": row.saved_by_user_id,
                                      "recorded_at": _iso(row.saved_at)}
    return {"schema": catalog.CONFIG_SCHEMA, "template": v1["template"], "shop": v1["shop"], "physical": phys}


def as_v2(row: TagPrintConfigVersion | None) -> dict | None:
    if row is None:
        return None
    return upgrade_v1(row) if row.config_schema == catalog.LEGACY_SCHEMA else row.config


async def latest_row(session: AsyncSession) -> TagPrintConfigVersion | None:
    return (await session.execute(
        select(TagPrintConfigVersion).order_by(TagPrintConfigVersion.version.desc()).limit(1)
        .execution_options(populate_existing=True))).scalar_one_or_none()


async def current(session: AsyncSession) -> Current:
    row = await latest_row(session)
    if row is None:
        return Current(0, catalog.TagPrintConfigV2.model_validate(catalog.default_config()), None)
    if row.config_schema == catalog.LEGACY_SCHEMA:
        return Current(row.version, catalog.TagPrintConfigV2.model_validate(upgrade_v1(row)), row,
                       upgraded_from_schema=catalog.LEGACY_SCHEMA, legacy_physical_v1=row.config["physical"])
    return Current(row.version, catalog.TagPrintConfigV2.model_validate(row.config), row)


_STAMPS = ("recorded_by_user_id", "recorded_at", "selected_by_user_id", "selected_at")


def _core(obj: dict | None) -> dict | None:
    return None if obj is None else {k: v for k, v in obj.items() if k not in _STAMPS}


def stamp(cfg: catalog.TagPrintConfigV2, previous: dict | None, actor: int, now: str) -> None:
    """Server stamps (sections 11.2 and 11.6): a measurement or layout choice whose value, status,
    method (note included) or rationale differs from the previous version's gets this save's user
    and time; an unchanged one keeps its stamps. Client-sent stamps are always replaced."""
    prev = (previous or {}).get("physical", {})
    pairs = [(cfg.physical.geometry, prev.get("geometry", {}), "recorded"),
             (cfg.physical.layout, prev.get("layout", {}), "selected"),
             (cfg.physical.printer, prev.get("printer", {}), "recorded")]
    for block, before, kind in pairs:
        for name in type(block).model_fields:
            obj = getattr(block, name)
            if obj is None or not hasattr(obj, "unit"):
                continue
            old = before.get(name) if isinstance(before, dict) else None
            same = isinstance(old, dict) and _core(old) == _core(obj.model_dump(mode="json"))
            setattr(obj, f"{kind}_by_user_id", old.get(f"{kind}_by_user_id") if same else actor)
            setattr(obj, f"{kind}_at", old.get(f"{kind}_at") if same else now)


async def save(session: AsyncSession, raw_config, *, base_version: int, actor: int,
               proof=None) -> TagPrintConfigVersion:
    """Validate and store a new version; commits. 422 on invalid settings (nothing saved),
    409 ``config_version_conflict`` when ``base_version`` is not the latest version."""
    from app.modules.tag_print import geometry, physical      # physical imports this module
    cfg = catalog.validate(raw_config)                          # pure: no SQL before the guard
    try:
        await physical.acquire_guard(session, bump=True)        # FIRST statement: serialised with printing
        before = await physical.evaluate(session)
        previous = await latest_row(session)
        current_version = previous.version if previous is not None else 0
        if base_version != current_version:
            raise ConfigVersionConflict(CONFLICT_MESSAGE, details={"current_version": current_version})
        check_geometry_lock(as_v2(previous), cfg)
        approved = await check_layout_approval(session, as_v2(previous), cfg, actor, proof)
        eff = await physical.effective_limits(session, cfg.physical.printer)
        errors, _ = geometry.save_check(cfg.physical, eff, cfg.template)
        if errors:
            raise catalog.ValidationError("Cannot save the Tag Print Configuration: " + " ".join(errors.values()),
                                          details={"field_errors": errors})
        stamp(cfg, as_v2(previous), actor, _iso(dt.datetime.now(dt.timezone.utc).replace(microsecond=0)))
    except Exception:
        await session.rollback()
        raise
    stored = catalog.dump(cfg)
    row = TagPrintConfigVersion(version=current_version + 1, base_version=current_version,
                                config_schema=catalog.CONFIG_SCHEMA, config=stored,
                                config_sha256=catalog.sha256(stored), saved_by_user_id=actor)
    session.add(row)
    try:
        await session.flush()
    except IntegrityError as exc:
        # Another save from the same base committed first (unique version).
        await session.rollback()
        if "version" not in str(exc.orig).lower():
            raise
        latest = await latest_row(session)
        raise ConfigVersionConflict(CONFLICT_MESSAGE,
                                    details={"current_version": latest.version if latest else 0}) from None
    await record_audit(
        session, actor_user_id=actor, action=AUDIT_ACTION, entity_type=ENTITY, entity_id=row.version,
        before=None if previous is None else {"version": previous.version, "config": previous.config,
                                              "config_sha256": previous.config_sha256},
        after={"version": row.version, "config": stored, "config_sha256": row.config_sha256,
               **({"owner_approved": approved, "owner_key_id": proof.key_id} if approved else {})})
    after = await physical.evaluate(session)
    lost = [what for what, was, now in (("p0", before.confirmation, after.confirmation),
                                        ("p6", before.acceptance, after.acceptance)) if was is not None and now is None]
    if lost:
        await record_audit(
            session, actor_user_id=actor, action="tag_print_physical.invalidated", entity_type=ENTITY,
            entity_id=row.version,
            before={"f1v": before.f1v, "f1e": before.f1e, "f2": before.f2,
                    "confirmation_id": before.confirmation.id if before.confirmation else None,
                    "acceptance_id": before.acceptance.id if before.acceptance else None},
            after={"f1v": after.f1v, "f1e": after.f1e, "f2": after.f2, "invalidated": lost})
    await session.commit()
    return row


def restored_defaults(cur: Current) -> catalog.TagPrintConfig:
    """Restore Defaults (D4): the approved template with the saved Shop Code and physical
    settings. Read-only: the caller shows it in the editor; nothing is persisted."""
    return catalog.TagPrintConfigV2.model_validate(catalog.with_default_template(catalog.dump(cur.config)))


async def user_names(session: AsyncSession, ids: set[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def list_versions(session: AsyncSession, page: int, page_size: int) -> tuple[list[TagPrintConfigVersion], int]:
    total = (await session.execute(select(func.count()).select_from(TagPrintConfigVersion))).scalar_one()
    rows = (await session.execute(
        select(TagPrintConfigVersion).order_by(TagPrintConfigVersion.version.desc())
        .offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return list(rows), int(total)


async def get_version(session: AsyncSession, version: int) -> TagPrintConfigVersion:
    row = (await session.execute(
        select(TagPrintConfigVersion).where(TagPrintConfigVersion.version == version))).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Tag Print Configuration version {version} does not exist.")
    return row
