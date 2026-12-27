"""Purchases under the GST register (Phase 1B, sections 3.9 and 4): the setting kept with a purchase, and the
Self-Invoice of a reverse charge purchase.

Under reverse charge the dealer charges no GST and the shop pays it to the government. The Self-Invoice only states that
tax: the dealer's balance, the purchase figures and the stock stay as they are. It follows the purchase while its month
runs. Afterwards it stays as issued, and a later difference is listed as an exception for the accountant: how it must be
corrected is not verified (the statutory list, point 18).
"""
import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import business_today
from app.common.money import money
from app.core.exceptions import ValidationError
from app.modules.dealers.models import Dealer
from app.modules.gst import documents as docs
from app.modules.gst import metal, options, periods, sale_documents, supply
from app.modules.gst import service as gst
from app.modules.gst.document_models import ISSUED, REVERSE_CHARGE, SI, GstDocument
from app.modules.gst.notes import Line
from app.modules.hsn_codes.models import HsnCode
from app.modules.itc.amounts import Tax
from app.modules.product_categories.models import ProductCategory
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.purchases import pricing
from app.modules.purchases.models import STATUS_POSTED, Purchase

_ZERO = Decimal("0")


async def problems(session: AsyncSession, p: Purchase, *, posting: bool) -> list[str]:
    """What the GST settings require of a purchase that is saved, posted or amended."""
    day = p.transaction_date or business_today()
    out = []
    two = p.metal_two_supply if p.status == STATUS_POSTED else await metal.two_supply(session, day)
    grams = bool((pricing.settles(p.txn_adjust_type) or ("",))[0])
    if two and grams and p.tax_basis == pricing.TAX_BASIS_CHARGES:
        out.append("The Tax Basis must be Whole Purchase: silver settlement counts as two sales, so the dealer's invoice "
                   "has GST on the full value")
    if not p.reverse_charge:
        return out
    if pricing.tax_selected(p):
        out.append("Under reverse charge the dealer charges no GST: clear the Tax Details")
    if await _current(session, p) is None and not await options.is_on(session, REVERSE_CHARGE, day):
        out.append("Reverse charge is switched off (Settings → GST → Options)")
    elif posting and not out:
        out += await _rate_problems(session, p, day)
    return out


