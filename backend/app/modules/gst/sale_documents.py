"""The tax documents of a bill: its invoice, revisions, credit and debit notes, added invoices and Purchase Voucher
(GST Phase 1B, sections 3.2 to 3.6 and 3.14).

``sales`` calls four steps, each inside its own save and locks: ``check_new`` and ``on_created`` for a new bill,
``before`` and ``on_changed`` around an edit, cancellation or correction. ``preview`` uses the same figures and writes
nothing. Before the register's start date none of them does anything.
"""
import datetime as dt
from dataclasses import dataclass, replace
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.gst_states import code_of
from app.common.money import money
from app.core.exceptions import ConflictError, ValidationError
from app.modules.customers.models import Customer
from app.modules.dealers.models import Dealer
from app.modules.gst import documents as docs
from app.modules.gst import imports, notes, options, periods, supply
from app.modules.gst import service as gst
from app.modules.gst.document_models import (
    ADDED_TO,
    ADJUSTS,
    CN,
    DN,
    INV,
    ISSUED,
    PV,
    REPLACES,
    GstDocument,
)
from app.modules.gst.models import GstRate, ImportRecord
from app.modules.gst.reference import REPAIR_CODE
from app.modules.instance import numbers
from app.modules.sales.models import CANCELLED, CUSTOMER, K_PAYOUT, Sale, SaleEvent, SaleItem, SalePayment

_ZERO = Decimal("0")
CASH = "Cash"
# A consumer's bill of this taxable value needs the buyer's address and State on the invoice (CGST Rule 46(e)).
ADDRESS_FROM = Decimal("50000")
ADDRESS_NEEDED = (f"A bill of {ADDRESS_FROM:,.0f} or more needs the customer's address and State on the invoice. Add them "
                  "to the customer and save again.")
# gst_documents.reason_code
R_EDIT, R_CANCEL, R_CORRECT, R_ADDED = "edit", "cancel", "correction", "added_item"
EXCLUDED = "gst_excluded"                      # audit action: saved while the register was switched off


@dataclass
class Before:
    """A bill's documents and what is left of each issued line, read under the bill's lock before it changes."""
    today: dt.date
    shop: str                                 # the shop's State
    gstin: str                                # the buyer's, before the change
    issued: list[notes.Issued]
    invoice: GstDocument | None               # the invoice of the running month
    voucher: GstDocument | None
    documented: Decimal                       # the total of every document of an ended month
    originals: dict[int | None, docs.Related]
    dates: dict[int | None, dt.date]


@dataclass
class PlannedDocument:
    """One line of "what this will issue", shown before saving."""
    kind: str                                 # invoice | revision | credit_note | debit_note | cancelled | voucher
    text: str
    number: str = ""
    taxable: Decimal = _ZERO
    tax: Decimal = _ZERO
    total: Decimal = _ZERO


async def active(session: AsyncSession, day: dt.date | None = None) -> bool:
    return await options.register_active(session, day or business_today())


# ------------------------------------------------------------------ party
async def party_details(session: AsyncSession, party_type: str, party_id: int, *, name: str | None = None,
                        code: str | None = None, gstin: str = "") -> docs.PartyDetails:
    """The buyer as recorded today. The address counts as recorded only when its own line is filled in."""
    if party_type == CUSTOMER:
        c = (await session.execute(select(Customer).where(Customer.id == party_id)
                                   .execution_options(populate_existing=True))).unique().scalar_one()
        address = ", ".join(x for x in (c.address, c.city, c.district, c.state, c.pincode) if x) if (
            c.address or "").strip() else ""
        return docs.PartyDetails(CUSTOMER, c.id, name or c.name, code or c.code or "", c.mobile or "", address,
                                 (gstin[:2] if gstin else None) or c.state_code or code_of(c.state), gstin)
    d = (await session.execute(select(Dealer).where(Dealer.id == party_id)
                               .execution_options(populate_existing=True))).unique().scalar_one()
    return dealer_party(d, name=name, gstin=gstin)


