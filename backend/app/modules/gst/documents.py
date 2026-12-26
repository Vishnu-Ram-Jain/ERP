"""Issue tax documents: the one place that numbers, saves, supersedes and cancels them (GST Phase 1B, section 3).

Called inside the save of the bill, dealer entry or purchase that causes the document, just before its commit, so both
are saved or neither is. A document moves no money, stock or ledger. The number is taken last, under the month's lock
and then the series' lock, so a save that fails uses no number.
"""
import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass, field
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.gst_states import STATES
from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError
from app.core.uploads import _resolve
from app.modules.gst import notes, periods
from app.modules.gst import service as gst
from app.modules.gst.document_models import (
    ADJUSTS,
    CN,
    DN,
    DOC_CANCELLED,
    INV,
    ISSUED,
    MI,
    PV,
    SI,
    SUPERSEDED,
    GstDocument,
    GstDocumentLine,
    GstDocumentLink,
    GstDocumentSeries,
)
from app.modules.gst.notes import Line
from app.modules.print_settings import service as print_settings
from app.modules.purchases.receipts import fy_code

ENTITY = "gst_document"
LAYOUT = 1                                 # raised when the print of a saved copy changes its meaning
NO_ADDRESS = "Address: not recorded"
# Decision D4: shown, never stops anyone.
ADDRESS_WARNING = "Customer address is missing. Please update customer details for GST compliance."
TITLES = {INV: "Tax Invoice", CN: "Credit Note", DN: "Debit Note", MI: "Tax Invoice", SI: "Self-Invoice",
          PV: "Purchase Voucher"}
_ZERO = Decimal("0")


@dataclass
class PartyDetails:
    """The buyer or supplier as printed. ``address`` is empty when none is recorded; it is never made up."""
    type: str
    id: int
    name: str
    code: str = ""
    mobile: str = ""
    address: str = ""
    state_code: str | None = None
    gstin: str = ""

    @property
    def address_missing(self) -> bool:
        return not self.address or not self.state_code


@dataclass
class Related:
    """The document this one adjusts, replaces or is added to; the old number of a bill from before the register."""
    relation: str
    document_id: int | None
    no: str
    date: dt.date | None


@dataclass
class Draft:
    doc_type: str
    day: dt.date                            # the date printed on it
    transaction_date: dt.date
    party: PartyDetails
    lines: list[Line]
    tax_rate: Decimal = _ZERO
    line_originals: list[int | None] = field(default_factory=list)
    line_items: list[int | None] = field(default_factory=list)
    supply: str | None = None
    place: str | None = None
    rule: str = ""
    supply_reason: str = ""
    delivery_mode: str = "collected"
    delivery_address: str = ""
    delivery_state: str | None = None
    round_off: Decimal = _ZERO
    reverse_charge: bool = False
    gst_effective: bool = True
    supply_date: dt.date | None = None
    related: list[Related] = field(default_factory=list)
    reason_code: str = ""
    reason: str = ""
    sale_id: int | None = None
    sale_event_id: int | None = None
    dealer_transaction_id: int | None = None
    purchase_id: int | None = None
    supplier_bill_id: int | None = None
    source_version: int = 1
    source_ref: str = ""                    # the bill, entry or purchase number printed on it
    number: str | None = None               # invoices, and a new revision of any document
    revision: int = 1
    invoice: dict | None = None             # the printed invoice of a bill (sales/invoice.py)
    extra: dict = field(default_factory=dict)

    def amounts(self) -> dict[str, Decimal]:
        out = {k: money(sum((getattr(ln, k) for ln in self.lines), _ZERO)) for k in ("taxable", "cgst", "sgst", "igst")}
        # Reverse charge: the supplier is paid the value only; the tax goes to the government.
        tax = _ZERO if self.reverse_charge else out["cgst"] + out["sgst"] + out["igst"]
        return {**out, "total": out["taxable"] + tax + self.round_off}


def place_name(code: str | None) -> str:
    return f"{code}-{STATES[code]}" if code in STATES else ""


async def next_number(session: AsyncSession, doc_type: str, day: dt.date) -> tuple[str, str]:
    """The next number of a yearly series and its year, e.g. ("CN2627-00001", "2627"). The series row stays locked
    until the save ends, so two saves cannot take the same number and a failed one leaves no gap."""
    fy = fy_code(day)
    find = select(GstDocumentSeries).where(GstDocumentSeries.doc_type == doc_type, GstDocumentSeries.fy == fy
                                           ).execution_options(populate_existing=True)
    if (await session.execute(find)).scalar_one_or_none() is None:
        await periods.insert_missing(session, GstDocumentSeries, doc_type=doc_type, fy=fy)
    row = (await session.execute(find)).scalar_one()
    await lock_row(session, GstDocumentSeries, row.id, "updated_at")
    row = (await session.execute(find)).scalar_one()
    row.last_no += 1
    await session.flush()
    return f"{doc_type}{fy}-{row.last_no:05d}", fy


