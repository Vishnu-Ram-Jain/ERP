"""Read and save the print settings of a document type (validated, versioned, audited)."""
from pydantic import BaseModel
from pydantic import ValidationError as SchemaError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches.models import Branch
from app.modules.gst import service as gst
from app.modules.print_settings import catalog
from app.modules.print_settings.models import PURCHASE_RETURN, SALE_INVOICE, SALES_CONFIG, PrintSetting

DOCUMENT_TYPES = (SALE_INVOICE, PURCHASE_RETURN, SALES_CONFIG)
# The printed documents, which may carry a logo.
LOGO_TYPES = (SALE_INVOICE, PURCHASE_RETURN)
ENTITY = "print_settings"


def _check_type(document_type: str) -> None:
    if document_type not in DOCUMENT_TYPES:
        raise NotFoundError(f"There are no print settings for '{document_type}'.")


def spec(document_type: str) -> catalog.DocumentSpec:
    _check_type(document_type)
    return catalog.SPECS[document_type]


def parse(document_type: str, data: dict) -> BaseModel:
    """The document type's settings, validated (422 with the reason when invalid)."""
    try:
        return spec(document_type).model.model_validate(data)
    except SchemaError as e:
        reasons = "; ".join(str(err.get("msg", "")).removeprefix("Value error, ") for err in e.errors())
        raise ValidationError(f"The print settings are not valid: {reasons}",
                              details={"errors": [{"loc": list(err.get("loc", ())), "msg": err.get("msg", "")}
                                                  for err in e.errors()]}) from None


async def row(session: AsyncSession, document_type: str = SALE_INVOICE) -> PrintSetting | None:
    _check_type(document_type)
    return (await session.execute(
        select(PrintSetting).where(PrintSetting.document_type == document_type, PrintSetting.scope == 0)
        .execution_options(populate_existing=True))).scalar_one_or_none()


def place_of(b: Branch) -> dict | None:
    """The branch's own address, phone and email as a paper prints them; None while it has no address (then the shop's)."""
    if not b.address_line1:
        return None
    address = ", ".join(x for x in (b.address_line1, b.address_line2, b.city) if x) + (f" - {b.pincode}" if b.pincode else "")
    return {"address": address, "phone": b.phone, "email": b.email}


async def place(session: AsyncSession, branch_id: int) -> dict | None:
    return place_of(await session.get(Branch, branch_id))


def at_place(settings: BaseModel, where: dict | None) -> BaseModel:
    """The settings with this address, phone and email in place of the shop's. Name, trade name and GSTIN stay."""
    if where:
        settings.general.address = where["address"]
        if contact := getattr(settings, "contact", None):
            contact.address = where["address"]
            if where["phone"]:
                contact.phone1, contact.phone2 = where["phone"], ""
            contact.email = where["email"] or contact.email
    return settings


async def paper(session: AsyncSession, branch_id: int) -> str:
    """What the branch prints its invoices on: "shop" (as the shop), "letterhead" or "plain"."""
    own = (await session.execute(select(PrintSetting.settings).where(
        PrintSetting.document_type == SALE_INVOICE, PrintSetting.scope == branch_id))).scalar_one_or_none()
    return "shop" if own is None else "letterhead" if own["physical"]["letterhead"] else "plain"


async def set_paper(session: AsyncSession, branch_id: int, wanted: str, actor: int) -> None:
    """The caller holds the branch's lock, audits and commits."""
    mine = (await session.execute(select(PrintSetting).where(
        PrintSetting.document_type == SALE_INVOICE, PrintSetting.scope == branch_id))).scalar_one_or_none()
    if wanted == "shop":
        if mine is not None:
            await session.delete(mine)
        return
    own = {"physical": {"letterhead": wanted == "letterhead"}}
    if mine is None:
        session.add(PrintSetting(document_type=SALE_INVOICE, branch_id=branch_id, scope=branch_id, settings=own, version=1,
                                 created_by=actor, updated_by=actor))
    elif mine.settings != own:
        mine.settings, mine.version, mine.updated_by = own, mine.version + 1, actor