async def party_of(session: AsyncSession, sale: Sale) -> docs.PartyDetails:
    return await party_details(session, sale.party_type,
                               sale.customer_id if sale.party_type == CUSTOMER else sale.dealer_id,
                               name=sale.party_name, code=sale.party_code, gstin=sale.buyer_gstin)


def dealer_party(d: Dealer, *, name: str | None = None, gstin: str | None = None) -> docs.PartyDetails:
    gstin = (d.gstin_number or "").strip().upper() if gstin is None else gstin
    address = ", ".join(x for x in (d.address1, d.address2, d.landmark, d.district, d.state, d.pincode) if x) if (
        d.address1 or "").strip() else ""
    return docs.PartyDetails("dealer", d.id, name or d.name, d.short_code or "", d.contact_number or "", address,
                             (gstin[:2] if gstin else None) or d.state_code or code_of(d.state), gstin)


# ------------------------------------------------------------------ a new bill
async def check_date(session: AsyncSession, day: dt.date, what: str = "bill") -> None:
    """Owner decision 36: a date in an earlier month is refused once the register has started."""
    today = business_today()
    if periods.ended(periods.month_of(day), today) and await active(session, today):
        raise ValidationError(f"The {what} date is in an earlier month. Choose a date in {today:%B %Y}. Nothing was saved.",
                              details={"field_errors": {f"{'bill' if what == 'bill' else 'txn'}_date":
                                                        "must be in the current month"}})


@dataclass
class SupplyChoice:
    buyer_state: str | None
    delivery_mode: str | None = None
    delivery_address: str = ""
    delivery_state: str | None = None
    rule: str = ""
    reason: str = ""


async def check_supply(session: AsyncSession, day: dt.date, *, supply_type: str, party, gstin: str, repair: bool,
                       delivery_mode: str | None, delivery_address: str, delivery_state: str | None, reason: str,
                       errors: dict[str, str]) -> SupplyChoice | None:
    """The tax type against the place-of-supply rule (section 3.6). Another type needs a reason."""
    if not await active(session, day):
        return None
    reg = await gst.registration_on(session, day)
    if reg is None:
        return None                               # refused by gst.seller with its own message
    model, pid = (Customer, party.id) if party.type == CUSTOMER else (Dealer, party.id)
    state_code, state = (await session.execute(select(model.state_code, model.state).where(model.id == pid))).one()
    buyer_state = (gstin[:2] if gstin else None) or state_code or code_of(state)
    mode = delivery_mode or supply.COLLECTED
    if mode != supply.COLLECTED:
        if not delivery_state:
            errors["delivery_state_code"] = "Choose the State the goods are sent to."
        if not delivery_address.strip():
            errors["delivery_address"] = "Enter the address the goods are sent to."
        if errors:
            return None
    s = supply.suggest(reg.state_code, gstin=gstin, buyer_state=buyer_state, delivery_mode=mode,
                       delivery_state=delivery_state, repair=repair)
    names = {supply.INTRA: "CGST + SGST", supply.INTER: "IGST"}
    if s.supply != supply_type and len(reason.strip()) < 5:
        errors["supply_reason"] = (f"This sale should have {names[s.supply]}. To save it with {names[supply_type]}, enter "
                                   "the reason (at least 5 characters); it is shown in GST → Reconciliation.")
    if supply_type == supply.INTER and supply.place_of(supply_type, reg.state_code, gstin=gstin, buyer_state=buyer_state,
                                                       delivery_state=delivery_state) is None:
        errors["supply"] = "An IGST bill needs the other State: enter the customer's State or where the goods are sent."
    return SupplyChoice(buyer_state, mode, delivery_address.strip(), delivery_state, s.rule,
                        reason.strip() if s.supply != supply_type else "")


async def check_new(session: AsyncSession, day: dt.date, *, party, b2b: bool, taxable: Decimal, codes: dict[str, str],
                    rate: Decimal, errors: dict[str, str]) -> None:
    """The other rules of a new bill: one GST rate per bill (owner decision 15), and the buyer's address on a large
    consumer bill."""
    if not await active(session, day):
        return
    await check_rates(session, day, codes, rate, errors)
    if not b2b and taxable >= ADDRESS_FROM:
        if (await party_details(session, party.type, party.id)).address_missing:
            errors["customer_id"] = ADDRESS_NEEDED


