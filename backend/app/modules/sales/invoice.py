"""The customer invoice of a saved bill (Sales Stage 3).

Built only from the bill's own copies (snapshots): nothing is recalculated, and later changes
to masters, pieces, purchases or print settings never alter the amounts. The model has NO
internal cost field (Purchase Value, purchase rates or MC, markup): those values are never
read here, so they cannot reach a printed bill for anyone, Admin included.
"""
import datetime as dt
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_tz
from app.modules.gst.documents import place_name
from app.modules.sales import service
from app.modules.sales.models import ACTIVE, EV_CANCEL, Sale, SaleEvent, SaleItem, is_revision
from app.modules.sales.schemas import (
    InvoiceExchange,
    InvoiceLine,
    InvoiceOut,
    InvoiceParty,
    InvoicePayment,
    InvoiceSeller,
)

if TYPE_CHECKING:
    from app.modules.gst.documents import Draft

_ZERO = Decimal("0")


async def build(session: AsyncSession, sale_id: int) -> InvoiceOut:
    s = await service.load(session, sale_id)
    seller = s.seller or {}
    events = await service.events_of(session, s.id)
    lines = [_line(n, i) for n, i in enumerate(_printed_items(s, events), start=1)]
    exchange = [InvoiceExchange(
        serial=x.line_no, own_product=x.own_product,
        description=(f"Our product {x.tag_number}" if x.own_product else
                     " / ".join(v for v in (x.category_name, x.subcategory_name) if v) or "Old silver"), gross_wt=x.gross_wt, less_wt=x.less_wt, net_wt=x.net_wt, purity_pct=x.purity_pct,
        rate_per_g=x.rate_per_g, value=x.value) for x in s.old_silver]
    payments = [InvoicePayment(date=e.event_date, kind=p.kind, mode=p.mode, amount=p.amount,
                               reference=p.reference or "")
                for p, e in await service.payments_of(session, s.id)]
    edits = [e for e in events if is_revision(e)]
    return InvoiceOut(
        bill_no=s.bill_no, bill_date=s.bill_date, bill_time=_saved_at(s.created_at), status=s.status, cancelled_at=s.cancelled_at,
        revised_on=edits[-1].event_date if edits else None,
        party_type=s.party_type, b2b=s.b2b, supply=s.supply,
        seller=InvoiceSeller(name=seller.get("name", ""), address=seller.get("address", ""),
                             gstin=seller.get("gstin", ""), trade_name=seller.get("trade_name", ""),
                             registered_address=seller.get("registered_address", ""), issued_from=seller.get("issued_from", ""),
                             state_code=seller.get("state_code", "")),
        buyer=InvoiceParty(name=s.party_name, code=s.party_code, mobile=s.party_mobile, address=s.party_address,
                           state=s.party_state, gstin=s.buyer_gstin),
        employee_name=s.employee_name or "", silver_rate=s.silver_rate, cgst_rate=s.cgst_rate, sgst_rate=s.sgst_rate, igst_rate=s.igst_rate,
        lines=lines, exchange=exchange, payments=payments, subtotal=s.subtotal, line_discount=s.line_discount,
        bill_discount=s.bill_discount, taxable_value=s.taxable_value, cgst=s.cgst, sgst=s.sgst, igst=s.igst,
        bill_total=s.bill_total, exchange_value=s.exchange_value, net_payable=s.net_payable,
        exchange_excess=s.exchange_excess, amount_paid=s.amount_paid, credit_used=s.credit_used,
        amount_due=s.amount_due, due_date=s.due_date, excess_settlement=s.excess_settlement,
        excess_payout_mode=s.excess_payout_mode, payment_status=s.payment_status, delivery_status=s.delivery_status,
        order_no=(await service.order_nos(session, [s.order_id])).get(s.order_id, ""), order_advance=s.order_advance,
        scheme_paid=s.scheme_paid, scheme_ref=await _scheme_ref(session, s),
        repair_charge=s.repair_charge, repair_summary=await service.repair_summary(session, s),
        repair_code=next((t["code"] for t in s.taxes or [] if t.get("code")), ""))