def digest(snapshot: dict) -> str:
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _file(key: str | None) -> dict | None:
    """An uploaded image as printed: its private key and the hash of its bytes. Uploaded files are never deleted."""
    path = _resolve(key)
    return None if path is None else {"key": key, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


async def print_copy(session: AsyncSession) -> dict:
    """Today's print settings and images, kept with the document."""
    settings, version, has_logo = await print_settings.current(session)
    art = print_settings.artwork_keys(settings)
    logo = (await print_settings.row(session)).logo_path if has_logo else None
    return {"settings": settings.model_dump(mode="json"), "settings_version": version,
            "files": {"logo": _file(logo), "heading": _file(art.heading), "watermark": _file(art.watermark)}}


def _paper(d: Draft, number: str, seller: dict, amounts: dict[str, Decimal]) -> dict:
    """What is printed on every document except a bill's own invoice."""
    def text(v) -> str | None:
        return None if v is None else str(v)
    return {
        "title": TITLES[d.doc_type], "doc_type": d.doc_type, "doc_no": number, "revision_no": d.revision,
        "document_date": str(d.day), "transaction_date": str(d.transaction_date), "source_ref": d.source_ref,
        "supply_date": text(d.supply_date), "seller": seller,
        "party": {**asdict(d.party), "state": STATES.get(d.party.state_code or "", "")},
        "address_missing": d.party.address_missing, "place_of_supply": place_name(d.place), "supply": d.supply,
        "delivery_address": d.delivery_address, "reverse_charge": d.reverse_charge, "gst_effective": d.gst_effective,
        "tax_rate": str(d.tax_rate),
        "originals": [{"relation": r.relation, "no": r.no, "date": text(r.date)} for r in d.related],
        "lines": [{"serial": n, **{k: text(v) for k, v in asdict(ln).items() if k not in ("key", "pcs")}, "pcs": ln.pcs,
                   "total": str(ln.total)} for n, ln in enumerate(d.lines, start=1)],
        **{k: str(v) for k, v in amounts.items()}, "round_off": str(d.round_off), "reason": d.reason, **d.extra}


async def issue(session: AsyncSession, d: Draft, actor: int) -> GstDocument:
    """Number and save one document. The caller holds the locks of its source and commits."""
    from app.modules.print_settings.models import SALE_INVOICE
    statutory = d.doc_type != PV
    period = periods.month_of(d.day) if statutory else None
    if period:
        await periods.lock_open(session, period)
    copy = await print_copy(session)
    if d.number is None:
        if d.doc_type == INV:
            raise ConflictError("An invoice takes its number from the bill series.")
        d.number, fy = await next_number(session, d.doc_type, d.day)
    else:
        fy = fy_code(d.day)
    amounts = d.amounts()
    if d.invoice is not None:
        body = {"invoice": {**d.invoice, "bill_no": d.number}}
    else:
        general = print_settings.parse(SALE_INVOICE, copy["settings"]).general
        body = {"paper": _paper(d, d.number, await gst.seller(session, general, d.day), amounts)}
    snapshot = {"layout": LAYOUT, **body, **copy}
    doc = GstDocument(
        doc_type=d.doc_type, doc_no=d.number, revision_no=d.revision, fy=fy, status=ISSUED, statutory=statutory,
        gst_effective=d.gst_effective, document_date=d.day, transaction_date=d.transaction_date,
        supply_date=d.supply_date, reporting_period=period, sale_id=d.sale_id, sale_event_id=d.sale_event_id,
        dealer_transaction_id=d.dealer_transaction_id, purchase_id=d.purchase_id,
        supplier_bill_id=d.supplier_bill_id, source_version=d.source_version,
        party_type=d.party.type, party_id=d.party.id, party_name=d.party.name[:200], party_gstin=d.party.gstin,
        party_address=d.party.address, party_state_code=d.party.state_code, delivery_mode=d.delivery_mode,
        delivery_address=d.delivery_address, delivery_state_code=d.delivery_state, place_of_supply=d.place,
        supply=d.supply, supply_rule=d.rule, supply_reason=d.supply_reason, reverse_charge=d.reverse_charge,
        round_off=d.round_off, reason_code=d.reason_code, reason=d.reason, snapshot=snapshot,
        snapshot_sha256=digest(snapshot), layout_version=LAYOUT, created_by=actor, **amounts)
    session.add(doc)
    await session.flush()
    originals = d.line_originals or [None] * len(d.lines)
    items = d.line_items or [ln.key or None for ln in d.lines]
    for n, (ln, original, item) in enumerate(zip(d.lines, originals, items), start=1):
        session.add(GstDocumentLine(
            document_id=doc.id, line_no=n, sale_item_id=item, original_line_id=original,
            description=ln.description[:200], hsn_code=ln.hsn, unit_code=ln.unit, quantity=ln.quantity, pcs=ln.pcs,
            gross_wt=ln.gross, net_wt=ln.net, purity=ln.purity, tax_rate=d.tax_rate, taxable=ln.taxable, cgst=ln.cgst,
            sgst=ln.sgst, igst=ln.igst))
    for r in d.related:
        session.add(GstDocumentLink(document_id=doc.id, relation=r.relation, related_document_id=r.document_id,
                                    original_no=r.no, original_date=r.date))
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="issue", entity_type=ENTITY, entity_id=doc.id,
                       after={"doc_no": doc.doc_no, "revision_no": doc.revision_no, "doc_type": doc.doc_type,
                              "period": period, "source": d.source_ref, "taxable": str(doc.taxable),
                              "tax": str(doc.cgst + doc.sgst + doc.igst), "total": str(doc.total), "reason": d.reason})
    return doc