async def check_rates(session: AsyncSession, day: dt.date, codes: dict[str, str], rate: Decimal, errors: dict[str, str]
                      ) -> None:
    """Also for a piece an edit adds. ``codes``: field -> HSN code."""
    if not await active(session, day):
        return
    for f, code in codes.items():
        r = await gst.rate_on(session, code, day)
        if r is not None and Decimal(r.rate) != rate:
            errors[f] = (f"Code {code} has {r.rate.normalize():f}% GST, the other items {rate.normalize():f}%. Make a "
                         "separate bill for it.")


async def _invoice_address(session: AsyncSession, sale: Sale, old: GstDocument | None, r: notes.Result) -> str | None:
    """The address rule of a new bill, for the invoice an edit or a correction issues: the customer's address of today,
    when the invoice needs one and the last one did not. A Credit or Debit Note alone is never stopped (approved for
    Phase 1B): it is issued with a warning."""
    if r.invoice is None or sale.b2b or sum((ln.taxable for ln in r.invoice), _ZERO) < ADDRESS_FROM:
        return None
    if old is not None and not old.party_gstin and old.taxable >= ADDRESS_FROM:
        return None                                # it already carries the address
    party = await party_of(session, sale)
    if party.address_missing:
        raise ConflictError(ADDRESS_NEEDED)
    return party.address


async def check_cash(session: AsyncSession, party_type: str, party_id: int, day: dt.date, amount: Decimal, mode: str
                     ) -> None:
    """Owner decision 37: cash paid out for old silver, per party and day, up to the limit set in Settings → GST."""
    if amount <= 0 or mode != CASH or (limit := await options.cash_limit(session, day)) is None:
        return
    who = Sale.customer_id == party_id if party_type == CUSTOMER else Sale.dealer_id == party_id
    paid = (await session.execute(
        select(func.coalesce(func.sum(SalePayment.amount), 0)).join(SaleEvent, SalePayment.event_id == SaleEvent.id)
        .join(Sale, SalePayment.sale_id == Sale.id)
        .where(who, Sale.status != CANCELLED, SalePayment.kind == K_PAYOUT, SalePayment.mode == CASH,
               SaleEvent.event_date == day))).scalar_one()
    if money(paid) + amount > limit:
        already = f" {money(paid):,.2f} was already paid on {day:%d-%m-%Y}." if paid else ""
        raise ValidationError(
            f"Cash for old silver is limited to {limit:,.2f} per person in a day.{already} Pay it by UPI or bank transfer, "
            "or keep it as credit. Nothing was saved.",
            details={"field_errors": {"excess_payout_mode": "above the daily cash limit"}})


# ------------------------------------------------------------------ the bill as document lines
async def _unit(session: AsyncSession, code: str, day: dt.date, cache: dict[str, str]) -> str:
    if code not in cache:
        r: GstRate | None = await gst.rate_on(session, code, day)
        cache[code] = (r.unit_code if r is not None else "") or "GMS"      # goods sold by weight unless the code says so
    return cache[code]


def _quantity(unit: str, net: Decimal, pcs: int) -> Decimal:
    return Decimal(pcs) if unit in ("PCS", "NOS") else net / 1000 if unit == "KGS" else net


async def _line(session, key: int, item, code: str, value: Decimal, day: dt.date, cache) -> notes.Line:
    """``item``: a sale line, or a piece an edit would add."""
    net, unit = Decimal(item.net_wt or 0), await _unit(session, code, day, cache)
    sub = getattr(item, "subcategory_name", None)
    if sub is None:
        sub = item.subcategory.name if item.subcategory else ""
    name = sub or getattr(item, "item_name", None) or getattr(item, "name", "") or "Silver"
    purity = item.purity if isinstance(item, SaleItem) else (item.purity.value if item.purity else None)
    return notes.Line(key=key, description=f"{name} ({item.tag_number})", hsn=code, unit=unit,
                      quantity=_quantity(unit, net, int(item.pcs or 1)), pcs=int(item.pcs or 1), taxable=money(value),
                      gross=Decimal(item.gross_wt or 0), net=net, purity=None if purity is None else Decimal(purity))


