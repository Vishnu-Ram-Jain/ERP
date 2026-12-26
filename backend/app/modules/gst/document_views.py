"""Read tax documents: the list, a bill's documents, and the saved copy that every reprint uses; the two things that may
be added to an issued document ("Sent", and an address missing when it was issued)."""
import datetime as dt
from decimal import Decimal

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.gst_states import STATES
from app.common.list_query import ListParams, apply_list_query, ilike, paginate
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError, PermissionDeniedError, ValidationError
from app.modules.customers.models import Customer
from app.modules.gst import documents as docs
from app.modules.gst.document_models import (
    CN,
    DN,
    INV,
    ISSUED,
    MI,
    PV,
    SUPERSEDED,
    GstDocument,
    GstDocumentDetail,
    GstDocumentLink,
)
from app.modules.print_settings import catalog
from app.modules.print_settings import service as print_settings
from app.modules.print_settings.models import SALE_INVOICE
from app.modules.sales.models import Sale
from app.modules.sales.schemas import InvoiceOut
from app.rbac.models import User

FILES = ("logo", "heading", "watermark")
TOTALS = ("taxable", "cgst", "sgst", "igst", "total")


class DetailOut(BaseModel):
    party_address: str
    state: str
    reason: str
    created_at: dt.datetime
    created_by_name: str = ""


class LinkOut(BaseModel):
    relation: str
    no: str
    date: dt.date | None


class DocumentRow(BaseModel):
    id: int
    doc_type: str
    title: str
    doc_no: str
    revision_no: int
    status: str
    statutory: bool
    gst_effective: bool
    document_date: dt.date
    reporting_period: str | None
    sale_id: int | None
    dealer_transaction_id: int | None
    purchase_id: int | None
    supplier_bill_id: int | None = None
    source_ref: str
    party_type: str
    party_name: str
    party_gstin: str
    place_of_supply: str
    supply: str | None
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    total: Decimal
    reason: str
    cancel_reason: str
    address_missing: bool
    # A business buyer's new, changed or cancelled invoice: tick it once the buyer has it.
    to_send: bool
    sent_at: dt.datetime | None
    created_at: dt.datetime
    # Silver on a Metal Invoice, note on one, or Purchase Voucher, from the saved copy.
    grams: Decimal | None = None
    rate_per_gram: Decimal | None = None
    purity: str = ""
    payout: str = ""
    links: list[LinkOut] = []


class DocumentPrint(BaseModel):
    """The saved copy, and what happened to the document afterwards."""
    document: DocumentRow
    invoice: InvoiceOut | None = None
    paper: dict | None = None
    settings: catalog.InvoiceSettings
    settings_version: int
    has_logo: bool
    has_heading_artwork: bool
    has_watermark: bool
    details: list[DetailOut] = []


class DocumentFilters(BaseModel):
    period: str | None = None
    doc_type: str | None = None
    status: str | None = None
    statutory: bool | None = None
    party_name: str | None = None
    address_missing: bool = False

    def clauses(self) -> list:
        """``period`` of an internal Purchase Voucher is the month of its date; ``status`` "current" leaves out earlier
        revisions."""
        out = [c == v for c, v in ((GstDocument.doc_type, self.doc_type), (GstDocument.statutory, self.statutory))
               if v not in (None, "")]
        if self.status:
            out.append(GstDocument.status != SUPERSEDED if self.status == "current" else GstDocument.status == self.status)
        if self.period:
            first = dt.date(int(self.period[:4]), int(self.period[5:]), 1)
            out.append((GstDocument.reporting_period == self.period) | (
                GstDocument.reporting_period.is_(None) & (GstDocument.document_date >= first)
                & (GstDocument.document_date < (first + dt.timedelta(days=32)).replace(day=1))))
        if self.party_name and self.party_name.strip():
            out.append(ilike(GstDocument.party_name, self.party_name))
        if self.address_missing:
            out += missing_address()
        return out


def missing_address() -> list:
    """Notes issued without the customer's address and State, whose details were not added since (decision D4)."""
    return [GstDocument.doc_type.in_((CN, DN)), GstDocument.status == ISSUED,
            (GstDocument.party_address == "") | GstDocument.party_state_code.is_(None),
            ~select(GstDocumentDetail.id).where(GstDocumentDetail.document_id == GstDocument.id).exists()]