async def _by_id(session: AsyncSession, model, column, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return dict((await session.execute(select(model.id, column).where(model.id.in_(ids)))).all()) if ids else {}


async def _codes(session: AsyncSession, p: Purchase) -> dict[int, str]:
    return await _by_id(session, HsnCode, HsnCode.hsn_code, {i.hsn_id for i in p.active_items})


async def _rates(session: AsyncSession, p: Purchase, day: dt.date) -> dict[str, object]:
    return {c: await gst.rate_on(session, c, day) for c in set((await _codes(session, p)).values())}


async def _rate_problems(session: AsyncSession, p: Purchase, day: dt.date) -> list[str]:
    rates = await _rates(session, p, day)
    if any(not i.hsn_id for i in p.active_items) or None in rates.values():
        return ["Reverse charge needs an HSN code with a GST rate on every line"]
    if len({r.rate for r in rates.values()}) > 1:
        return ["Reverse charge needs one GST rate for the whole purchase: enter goods of another rate on their own purchase"]
    return []


async def _current(session: AsyncSession, p: Purchase) -> GstDocument | None:
    if p.id is None:
        return None
    return (await session.execute(select(GstDocument).where(
        GstDocument.purchase_id == p.id, GstDocument.doc_type == SI, GstDocument.status == ISSUED))).scalar_one_or_none()


async def _draft(session: AsyncSession, p: Purchase, day: dt.date) -> docs.Draft:
    dealer = await session.get(Dealer, p.dealer_id)
    party = sale_documents.dealer_party(dealer)
    reg = await gst.registration_on(session, day)
    if reg is None:
        raise ValidationError("The shop's GST registration is not entered, so the Self-Invoice cannot be made. "
                              "Nothing was saved.")
    # Goods the shop receives: the State they come from, against the shop's own.
    kind = supply.INTRA if (party.state_code or reg.state_code) == reg.state_code else supply.INTER
    codes, rates = await _codes(session, p), await _rates(session, p, day)
    rate = Decimal(next(iter(rates.values())).rate)
    names = await _by_id(session, ProductCategory, ProductCategory.name, {i.category_id for i in p.active_items})
    subs = await _by_id(session, ProductSubcategory, ProductSubcategory.name, {i.subcategory_id for i in p.active_items})
    lines = []
    for i in p.active_items:
        code = codes[i.hsn_id]
        value = money(i.sub_total)
        unit = rates[code].unit_code or "GMS"
        weight = Decimal(i.gross_wt or 0)
        tax = ({"igst": money(value * rate / 100)} if kind == supply.INTER
               else dict.fromkeys(("cgst", "sgst"), money(value * rate / 200)))
        name = " · ".join(x for x in (names.get(i.category_id), subs.get(i.subcategory_id)) if x)
        lines.append(Line(key=0, description=name or "Goods purchased", hsn=code, unit=unit, pcs=int(i.pcs or 0),
                          quantity=Decimal(int(i.pcs or 0)) if unit in ("PCS", "NOS") else weight / 1000 if unit == "KGS" else weight,
                          taxable=value, gross=weight, net=Decimal(i.net_wt or 0), purity=i.purity, **tax))
    return docs.Draft(doc_type=SI, day=day, transaction_date=p.transaction_date, party=party, lines=lines,
                      line_items=[None] * len(lines), tax_rate=rate, supply=kind, place=reg.state_code, rule=supply.DEALER,
                      reverse_charge=True, purchase_id=p.id, source_ref=p.receipt_no,
                      extra={"supplier_invoice_no": p.invoice_no or "",
                             "supplier_invoice_date": str(p.supplier_invoice_date or "")})


async def figures(session: AsyncSession, p: Purchase) -> tuple[Decimal, Tax] | None:
    """The value and GST its Self-Invoice states; None when the issued one belongs to a month that has ended."""
    old = await _current(session, p)
    if old is not None and periods.ended(old.reporting_period):
        return None
    a = (await _draft(session, p, business_today())).amounts()
    return a["taxable"], Tax(a["cgst"], a["sgst"], a["igst"])


async def _same(session: AsyncSession, old: GstDocument, d: docs.Draft) -> bool:
    def key(lines) -> list[tuple]:
        return [(ln.description, ln.quantity, ln.pcs, ln.taxable, ln.cgst, ln.sgst, ln.igst) for ln in lines]
    rows = (await docs.lines_of(session, [old.id]))[old.id]
    was = old.snapshot["paper"]
    return (key(rows) == key(d.lines) and [r.hsn_code for r in rows] == [ln.hsn for ln in d.lines]
            and (old.supply, old.party_gstin, old.party_name) == (d.supply, d.party.gstin, d.party.name)
            and all(was.get(k) == v for k, v in d.extra.items()))


async def sync(session: AsyncSession, p: Purchase, actor: int, *, reason: str = "") -> None:
    """After a purchase was posted, amended or cancelled (its locks held): its Self-Invoice for the running month."""
    old = await _current(session, p)
    wanted = p.reverse_charge and p.status == STATUS_POSTED
    if old is None and not wanted or old is not None and periods.ended(old.reporting_period):
        return                                             # stays as issued; the difference is an exception
    d = await _draft(session, p, old.document_date if old is not None else business_today()) if wanted else None
    await follow(session, old, d, "purchase_id", p.id, actor, reason=reason)


async def follow(session: AsyncSession, old: GstDocument | None, d: docs.Draft | None, source: str, source_id: int, actor: int, *,
                 reason: str = "") -> None:
    """Issue, revise or cancel the Self-Invoice of one source. ``d``: as it should be now; None = none any more."""
    if d is None:
        if old is not None:
            await docs.cancel(session, old, reason, actor)
        return
    if old is not None:
        if await _same(session, old, d):
            return
        d.number, d.revision, d.reason = old.doc_no, old.revision_no + 1, reason
        await docs.supersede(session, old, actor)
    d.source_version = 1 + (await session.execute(select(func.coalesce(func.max(GstDocument.source_version), 0)).where(
        getattr(GstDocument, source) == source_id))).scalar_one()
    await docs.issue(session, d, actor)