def _rates(sale: Sale) -> dict[str, Decimal]:
    return {t: Decimal(getattr(sale, f"{t}_rate")) for t in notes.TAXES}


async def bill_of(session: AsyncSession, sale: Sale) -> notes.Bill:
    """The saved bill as it is now; no lines and no value once it is cancelled."""
    rates = _rates(sale)
    if sale.status == CANCELLED:
        return notes.Bill([], _ZERO, _ZERO, _ZERO, _ZERO, rates)
    if sale.repair_charge is not None:
        lines = [_repair_line(sale)]
    else:
        items = (await session.execute(select(SaleItem).where(SaleItem.sale_id == sale.id, SaleItem.is_active.is_(True))
                                       .order_by(SaleItem.line_no).execution_options(populate_existing=True))
                 ).unique().scalars().all()
        cache: dict[str, str] = {}
        lines = [await _line(session, i.id, i, i.hsn_code, i.line_value, sale.bill_date, cache) for i in items]
        _settle(lines, money(sale.taxable_value))
    return notes.Bill(lines, money(sale.cgst), money(sale.sgst), money(sale.igst), money(sale.bill_total), rates)


def _repair_line(sale: Sale) -> notes.Line:
    code = next((t["code"] for t in sale.taxes or [] if t.get("code")), REPAIR_CODE)
    return notes.Line(key=0, description="Repair charges", hsn=code, unit="NA", quantity=Decimal(1), pcs=0,
                      taxable=money(sale.taxable_value))


def _settle(lines: list[notes.Line], taxable: Decimal) -> None:
    """The lines must add up to the bill's taxable value; a leftover paisa belongs to the largest line."""
    rest = taxable - sum((ln.taxable for ln in lines), _ZERO)
    if rest and lines:
        big = max(lines, key=lambda ln: ln.taxable)
        if abs(rest) > notes.SMALL or big.taxable + rest < 0:
            raise ConflictError("The lines of this bill do not add up to its taxable value, so no tax document can be made. "
                                "Nothing was saved.")
        big.taxable += rest


async def planned_bill(session: AsyncSession, sale: Sale, p) -> notes.Bill:
    """The bill an edit would leave (``sales.edit.Plan``): the same lines ``bill_of`` gives after the save."""
    if sale.repair_charge is not None:
        lines = [replace(_repair_line(sale), taxable=money(p.t.taxable))]
    else:
        cache: dict[str, str] = {}
        values = [v for _, v in p.shares]
        lines = [await _line(session, i.id, i, i.hsn_code, v, sale.bill_date, cache) for i, v in zip(p.keep, values)]
        lines += [await _line(session, -n, a.product, a.hsn, v, sale.bill_date, cache)
                  for n, (a, v) in enumerate(zip(p.added, values[len(p.keep):]), start=1)]
        _settle(lines, money(p.t.taxable))
    return notes.Bill(lines, money(p.t.cgst), money(p.t.sgst), money(p.t.igst), money(p.t.bill_total), _rates(sale))


# ------------------------------------------------------------------ the documents of a bill
async def documents_of(session: AsyncSession, sale_id: int) -> list[GstDocument]:
    return list((await session.execute(select(GstDocument).where(GstDocument.sale_id == sale_id)
                                       .order_by(GstDocument.id).execution_options(populate_existing=True))).scalars())