async def current(session: AsyncSession, document_type: str = SALE_INVOICE, *,
                  branch_id: int | None = None, bill=None) -> tuple[BaseModel, int, bool]:
    """(settings, version, has_logo). Defaults (version 0) until the first save. The GSTIN is the one of the shop's
    GST registration once that is entered (GST Phase 1A). ``branch_id``: as that branch prints, with its own address.
    ``bill``: the same for a saved bill, with the address it was saved with."""
    r = await row(session, document_type)
    settings = spec(document_type).defaults() if r is None else spec(document_type).model.model_validate(r.settings)
    if document_type in LOGO_TYPES:
        settings.general.gstin = await gst.current_gstin(session, settings.general.gstin)
    if bill is not None:
        branch_id = bill.branch_id
    if branch_id is not None:
        at_place(settings, bill.branch_print if bill is not None else await place(session, branch_id))
        if document_type == SALE_INVOICE and (own := await paper(session, branch_id)) != "shop":
            settings.physical.letterhead = own == "letterhead"
    return settings, 0 if r is None else r.version, bool(r is not None and r.logo_path)


async def save(session: AsyncSession, document_type: str, body: BaseModel, *,
               base_version: int, actor: int) -> int:
    """Save the settings. ``base_version`` must be the version the user edited (two people
    editing at once: the second save is refused instead of silently overwriting)."""
    r = await row(session, document_type)
    if r is not None:
        await lock_row(session, PrintSetting, r.id)
        r = await row(session, document_type)
    current_version = r.version if r is not None else 0
    if base_version != current_version:
        raise ConflictError("The print settings were changed by someone else since you opened them. "
                            "Reload the page and make your change again. Nothing was saved.")
    after = body.model_dump(mode="json")
    if SALE_INVOICE == document_type:
        # The artwork keys are the server's (``set_artwork``): a save keeps the stored ones, whatever it was sent.
        after["assets"] = dict((r.settings if r is not None else {}).get("assets") or {})
    if document_type in LOGO_TYPES and await gst.entered(session):
        # The GSTIN comes from Settings → GST: the one stored here before stays as it is.
        after["general"]["gstin"] = ((r.settings if r is not None else {}).get("general") or {}).get("gstin", "")
    if r is None:
        r = PrintSetting(document_type=document_type, settings=after, version=1, created_by=actor, updated_by=actor)
        session.add(r)
        before = None
    else:
        before = r.settings
        r.settings = after
        r.version = current_version + 1
        r.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type=ENTITY, entity_id=r.id,
                       before=None if before is None else {"settings": before, "version": current_version},
                       after={"settings": after, "version": r.version, "document_type": document_type})
    await session.commit()
    return r.version


async def set_logo(session: AsyncSession, document_type: str, key: str, *, actor: int) -> tuple[str, int]:
    """Store a new logo key; returns (old key, new version). The caller removes the old file
    only after the commit."""
    r = await row(session, document_type)
    if r is None:
        r = PrintSetting(document_type=document_type, settings=spec(document_type).defaults().model_dump(mode="json"),
                         version=1, created_by=actor, updated_by=actor)
        session.add(r)
        old = ""
    else:
        await lock_row(session, PrintSetting, r.id)
        r = await row(session, document_type)
        old = r.logo_path or ""
        r.version += 1
        r.updated_by = actor
    r.logo_path = key
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="logo", entity_type=ENTITY, entity_id=r.id,
                       before={"logo": bool(old)}, after={"logo": bool(key), "version": r.version})
    await session.commit()
    return old, r.version


def artwork_keys(settings: BaseModel) -> catalog.ArtworkKeys:
    """The uploaded digital-copy artwork of the sale-invoice settings (empty keys when none)."""
    return getattr(settings, "assets", None) or catalog.ArtworkKeys()


async def set_artwork(session: AsyncSession, kind: str, key: str, *, actor: int) -> tuple[str, int]:
    """Store (or clear, ``key`` "") the digital copy's heading or watermark image of the sale invoice; returns (old
    key, new version). Audited like the logo. The settings themselves are unchanged."""
    if kind not in catalog.ARTWORK_KINDS:
        raise NotFoundError(f"'{kind}' is not an artwork of the invoice.")
    r = await row(session, SALE_INVOICE)
    if r is None:
        r = PrintSetting(document_type=SALE_INVOICE, settings=spec(SALE_INVOICE).defaults().model_dump(mode="json"),
                         version=1, created_by=actor, updated_by=actor)
        session.add(r)
        old = ""
    else:
        await lock_row(session, PrintSetting, r.id)
        r = await row(session, SALE_INVOICE)
        old = str((r.settings.get("assets") or {}).get(kind, ""))
        r.version += 1
        r.updated_by = actor
    data = dict(r.settings)
    data["assets"] = {**(data.get("assets") or {}), kind: key}
    catalog.ArtworkKeys.model_validate(data["assets"])
    r.settings = data
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="artwork", entity_type=ENTITY, entity_id=r.id,
                       before={kind: bool(old)}, after={kind: bool(key), "version": r.version})
    await session.commit()
    return old, r.version