async def rows_out(session: AsyncSession, documents: list[GstDocument]) -> list[DocumentRow]:
    ids = [d.id for d in documents]
    if not ids:
        return []
    links: dict[int, list[LinkOut]] = {}
    for k in (await session.execute(select(GstDocumentLink).where(GstDocumentLink.document_id.in_(ids))
                                    .order_by(GstDocumentLink.id))).scalars():
        links.setdefault(k.document_id, []).append(LinkOut(relation=k.relation, no=k.original_no, date=k.original_date))
    added = set((await session.execute(select(GstDocumentDetail.document_id).where(
        GstDocumentDetail.document_id.in_(ids)))).scalars())
    out = []
    for d in documents:
        copy = d.snapshot.get("paper") or {}
        note = d.doc_type in (CN, DN)
        out.append(DocumentRow(
            **{f: getattr(d, f) for f in (
                "id", "doc_type", "doc_no", "revision_no", "status", "statutory", "gst_effective", "document_date",
                "reporting_period", "sale_id", "dealer_transaction_id", "purchase_id", "supplier_bill_id", "party_type",
                "party_name", "party_gstin", "supply", "taxable", "cgst", "sgst", "igst", "total", "reason", "cancel_reason", "sent_at",
                "created_at")},
            title=docs.TITLES[d.doc_type], source_ref=copy.get("source_ref", "") or next(
                (k.no for k in links.get(d.id, []) if k.relation == "added_to"), "") or d.doc_no,
            place_of_supply=docs.place_name(d.place_of_supply),
            address_missing=note and (not d.party_address or not d.party_state_code) and d.id not in added,
            to_send=bool(d.party_gstin) and d.sent_at is None and d.status != SUPERSEDED and (
                note or d.doc_type == MI or d.revision_no > 1 or d.status != ISSUED),
            links=links.get(d.id, []), **_silver(d, copy)))
    return out


def _silver(d: GstDocument, copy: dict) -> dict:
    """Weight, rate and purity of a document that is not a bill's own invoice; a voucher's payout."""
    lines = [ln for ln in copy.get("lines", []) if ln.get("unit") == "GMS"]
    if d.sale_id and d.doc_type != PV or not lines:
        return {}
    way = " + ".join(t for k, t in (("set_off", "set off"), ("paid_out", f"paid by {copy.get('payout_mode') or 'cash'}"),
                                    ("kept_as_credit", "kept as credit")) if Decimal(copy.get(k) or 0))
    return {"grams": sum(Decimal(ln["quantity"]) for ln in lines), "rate_per_gram": copy.get("rate_per_gram"),
            "purity": ", ".join(dict.fromkeys(ln["purity"] for ln in lines if ln.get("purity"))), "payout": way}


async def listing(session: AsyncSession, params: ListParams, panel: DocumentFilters):
    stmt = apply_list_query(
        select(GstDocument).where(*panel.clauses()),
        {"doc_no": GstDocument.doc_no, "party_name": GstDocument.party_name, "party_gstin": GstDocument.party_gstin},
        params, search_fields=["doc_no", "party_name", "party_gstin"], default_sort=GstDocument.document_date.desc(),
        tiebreak=GstDocument.id, model=GstDocument)
    page = await paginate(session, stmt, params.page, params.page_size)
    found = stmt.order_by(None).with_only_columns(GstDocument.id).scalar_subquery()
    sums = (await session.execute(select(*(func.coalesce(func.sum(getattr(GstDocument, k)), 0) for k in TOTALS)).where(
        GstDocument.id.in_(found), GstDocument.status == ISSUED))).one()
    return await rows_out(session, list(page.items)), page.total, {k: money(v) for k, v in zip(TOTALS, sums)}


async def of_sale(session: AsyncSession, sale_id: int) -> list[DocumentRow]:
    """Every document of a bill, newest revision of each first; earlier revisions stay readable."""
    if await session.get(Sale, sale_id) is None:
        raise NotFoundError("Bill not found")
    return await of_source(session, sale_id=sale_id)


async def of_source(session: AsyncSession, **source) -> list[DocumentRow]:
    """The documents of one bill, silver entry (``dealer_transaction_id``) or purchase (``purchase_id``)."""
    return await rows_out(session, list((await session.execute(
        select(GstDocument).filter_by(**source).order_by(GstDocument.id))).scalars()))


async def load(session: AsyncSession, document_id: int) -> GstDocument:
    d = (await session.execute(select(GstDocument).where(GstDocument.id == document_id)
                               .execution_options(populate_existing=True))).scalar_one_or_none()
    if d is None:
        raise NotFoundError("Document not found")
    return d


def may_read(user: User, d: GstDocument) -> None:
    """Whoever may see the bill, dealer entry or purchase may print its documents; the Accountant prints all."""
    source = "sale:read" if d.sale_id else "dealer_transaction:read" if d.dealer_transaction_id else (
        "expense:read" if d.supplier_bill_id else "purchase:read")
    codes = user.effective_permission_codes
    if not {"*", "gst:read", source} & set(codes) and not (d.sale_id and "sale:create" in codes):
        raise PermissionDeniedError("You do not have permission to perform this action.")