async def before(session: AsyncSession, sale: Sale, today: dt.date | None = None) -> Before | None:
    """What was issued for the bill so far; None while the register has not started. Also None for a bill saved while it was
    switched off: its one invoice comes later, as the bill is then (``missed_invoices``)."""
    today = today or business_today()
    if not await active(session, today):
        return None
    every = await documents_of(session, sale.id)
    if not any(d.doc_type == INV for d in every) and await active(session, sale.bill_date) and not await _imported(session, sale.id):
        return None
    s = await docs.standing(session, every, INV, today)
    total = s.documented
    if sale.bill_no not in {d.doc_no for d in every if d.doc_type == INV}:
        # A bill from before the register: its own invoice was never issued here.
        await _old_bill(session, sale, s.issued, s.originals, s.dates)
        total = money(sale.bill_total) - (s.current.total if s.current is not None else _ZERO)
    shop = (sale.seller or {}).get("state_code") or ""
    if not shop:                              # a bill from before the registration was entered
        reg = await gst.registration_on(session, today)
        shop = reg.state_code if reg is not None else ""
    voucher = next((d for d in every if d.doc_type == PV and d.status == ISSUED), None)
    return Before(today, shop, sale.buyer_gstin, s.issued, s.current, voucher, total, s.originals, s.dates)


async def _imported(session: AsyncSession, sale_id: int) -> ImportRecord | None:
    return (await session.execute(select(ImportRecord).where(ImportRecord.entity_type == "sale", ImportRecord.entity_id == sale_id))
            ).scalar_one_or_none()


async def _old_bill(session: AsyncSession, sale: Sale, issued: list[notes.Issued], originals: dict, dates: dict) -> None:
    """The lines of a bill from before the register, from its own saved figures (section 3.14)."""
    bill = await bill_of(session, sale)
    done = {i.line.key for i in issued}
    rest = notes.Bill([ln for ln in bill.lines if ln.key not in done], *(
        getattr(bill, t) - sum((getattr(i.line, t) for i in issued), _ZERO) for t in notes.TAXES), bill.total, bill.rates)
    origin = await _imported(session, sale.id)
    issued += [notes.Issued(ln, None, None, False) for ln in notes.with_tax(rest)]
    day = (origin.source_doc_date if origin else None) or sale.bill_date
    originals[None] = docs.Related(ADJUSTS, None, (origin.source_doc_no if origin else "") or sale.bill_no, day)
    dates[None] = day


def _changes(b: Before, bill: notes.Bill, correct: bool) -> notes.Result:
    try:
        return notes.changes(b.issued, b.invoice.total if b.invoice is not None else None, bill, b.documented,
                             correct=correct)
    except notes.DocumentsDisagree as e:
        raise ConflictError(f"{e}. Nothing was saved; ask for this bill to be checked.") from None


# ------------------------------------------------------------------ issue
def _place(sale: Sale, party: docs.PartyDetails, shop: str) -> str | None:
    if not shop:
        return None
    return supply.place_of(sale.supply, shop, gstin=sale.buyer_gstin, buyer_state=sale.buyer_state_code or party.state_code,
                           delivery_state=sale.delivery_state_code)


def _draft(sale: Sale, event: SaleEvent, party: docs.PartyDetails, shop: str, doc_type: str, day: dt.date, lines,
           **kw) -> docs.Draft:
    return docs.Draft(
        doc_type=doc_type, day=day, transaction_date=sale.bill_date, party=party, branch_id=sale.branch_id, lines=lines,
        tax_rate=sum(_rates(sale).values(), _ZERO), supply=sale.supply, place=_place(sale, party, shop), rule=sale.supply_rule,
        supply_reason=sale.supply_reason, delivery_mode=sale.delivery_mode or supply.COLLECTED,
        delivery_address=sale.delivery_address, delivery_state=sale.delivery_state_code, supply_date=sale.supply_date,
        sale_id=sale.id, sale_event_id=event.id, source_version=event.event_no, source_ref=sale.bill_no, **kw)


