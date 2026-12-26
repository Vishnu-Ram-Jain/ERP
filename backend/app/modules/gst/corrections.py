"""Records that say where a missed sale or a corrected tax type is reported (GST Phase 1B, section 3.16). Made by the
save of the bill itself, in the running month; the Admin's own corrections are in ``months``."""
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.modules.gst.document_models import ADJUSTS, CN, INV, GstDocument, GstDocumentLink
from app.modules.gst.return_models import MISSED_SALE, R_CREDIT_NOTE, R_CURRENT, TAX_TYPE, GstCorrection
from app.modules.sales.models import Sale

ENTITY = "gst_correction"
FIGURES = ("taxable", "cgst", "sgst", "igst")


def figures(d: GstDocument | None) -> dict[str, str]:
    return {k: "0.00" if d is None else str(getattr(d, k)) for k in FIGURES}


def values(c: GstCorrection) -> dict:
    return {k: getattr(c, k) for k in ("kind", "period", "document_id", "sale_id", "route", "target_period", "status", "reason",
                                       "accountant_reference", "filed_figures", "correct_figures")}


async def add(session: AsyncSession, c: GstCorrection) -> GstCorrection:
    session.add(c)
    await session.flush()
    await record_audit(session, actor_user_id=c.created_by, action="create", entity_type=ENTITY, entity_id=c.id, after=values(c))
    return c


async def missed_sale(session: AsyncSession, sale: Sale, reason: str, actor: int) -> None:
    """A sale of an earlier month entered today: it is reported in the running month, never added to the earlier one."""
    d = (await session.execute(select(GstDocument).where(GstDocument.sale_id == sale.id, GstDocument.doc_type == INV))
         ).scalar_one()
    await add(session, GstCorrection(
        kind=MISSED_SALE, period=f"{sale.supply_date:%Y-%m}", document_id=d.id, sale_id=sale.id, filed_figures=figures(None),
        correct_figures=figures(d), route=R_CURRENT, target_period=d.reporting_period, reason=reason, created_by=actor,
        updated_by=actor))


async def tax_type(session: AsyncSession, sale: Sale, issued: list[GstDocument], reason: str, actor: int) -> None:
    """A tax type corrected after its month ended, by a full Credit Note and a new invoice."""

    note = next((d for d in issued if d.doc_type == CN), None)
    new = next((d for d in issued if d.doc_type == INV), None)
    if note is None or new is None:
        return
    first = (await session.execute(select(GstDocumentLink.original_date).where(
        GstDocumentLink.document_id == note.id, GstDocumentLink.relation == ADJUSTS).order_by(GstDocumentLink.original_date)
        .limit(1))).scalar_one()
    await add(session, GstCorrection(
        kind=TAX_TYPE, period=f"{first or sale.bill_date:%Y-%m}", document_id=new.id, sale_id=sale.id, filed_figures=figures(note),
        correct_figures=figures(new), route=R_CREDIT_NOTE, target_period=new.reporting_period, reason=reason, created_by=actor,
        updated_by=actor))