def saved_invoice(d: GstDocument) -> InvoiceOut:
    """The invoice as it was printed. Only a later cancellation is added to it."""
    inv = InvoiceOut.model_validate(d.snapshot["invoice"])
    if d.cancelled_at is not None:
        inv.status, inv.cancelled_at = "cancelled", d.cancelled_at
    return inv


def file_key(d: GstDocument, kind: str) -> str:
    return ((d.snapshot.get("files") or {}).get(kind) or {}).get("key", "")


async def printable(session: AsyncSession, d: GstDocument) -> DocumentPrint:
    from app.modules.sales.service import user_names
    details = list((await session.execute(select(GstDocumentDetail).where(GstDocumentDetail.document_id == d.id)
                                          .order_by(GstDocumentDetail.id))).scalars())
    names = await user_names(session, {x.created_by for x in details})
    return DocumentPrint(
        document=(await rows_out(session, [d]))[0],
        invoice=saved_invoice(d) if "invoice" in d.snapshot else None, paper=d.snapshot.get("paper"),
        settings=print_settings.parse(SALE_INVOICE, d.snapshot["settings"]),
        settings_version=d.snapshot["settings_version"], has_logo=bool(file_key(d, "logo")),
        has_heading_artwork=bool(file_key(d, "heading")), has_watermark=bool(file_key(d, "watermark")),
        details=[DetailOut(party_address=x.party_address, state=STATES.get(x.party_state_code, ""), reason=x.reason,
                           created_at=x.created_at, created_by_name=names.get(x.created_by, "")) for x in details])


async def invoice_of_sale(session: AsyncSession, sale_id: int) -> GstDocument | None:
    """The saved tax invoice with the bill's own number, in its last revision; None for a bill without one."""
    return (await session.execute(
        select(GstDocument).join(Sale, Sale.id == GstDocument.sale_id)
        .where(GstDocument.sale_id == sale_id, GstDocument.doc_type == INV, GstDocument.doc_no == Sale.bill_no)
        .order_by(GstDocument.revision_no.desc()).limit(1))).scalar_one_or_none()


# ------------------------------------------------------------------ what may be added later
async def mark_sent(session: AsyncSession, document_id: int, user: User) -> GstDocument:
    """Whoever may change the bill, or the dealer entry, ticks that its buyer has the document."""
    d, actor = await load(session, document_id), user.id
    if not {"*", "sale:edit" if d.sale_id else "dealer_transaction:update"} & set(user.effective_permission_codes):
        raise PermissionDeniedError("You do not have permission to perform this action.")
    if d.sent_at is None:
        d.sent_at, d.sent_by = dt.datetime.now(dt.timezone.utc), actor
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="sent", entity_type=docs.ENTITY, entity_id=d.id,
                           after={"doc_no": d.doc_no, "revision_no": d.revision_no})
        await session.commit()
    return d


async def add_address(session: AsyncSession, document_id: int, address: str, state_code: str, reason: str, actor: int
                      ) -> GstDocument:
    """Decision D4: the customer's address, saved on the customer and as a dated record beside the note. The note keeps
    its number, date, amounts, month and original print."""
    d = await load(session, document_id)
    if d.doc_type not in (CN, DN) or d.party_type != "customer":
        raise ConflictError("An address can be added here only to a customer's Credit Note or Debit Note.")
    if state_code not in STATES:
        raise ValidationError("Choose the State.", details={"field_errors": {"state_code": "choose from the list"}})
    if d.party_gstin and d.party_gstin[:2] != state_code:
        raise ValidationError("The State must be the one of the customer's GSTIN.",
                              details={"field_errors": {"state_code": "does not match the GSTIN"}})
    await lock_row(session, Customer, d.party_id, "updated_at")
    c = (await session.execute(select(Customer).where(Customer.id == d.party_id)
                               .execution_options(populate_existing=True))).unique().scalar_one()
    before = {"address": c.address, "state": c.state, "state_code": c.state_code}
    row = GstDocumentDetail(document_id=d.id, party_address=address, party_state_code=state_code,
                            previous_address=d.party_address or c.address or "",
                            previous_state_code=d.party_state_code or c.state_code, reason=reason, created_by=actor)
    session.add(row)
    c.address, c.state, c.state_code, c.updated_by = address, STATES[state_code], state_code, actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type="customer", entity_id=c.id, before=before,
                       after={"address": c.address, "state": c.state, "state_code": c.state_code, "reason": reason})
    await record_audit(session, actor_user_id=actor, action="add_address", entity_type=docs.ENTITY, entity_id=d.id,
                       after={"doc_no": d.doc_no, "address": address, "state_code": state_code, "reason": reason})
    await session.commit()
    return d