async def _issue_invoice(session: AsyncSession, sale: Sale, event: SaleEvent, lines: list[notes.Line], day: dt.date,
                         actor: int, *, shop: str, number: str, revision: int = 1, round_off: Decimal = _ZERO, whole: bool = True,
                         related: list[docs.Related] | None = None, reason_code: str = "", reason: str = "") -> GstDocument:
    from app.modules.sales import invoice
    party = await party_of(session, sale)
    d = _draft(sale, event, party, shop, INV, day, lines, number=number, revision=revision, round_off=round_off,
               related=related or [], reason_code=reason_code, reason=reason)
    # The buyer is printed as the bill has it; the State columns say what the tax type was worked out from.
    d.party = replace(party, address=sale.party_address or party.address,
                      state_code=sale.buyer_state_code or party.state_code)
    d.invoice = (await invoice.of_document(session, sale, d, whole=whole)).model_dump(mode="json")
    return await docs.issue(session, d, actor)


async def on_created(session: AsyncSession, sale: Sale, event: SaleEvent, actor: int) -> None:
    """The invoice and the Purchase Voucher of a new bill. While the register is switched off there are none, and the audit
    log says so."""
    if not await active(session, sale.bill_date):
        return
    if await options.register_on(session):
        await issue_first(session, sale, event, actor)
        return
    await record_audit(session, actor_user_id=actor, action=EXCLUDED, entity_type="sale", entity_id=sale.id, after={
        "ref": sale.bill_no, "date": sale.bill_date.isoformat(), "taxable": str(money(sale.taxable_value)),
        "tax": str(money(sale.cgst + sale.sgst + sale.igst)), "total": str(money(sale.bill_total))})


async def issue_first(session: AsyncSession, sale: Sale, event: SaleEvent, actor: int) -> None:
    """The first documents of a bill, dated as the bill."""
    bill = await bill_of(session, sale)
    lines = notes.with_tax(bill)
    await _issue_invoice(session, sale, event, lines, sale.bill_date, actor, number=sale.bill_no,
                         shop=(sale.seller or {}).get("state_code", ""),
                         round_off=bill.total - sum((ln.total for ln in lines), _ZERO))
    await _voucher(session, sale, event, None, sale.bill_date, actor, first=True)


async def on_changed(session: AsyncSession, b: Before | None, sale: Sale, event: SaleEvent, actor: int, *,
                     reason: str, correct: bool = False) -> list[GstDocument]:
    """Issue what an edit, a cancellation or a correction of the bill needs."""
    if b is None:
        return []
    r = _changes(b, await bill_of(session, sale), correct)
    address = await _invoice_address(session, sale, b.invoice, r)
    if address is not None and address != sale.party_address:       # the bill was saved without a full address
        await record_audit(session, actor_user_id=actor, action="invoice_address", entity_type="sale", entity_id=sale.id,
                           before={"party_address": sale.party_address}, after={"party_address": address})
        sale.party_address = address
    code = R_CORRECT if correct else R_CANCEL if sale.status == CANCELLED else R_EDIT
    out: list[GstDocument] = []
    party = await party_of(session, sale)
    # Number series are locked in the same order in every save: CN, DN, PV. One Credit Note; a second one only when a
    # part of the bill is past the date until which a note lowers the tax.
    round_off = r.credit_round
    for effective in (True, False):
        group = [c for c in r.credits if (b.today <= periods.last_day_for_notes(b.dates[c.issued.document])) is effective]
        if group:
            out.append(await _note(session, b, sale, event, party, CN, group, round_off, code, reason, actor,
                                   gst_effective=effective))
            round_off = _ZERO
    if r.debits:
        out.append(await _note(session, b, sale, event, party, DN, r.debits, r.debit_round, code, reason, actor))
    if r.cancel_invoice:
        await docs.cancel(session, b.invoice, reason, actor)
        out.append(b.invoice)
    elif r.invoice is not None and b.invoice is not None:
        old, related = b.invoice, await _links(session, b.invoice.id)
        if correct:
            related += [replace(o, relation=REPLACES) for o in _originals(b, r.credits)]
        await docs.supersede(session, old, actor)
        out.append(await _issue_invoice(session, sale, event, r.invoice, old.document_date, actor, shop=b.shop, number=old.doc_no,
                                        revision=old.revision_no + 1, round_off=r.invoice_round, related=related,
                                        whole=not any(not i.current for i in b.issued), reason_code=code, reason=reason))
    elif r.invoice is not None:
        first = None if None in b.dates else min(b.dates)
        related = ([replace(o, relation=REPLACES) for o in _originals(b, r.credits)] if correct
                   else [replace(b.originals[first], relation=ADDED_TO)])
        out.append(await _issue_invoice(session, sale, event, r.invoice, b.today, actor, shop=b.shop,
                                        number=await numbers.issue(session, numbers.SALE, b.today, sale.branch_id),
                                        round_off=r.invoice_round,
                                        whole=False, related=related, reason_code=R_CORRECT if correct else R_ADDED,
                                        reason=reason))
    await _voucher(session, sale, event, b.voucher, b.today, actor, reason=reason)
    return out