def _line(n: int, i: SaleItem) -> InvoiceLine:
    return InvoiceLine(
        serial=n, tag=i.tag_number, category=i.category_name, description=i.subcategory_name or i.item_name,
        hsn=i.hsn_code, purity=i.purity, pcs=i.pcs, gross_wt=i.gross_wt, net_wt=i.net_wt, rate=i.line_rate,
        silver_rate=i.silver_rate,
        wastage=i.wastage, wastage_type=i.wastage_type, wastage_wt=i.wastage_wt, sale_mc=i.sale_mc,
        mc_type=i.mc_type, mc_value=i.mc_value, pricing=i.pricing, sale_value=i.sale_value,
        discount=i.discount_amount, amount=i.line_value, delivered=i.delivered, order_price=i.order_price)


async def of_document(session: AsyncSession, sale: Sale, d: "Draft", *, whole: bool) -> InvoiceOut:
    """What the tax invoice ``d`` prints (GST Phase 1B). ``whole``: it covers the bill as it is. Otherwise only its own
    lines, with the values it is issued for; payments are on the bill it was added to."""
    inv = await build(session, sale.id)
    by_relation = {r.relation: r.no for r in d.related}
    fields = dict(revision_no=d.revision, place_of_supply=place_name(d.place), delivery_address=d.delivery_address,
                  supply_date=d.supply_date, round_off=d.round_off, added_to=by_relation.get("added_to", ""),
                  replaces=", ".join(r.no for r in d.related if r.relation == "replaces"))
    if whole:
        return inv.model_copy(update=fields)
    items = {i.id: i for i in sale.items}
    lines = []
    for ln in d.lines:
        if ln.key:
            i = items[ln.key]
            lines.append(_line(len(lines) + 1, i).model_copy(update={
                "amount": ln.taxable, "discount": max(i.sale_value - ln.taxable, _ZERO), "hsn": ln.hsn}))
    a = d.amounts()
    shown = sum((x.discount for x in lines), _ZERO)
    return inv.model_copy(update={
        **fields, "bill_no": d.number, "bill_date": d.day, "bill_time": "",
        "revised_on": inv.revised_on if d.revision > 1 else None,
        "lines": lines, "exchange": [], "payments": [], "subtotal": a["taxable"] + shown, "line_discount": shown,
        "bill_discount": _ZERO, "taxable_value": a["taxable"], "cgst": a["cgst"], "sgst": a["sgst"], "igst": a["igst"],
        "bill_total": a["total"], "exchange_value": _ZERO, "net_payable": a["total"], "exchange_excess": _ZERO,
        "amount_paid": _ZERO, "credit_used": _ZERO, "amount_due": _ZERO, "due_date": None, "excess_settlement": "",
        "excess_payout_mode": "", "order_advance": _ZERO, "scheme_paid": _ZERO, "scheme_ref": "",
        **({} if any(not ln.key for ln in d.lines) else {"repair_charge": None, "repair_summary": "", "repair_code": ""})})


def _printed_items(s: Sale, events: list[SaleEvent]) -> list[SaleItem]:
    """The items on the bill, as its totals count them. An active bill: the lines still on it (a bill
    edit may have taken some off). A cancelled bill: the lines it had when it was cancelled. Cancelling
    makes every line inactive, so they are read from the pieces its cancel event returned to stock; an
    item taken off and added again has two lines, and the later one is the line cancelled."""
    if s.status == ACTIVE:
        return [i for i in s.items if i.is_active]
    returned = next((e.details.get("restored") for e in events if e.kind == EV_CANCEL and e.details), None)
    if returned is None:
        return list(s.items)
    last = {i.product_id: i.id for i in s.items}       # items come in line order
    kept = {last.get(x["product_id"]) for x in returned}
    return [i for i in s.items if i.id in kept]


def _saved_at(created) -> str:
    """The time the bill was saved, in the shop's time zone, e.g. "1:27 PM" (empty when unknown)."""
    if created is None:
        return ""
    aware = created if created.tzinfo else created.replace(tzinfo=dt.timezone.utc)      # stored in UTC
    local = aware.astimezone(business_tz())
    return f"{local.hour % 12 or 12}:{local.minute:02d} {'AM' if local.hour < 12 else 'PM'}"


async def _scheme_ref(session: AsyncSession, s) -> str:
    if not s.scheme_paid:
        return ""
    from app.modules.schemes import redemption
    on = await redemption.on_bill(session, s.id)
    return f"{on['disb_no']} / {on['chit_no']}" if on else ""