async def supersede(session: AsyncSession, doc: GstDocument, actor: int) -> None:
    """The earlier revision stays readable. Its month must still be open."""
    if doc.reporting_period:
        await periods.lock_open(session, doc.reporting_period)
    doc.status = SUPERSEDED
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="supersede", entity_type=ENTITY, entity_id=doc.id,
                       before={"status": ISSUED}, after={"status": SUPERSEDED, "doc_no": doc.doc_no,
                                                         "revision_no": doc.revision_no})


async def cancel(session: AsyncSession, doc: GstDocument, reason: str, actor: int) -> None:
    """The number stays in the register with the reason, the user and the time."""
    if doc.reporting_period:
        await periods.lock_open(session, doc.reporting_period)
    doc.status, doc.cancelled_by, doc.cancel_reason = DOC_CANCELLED, actor, reason
    doc.cancelled_at = dt.datetime.now(dt.timezone.utc)
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="cancel", entity_type=ENTITY, entity_id=doc.id,
                       before={"status": ISSUED}, after={"status": DOC_CANCELLED, "doc_no": doc.doc_no, "reason": reason})


@dataclass
class Standing:
    """What the invoices of one bill or silver entry still stand for, after their notes."""
    issued: list[notes.Issued]
    current: GstDocument | None                # the invoice of the running month
    documented: Decimal                        # the total of every document of an ended month
    originals: dict[int | None, Related]
    dates: dict[int | None, dt.date]


def note_line(row, **amounts) -> Line:
    return Line(key=row.sale_item_id or 0, description=row.description, hsn=row.hsn_code, unit=row.unit_code,
                quantity=row.quantity, pcs=row.pcs, gross=row.gross_wt, net=row.net_wt, purity=row.purity, **amounts)


async def standing(session: AsyncSession, documents: list[GstDocument], doc_type: str, today: dt.date) -> Standing:
    """``documents``: every document of the source, oldest first. ``doc_type``: its invoices (INV or MI)."""
    live = [d for d in documents if d.status == ISSUED]
    lines = await lines_of(session, [d.id for d in live])
    changed: dict[int, list] = {}
    for d in live:
        for ln in lines[d.id] if d.doc_type in (CN, DN) else []:
            if ln.original_line_id is not None:
                changed.setdefault(ln.original_line_id, []).append((1 if d.doc_type == DN else -1, ln))
    month = periods.month_of(today)
    s = Standing([], None, _ZERO, {}, {})
    newest: dict[int, int] = {}
    for d in live:
        if d.doc_type != doc_type:
            continue
        running = d.reporting_period >= month
        s.current = d if running else s.current
        s.originals[d.id] = Related(ADJUSTS, d.id, d.doc_no, d.document_date)
        s.dates[d.id] = d.document_date
        for ln in lines[d.id]:
            left = {k: getattr(ln, k) + sum((sign * getattr(x, k) for sign, x in changed.get(ln.id, [])), _ZERO)
                    for k in ("taxable", *notes.TAXES)}
            newest[ln.sale_item_id or 0] = len(s.issued)
            s.issued.append(notes.Issued(note_line(ln, **left), d.id, ln.id, running))
    for n, i in enumerate(s.issued):
        i.active = newest[i.line.key] == n
    s.documented = sum(((-1 if d.doc_type == CN else 1) * d.total for d in live
                        if d.doc_type in (doc_type, CN, DN) and d is not s.current), _ZERO)
    return s


async def lines_of(session: AsyncSession, document_ids) -> dict[int, list[GstDocumentLine]]:
    out: dict[int, list[GstDocumentLine]] = {i: [] for i in document_ids}
    if out:
        for ln in (await session.execute(select(GstDocumentLine).where(GstDocumentLine.document_id.in_(list(out)))
                                         .order_by(GstDocumentLine.document_id, GstDocumentLine.line_no))).scalars():
            out[ln.document_id].append(ln)
    return out