def _originals(b: Before, changes: list[notes.Change]) -> list[docs.Related]:
    return [b.originals[k] for k in dict.fromkeys(c.issued.document for c in changes)]


async def _note(session: AsyncSession, b: Before, sale: Sale, event: SaleEvent, party: docs.PartyDetails, doc_type: str,
                group: list[notes.Change], round_off: Decimal, code: str, reason: str, actor: int, *,
                gst_effective: bool = True) -> GstDocument:
    """A note keeps the buyer's GSTIN, the tax type and the place of supply of the invoice it adjusts, also when the bill
    itself was corrected in this save."""
    d = _draft(sale, event, party, b.shop, doc_type, b.today, [c.line for c in group], reason_code=code, reason=reason,
               gst_effective=gst_effective, round_off=round_off, line_originals=[c.issued.line_id for c in group],
               related=_originals(b, group))
    first = next((c.issued.document for c in group if c.issued.document is not None), None)
    if first is not None:
        original = await session.get(GstDocument, first)
        d.supply, d.place, d.rule = original.supply, original.place_of_supply, original.supply_rule
        d.tax_rate = (await docs.lines_of(session, [first]))[first][0].tax_rate
        d.party = replace(party, name=original.party_name, gstin=original.party_gstin,
                          state_code=original.party_gstin[:2] or party.state_code)
    else:                                         # a bill from before the register: from the tax it was billed with
        inter = any(c.line.igst for c in group)
        if d.supply != (supply.INTER if inter else supply.INTRA):
            d.supply, d.rule = (supply.INTER, "") if inter else (supply.INTRA, "")
            d.place = None if inter else b.shop or None
        d.party = replace(party, gstin=b.gstin, state_code=b.gstin[:2] or party.state_code)
    return await docs.issue(session, d, actor)


async def _links(session: AsyncSession, document_id: int) -> list[docs.Related]:
    from app.modules.gst.document_models import GstDocumentLink
    return [docs.Related(k.relation, k.related_document_id, k.original_no, k.original_date) for k in (await session.execute(
        select(GstDocumentLink).where(GstDocumentLink.document_id == document_id).order_by(GstDocumentLink.id))).scalars()]


async def _voucher(session: AsyncSession, sale: Sale, event: SaleEvent, old: GstDocument | None, day: dt.date, actor: int,
                   *, reason: str = "", first: bool = False) -> GstDocument | None:
    """The internal Purchase Voucher of the old silver on a bill. It is never part of a return."""
    await session.refresh(sale, ["old_silver"])
    if sale.status == CANCELLED:
        if old is not None:
            await docs.cancel(session, old, reason, actor)
        return None
    if not sale.old_silver:
        return None
    paid_out = money(sale.exchange_excess) if sale.excess_settlement == "cash" else _ZERO
    extra = {"set_off": str(money(sale.exchange_value) - money(sale.exchange_excess)), "paid_out": str(paid_out),
             "payout_mode": sale.excess_payout_mode if paid_out else "",
             "kept_as_credit": str(money(sale.exchange_excess) - paid_out)}
    if old is not None and {k: old.snapshot["paper"].get(k) for k in extra} == extra:
        return None
    if old is None and not first:
        return None                                   # a bill from before the register: none is made later
    lines = [notes.Line(key=0, description=(f"Our product {x.tag_number}" if x.own_product else " / ".join(
        v for v in (x.category_name, x.subcategory_name) if v) or "Old silver"), hsn="", unit="GMS",
        quantity=Decimal(x.net_wt), pcs=1, taxable=money(x.value), gross=Decimal(x.gross_wt), net=Decimal(x.net_wt),
        purity=Decimal(x.purity_pct)) for x in sale.old_silver]
    if old is not None:
        await docs.supersede(session, old, actor)
    d = docs.Draft(doc_type=PV, day=old.document_date if old is not None else day, transaction_date=sale.bill_date,
                   party=await party_of(session, sale), branch_id=sale.branch_id, lines=lines, sale_id=sale.id,
                   sale_event_id=event.id, source_version=event.event_no, source_ref=sale.bill_no,
                   number=old.doc_no if old is not None else None,
                   revision=old.revision_no + 1 if old is not None else 1, reason=reason, extra=extra)
    return await docs.issue(session, d, actor)


# ------------------------------------------------------------------ preview
async def preview(session: AsyncSession, sale: Sale, bill: notes.Bill | None, *, issued: Before | None = None,
                  correct: bool = False) -> tuple[list[PlannedDocument], list[str]]:
    """What saving would issue, and warnings. ``bill``: after the change; None = cancelled. ``issued``: read before the
    bill was changed, when it already is."""
    b = issued or await before(session, sale)
    if b is None:
        return [], []
    r = _changes(b, bill or notes.Bill([], _ZERO, _ZERO, _ZERO, _ZERO, _rates(sale)), correct)
    await _invoice_address(session, sale, b.invoice, r)
    out = planned(r, b.invoice, "Invoice", "New tax invoice" + ("" if correct else f", added to bill {sale.bill_no}"))
    warnings = []
    if (r.credits or r.debits) and (await party_of(session, sale)).address_missing:
        warnings.append(docs.ADDRESS_WARNING)
    if b.invoice is not None and b.invoice.party_gstin and (r.invoice is not None or r.cancel_invoice):
        warnings.append(f"{sale.party_name} is a business buyer: send the changed invoice again after saving.")
    if any(b.today > periods.last_day_for_notes(b.dates[c.issued.document]) for c in r.credits):
        warnings.append("The invoice is too old for a Credit Note to lower the GST. The note is issued without GST effect.")
    return out, warnings


def planned(r: notes.Result, invoice: GstDocument | None, name: str, new: str) -> list[PlannedDocument]:
    """The documents of ``r``, as they are shown before saving."""
    out: list[PlannedDocument] = []

    def add(kind: str, text: str, lines: list[notes.Line], round_off: Decimal, number: str = "") -> None:
        taxable = sum((ln.taxable for ln in lines), _ZERO)
        total = sum((ln.total for ln in lines), _ZERO)
        out.append(PlannedDocument(kind, text, number, taxable, total - taxable, total + round_off))
    if r.credits:
        add("credit_note", "Credit Note", [c.line for c in r.credits], r.credit_round)
    if r.debits:
        add("debit_note", "Debit Note", [c.line for c in r.debits], r.debit_round)
    if r.cancel_invoice:
        out.append(PlannedDocument("cancelled", f"{name} {invoice.doc_no} is cancelled; its number is kept", invoice.doc_no,
                                   invoice.taxable, invoice.total - invoice.taxable, invoice.total))
    elif r.invoice is not None and invoice is not None:
        add("revision", f"{name} {invoice.doc_no}, revision {invoice.revision_no + 1}", r.invoice, r.invoice_round,
            invoice.doc_no)
    elif r.invoice is not None:
        add("invoice", new, r.invoice, r.invoice_round)
    return out


async def import_blocker(session: AsyncSession, sale_id: int) -> str | None:
    """An imported bill already reported elsewhere may change once notes can be issued for it (section 3.14)."""
    return await imports.blocker(session, "sale", sale_id, notes=await active(session))


async def import_guard(session: AsyncSession, sale_id: int) -> None:
    if why := await import_blocker(session, sale_id):
        raise ConflictError(why, details={"blocked": [why]})
