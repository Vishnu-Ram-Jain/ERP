"""GST on silver given to or received from a dealer, while "silver settlement as two sales" is on (GST Phase 1B,
sections 3.9 and 3.9a).

``dealer_transactions`` settles the grams and rupees and moves the Shop Metal Stock, once, exactly as before. Inside the
same save this module adds: one tax record, one dealer ledger line for the GST, and, for silver given, the Metal Invoice
(a revision, a credit or debit note when the entry is changed). It never moves silver.
"""
import datetime as dt
from dataclasses import asdict, dataclass, replace
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today, fy_code
from app.common.gst_states import STATES, code_of
from app.common.money import money
from app.core.exceptions import ConflictError, ValidationError
from app.modules.branches import service as branches
from app.modules.dealer_transactions.models import (
    ACTIVE,
    METAL_GST,
    PAY,
    DealerTransaction,
    DealerTransactionAllocation,
)
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst import documents as docs
from app.modules.gst import notes, options, periods, sale_documents, supply
from app.modules.gst import service as gst
from app.modules.gst.dealer_models import GIVEN, RECEIVED, DealerTransactionGst
from app.modules.gst.document_models import (
    ADDED_TO,
    CN,
    DN,
    ISSUED,
    METAL_TWO_SUPPLY,
    MI,
    REPLACES,
    GstDocument,
)
from app.modules.gst.reference import SILVER_CODES
from app.modules.gst.sale_documents import EXCLUDED
from app.modules.itc import register as itc_register
from app.modules.purchases.lifecycle import INVOICE_RESERVING_STATUSES, invoice_key
from app.modules.purchases.models import Purchase

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
OP_GST = "dt_gst"
COMPOSITION = "composition"                    # such a dealer may not charge GST
# The dealer's own invoice may differ from our figure by this much a tax (rounding on the invoice).
TOLERANCE = Decimal("1.00")
T, A, G = DealerTransaction, DealerTransactionAllocation, DealerTransactionGst


@dataclass
class MetalGst:
    """The GST of one version of a silver entry."""
    kind: str
    hsn: str
    unit: str
    pure: Decimal
    rate: Decimal
    tax_rate: Decimal
    supply: str
    place: str
    taxable: Decimal
    cgst: Decimal = _ZERO
    sgst: Decimal = _ZERO
    igst: Decimal = _ZERO
    round_off: Decimal = _ZERO
    invoice_no: str = ""
    invoice_date: dt.date | None = None
    open: Decimal = _ZERO                      # what no row of the entry takes: an open item of its own

    @property
    def gst(self) -> Decimal:
        return self.cgst + self.sgst + self.igst + self.round_off

    @property
    def rates(self) -> dict[str, Decimal]:
        half = self.tax_rate / 2
        return ({"cgst": _ZERO, "sgst": _ZERO, "igst": self.tax_rate} if self.supply == supply.INTER
                else {"cgst": half, "sgst": half, "igst": _ZERO})


def chosen_code(sent: str | None, saved: str) -> str | None:
    """The code of an edit: what was sent, else the saved one also when the date moves; None = the first of the two."""
    return sent or (saved if saved in SILVER_CODES else None)


def _refuse(field: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field: message}})


# ------------------------------------------------------------------ dates and the setting
async def _meant(session: AsyncSession, day: dt.date) -> bool | None:
    """Silver counts as two sales on ``day``, whether or not the register is switched on now; None before its first day."""
    if not await options.register_active(session, day):
        return None
    return await options.is_on(session, METAL_TWO_SUPPLY, day)


async def two_supply(session: AsyncSession, day: dt.date, was: bool | None = None) -> bool | None:
    """The setting saved with a new entry or purchase; None before the GST register, off while the register is switched off.
    ``was``: the one the entry has already; its Metal Invoice is corrected as usual."""
    on = await _meant(session, day)
    return on and (bool(was) or await options.register_on(session))


async def note_excluded(session: AsyncSession, txn: DealerTransaction, grams: Decimal, actor: int) -> None:
    """Silver given while the register is switched off: no Metal Invoice, and the audit log says so."""
    if (txn.direction == PAY and grams > 0 and not txn.metal_two_supply and await _meant(session, txn.txn_date)
            and not await options.register_on(session)):
        await record_audit(session, actor_user_id=actor, action=EXCLUDED, entity_type="dealer_transaction", entity_id=txn.id,
                           after={"ref": txn.txn_no, "date": txn.txn_date.isoformat(), "pure_wt": str(grams)})


async def check_dates(session: AsyncSession, on: bool | None, day: dt.date, old: dt.date | None = None) -> None:
    """Silver given: never in an earlier month or a coming day, and never moved out of a month that has ended."""
    today = business_today()
    if day == old:
        return
    if old is None or await options.register_active(session, old):
        on = on or await _meant(session, today)      # an earlier date, or a register switched off, is no way around the months
    if not on:
        return
    if day > today:
        _refuse("txn_date", "The transaction date is in the future. A Metal Invoice carries the day the silver is given.")
    await sale_documents.check_date(session, day, "transaction")
    if old is not None and periods.ended(periods.month_of(old), today):
        _refuse("txn_date", f"The silver was given in {old:%B %Y}, and that month has ended. The date stays; to correct it, "
                            "cancel this entry and enter it again.")


# ------------------------------------------------------------------ the figures
async def current(session: AsyncSession, txn_id: int, version: int) -> DealerTransactionGst | None:
    return (await session.execute(select(G).where(G.transaction_id == txn_id, G.version == version)
                                  .execution_options(populate_existing=True))).scalar_one_or_none()


def _supply(dealer: Dealer, shop: str) -> tuple[str, str]:
    """By the dealer's State (section 3.6); a dealer without one is local."""
    gstin = (dealer.gstin_number or "").strip().upper()
    place = (gstin[:2] if gstin else dealer.state_code or code_of(dealer.state)) or shop
    place = place if place in STATES else shop
    return (supply.INTRA if place == shop else supply.INTER), place


def charges_gst(dealer: Dealer) -> bool:
    return bool((dealer.gstin_number or "").strip()) and dealer.gst_reg_type != COMPOSITION


def _parts(taxable: Decimal, m: MetalGst) -> dict[str, Decimal]:
    return {t: money(taxable * r / _HUNDRED) for t, r in m.rates.items()}


async def work_out(session: AsyncSession, dealer: Dealer, direction: str, day: dt.date, p, supplier=None, *,
                   prev: DealerTransactionGst | None = None, prev_grams: bool = False, day_rate=None,
                   exclude_txn_id: int | None = None, code: str | None = None) -> MetalGst | None:
    """The GST of the silver in a validated plan ``p``; it is shared over the plan's rows (``value_by_gst``).
    ``supplier``: the dealer's invoice figures, for silver received. ``prev``: the record of the version being edited,
    when the date stays (the same supply keeps its rates). ``day_rate(day)``: the ERP's 99.9 rate of a day.
    ``code``: the HSN code chosen on the entry; without one it keeps the saved code, or takes the first of the two."""
    if p.metal_total <= 0:
        if supplier is not None:
            _refuse("supplier_gst", "The dealer's invoice is entered only when silver is received.")
        return None
    given = direction == PAY
    if given and supplier is not None:
        _refuse("supplier_gst", "The dealer's invoice is entered only when silver is received.")
    if prev is not None and code in (None, prev.hsn_code):
        hsn, tax_rate = prev.hsn_code, Decimal(prev.tax_rate)
        rate_row = await gst.rate_on(session, hsn, day)
    else:
        hsn = code or SILVER_CODES[0]
        if hsn not in SILVER_CODES:
            _refuse("hsn_code", f"Choose the code of the silver: {' or '.join(SILVER_CODES)}.")
        rate_row = await gst.rate_on(session, hsn, day)
        if rate_row is None:
            raise ValidationError(
                f"The code {hsn} has no GST rate on {day:%d-%m-%Y}. The Admin adds it in Settings → GST → GST codes and rates. "
                "Nothing was saved.", details={"field_errors": {"txn_date": "no Metal Invoice code"}})
        tax_rate = Decimal(rate_row.rate)
    reg = await gst.registration_on(session, day)
    kind_of_supply, place = _supply(dealer, reg.state_code if reg is not None else "")
    grams = sum((a["metal_by_metal"] for a in p.allocations), _ZERO)
    rupees = sum((a["value_by_metal"] for a in p.allocations), _ZERO)
    m = MetalGst(GIVEN if given else RECEIVED, hsn, (rate_row.unit_code if rate_row else "") or "GMS", p.metal_total, _ZERO,
                 tax_rate, kind_of_supply, place, _ZERO)
    r = None
    if grams:
        r = Decimal(prev.rate_per_gram) if prev is not None and prev_grams else await day_rate(session, day)
        if r is None and (given or supplier is None):
            _refuse("txn_date", f"There is no 99.9 silver rate for {day:%d-%m-%Y}. Enter the day's rate first: it is the "
                                "value of the silver for GST.")
    value = money((money(grams * r) if r is not None else _ZERO) + rupees)
    if given:
        m.taxable = value
        m.cgst, m.sgst, m.igst = _parts(value, m).values()
        m.rate = money(r) if r is not None else money(value / p.metal_total)
    else:
        await _supplier(session, dealer, day, m, supplier, value, rupees, grams, exclude_txn_id)
        m.rate = max(money(m.taxable / p.metal_total), Decimal("0.01"))
    m.rate = max(m.rate, Decimal("0.01"))
    _share(p, m)
    return m


async def _supplier(session: AsyncSession, dealer: Dealer, day: dt.date, m: MetalGst, s, value: Decimal, rupees: Decimal,
                    grams: Decimal, exclude_txn_id: int | None) -> None:
    """The figures of the dealer's own invoice; without them, the ones the ERP suggests."""
    if s is None:
        m.taxable = value
        if charges_gst(dealer):
            m.cgst, m.sgst, m.igst = _parts(value, m).values()
        return
    m.taxable, m.cgst, m.sgst, m.igst, m.round_off = (money(v) for v in (s.taxable, s.cgst, s.sgst, s.igst, s.round_off))
    m.invoice_no, m.invoice_date = s.invoice_no, s.invoice_date
    if not grams and m.taxable != rupees:
        _refuse("supplier_gst.taxable", f"The taxable value must be {rupees:,.2f}, the amount settled with silver. If the "
                                        "dealer's invoice differs, correct the silver rate first.")
    if grams and m.taxable <= rupees:
        _refuse("supplier_gst.taxable", "Enter the taxable value of the silver from the dealer's invoice.")
    tax = m.cgst + m.sgst + m.igst
    if not charges_gst(dealer):
        if tax or m.round_off:
            _refuse("supplier_gst.taxable", "This dealer has no GSTIN (or is under the composition scheme) and cannot charge "
                                            "GST. Enter the invoice without GST, or correct the dealer's GST details.")
        return
    if tax:                                      # no GST at all is accepted: the dealer's invoice decides
        for t, v in _parts(m.taxable, m).items():
            if abs(getattr(m, t) - v) > TOLERANCE:
                names = "IGST" if m.supply == supply.INTER else "CGST and SGST"
                _refuse(f"supplier_gst.{t}", f"{t.upper()} should be about {v:,.2f}: {m.tax_rate.normalize():f}% GST, {names} "
                                             "by the dealer's State.")
    if abs(m.round_off) > 1:
        _refuse("supplier_gst.round_off", "The round-off cannot be more than 1.00.")
    if m.gst < 0:
        _refuse("supplier_gst.round_off", "The GST and round-off together cannot be below 0.")
    if m.invoice_date is not None and m.invoice_date > business_today():
        _refuse("supplier_gst.invoice_date", "The invoice date cannot be in the future.")
    await check_invoice_no(session, dealer.id, m.invoice_no, m.invoice_date or day, exclude_txn_id=exclude_txn_id)


def _share(p, m: MetalGst) -> None:
    """The GST first uses the money still open on the rows this entry settles, oldest first; the rest stays open."""
    left = m.gst
    for a in p.allocations:
        a["value_by_gst"] = min(left, a["left"])
        left -= a["value_by_gst"]
    m.open = left


# ------------------------------------------------------------------ the dealer's invoice number
async def invoice_used_by(session: AsyncSession, dealer_id: int, number: str, day: dt.date, *,
                          exclude_txn_id: int | None = None) -> str | None:
    """The silver entry of the same financial year that already carries this invoice number of the dealer."""
    key = invoice_key(number)
    if not key:
        return None
    rows = await session.execute(
        select(T.txn_no, T.txn_date, G.supplier_invoice_no, G.supplier_invoice_date)
        .join(G, (G.transaction_id == T.id) & (G.version == T.version))
        .where(T.dealer_id == dealer_id, T.status == ACTIVE, T.is_deleted.is_(False), T.id != (exclude_txn_id or 0),
               G.supplier_invoice_no != ""))
    return next((no for no, txn_day, used, used_day in rows
                 if invoice_key(used) == key and fy_code(used_day or txn_day) == fy_code(day)), None)


async def check_invoice_no(session: AsyncSession, dealer_id: int, number: str, day: dt.date, *,
                           exclude_txn_id: int | None = None) -> None:
    """The same invoice cannot be counted twice, as a purchase or as another silver entry (section 3.9a)."""
    key = invoice_key(number)
    if not key:
        return
    used = await invoice_used_by(session, dealer_id, number, day, exclude_txn_id=exclude_txn_id)
    if used is None:
        used = next((p.receipt_no or f"draft #{p.id}" for p in (await session.execute(
            select(Purchase.id, Purchase.receipt_no, Purchase.invoice_no, Purchase.supplier_invoice_date,
                   Purchase.transaction_date)
            .where(Purchase.dealer_id == dealer_id, Purchase.is_deleted.is_(False),
                   Purchase.status.in_(INVOICE_RESERVING_STATUSES)))).all()
            if invoice_key(p.invoice_no) == key
            and fy_code(p.supplier_invoice_date or p.transaction_date or day) == fy_code(day)), None)
    if used is not None:
        _refuse("supplier_gst.invoice_no", f"The dealer's invoice {number.strip()} is already entered on {used} in this "
                                           "financial year.")


async def fill_in_invoice(session: AsyncSession, txn: DealerTransaction, number: str, day: dt.date | None, actor: int
                          ) -> dict:
    """The number and date of the dealer's invoice when it arrives later. Once saved they stay; a mistake is corrected
    by editing the entry."""
    row = await current(session, txn.id, txn.version)
    if row is None or row.kind != RECEIVED:
        raise ConflictError(f"{txn.txn_no} has no invoice of the dealer to complete.")
    if row.supplier_invoice_no and row.supplier_invoice_no != number:
        raise ConflictError(f"{txn.txn_no} already carries the invoice {row.supplier_invoice_no}. Edit the entry to correct "
                            "it.")
    if row.supplier_invoice_date and row.supplier_invoice_date != day:
        raise ConflictError(f"{txn.txn_no} already carries an invoice date. Edit the entry to correct it.")
    if day is not None and day > business_today():
        _refuse("supplier_gst.invoice_date", "The invoice date cannot be in the future.")
    await check_invoice_no(session, txn.dealer_id, number, day or txn.txn_date, exclude_txn_id=txn.id)
    row.supplier_invoice_no, row.supplier_invoice_date = number, day
    await session.flush()
    await itc_register.sync_silver(session, txn, await session.get(Dealer, txn.dealer_id), row, actor)
    return {"supplier_invoice_no": number, "supplier_invoice_date": day.isoformat() if day else None}


# ------------------------------------------------------------------ the open GST item
async def open_items(session: AsyncSession, dealer_id: int, settled_ids, *, exclude_txn_id: int | None = None) -> dict:
    """{transaction id: (signed open GST, name, date)}: GST that was more than the money open on the rows it settled.
    Silver given: the dealer owes it (-). Silver received: the shop owes it (+)."""
    used = (select(func.coalesce(func.sum(A.value_by_gst), 0)).where(A.transaction_id == T.id, A.version == T.version)
            .correlate(T).scalar_subquery())
    rows = (await session.execute(
        select(T.id, T.txn_no, T.txn_date, G, used).join(G, (G.transaction_id == T.id) & (G.version == T.version))
        .where(T.dealer_id == dealer_id, T.status == ACTIVE, T.is_deleted.is_(False), T.id != (exclude_txn_id or 0)))).all()
    out = {}
    for tid, no, day, g, taken in rows:
        left = money(g.gst - Decimal(taken))
        if left > 0 or tid in settled_ids:
            out[tid] = (-left if g.kind == GIVEN else left, no, day, g.kind)
    numbers = await invoice_numbers(session, [t for t, v in out.items() if v[3] == GIVEN])
    return {t: (v, f"GST on {numbers.get(t, no)}" if kind == GIVEN else f"GST on dealer's invoice, {no}", day)
            for t, (v, no, day, kind) in out.items()}


async def invoice_numbers(session: AsyncSession, txn_ids) -> dict[int, str]:
    """{transaction id: the number of its newest Metal Invoice}."""
    if not txn_ids:
        return {}
    return dict((await session.execute(
        select(GstDocument.dealer_transaction_id, GstDocument.doc_no)
        .where(GstDocument.dealer_transaction_id.in_(list(txn_ids)), GstDocument.doc_type == MI, GstDocument.status == ISSUED)
        .order_by(GstDocument.id))).all())


async def guard_open(session: AsyncSession, txn: DealerTransaction, new_open: Decimal) -> None:
    """What another entry already paid of this entry's open GST may not disappear under it."""
    rows = (await session.execute(
        select(T.txn_no, func.sum(A.value_by_money + A.value_by_metal + A.value_by_gst))
        .join(A, (A.transaction_id == T.id) & (A.version == T.version))
        .where(A.target == METAL_GST, A.gst_txn_id == txn.id, T.status == ACTIVE, T.is_deleted.is_(False))
        .group_by(T.txn_no).order_by(T.txn_no))).all()
    settled = money(sum((Decimal(v) for _, v in rows), _ZERO))
    if settled > new_open:
        nos = ", ".join(no for no, _ in rows)
        raise ConflictError(f"{settled:,.2f} of the GST on {txn.txn_no} is settled by Dealer Transaction {nos}. Edit or cancel "
                            "that settlement first. Nothing was saved.", details={"transactions": nos})


# ------------------------------------------------------------------ the documents of silver given
def _line(m: MetalGst, metals: list[dict]) -> notes.Line:
    """One line; its description states the silver as it was weighed."""
    weighed = ", ".join(f"{x['gross_wt']:,.3f} g of {Decimal(x['purity_pct']).normalize():f}%" for x in metals)
    q = m.pure / 1000 if m.unit == "KGS" else m.pure
    return notes.Line(key=0, description=f"Silver ({weighed})"[:200], hsn=m.hsn, unit=m.unit, quantity=q, pcs=0,
                      taxable=m.taxable, gross=sum((x["gross_wt"] for x in metals), _ZERO), net=m.pure,
                      purity=Decimal(metals[0]["purity_pct"]) if len(metals) == 1 else None)


@dataclass
class Needed:
    """What a save of the entry issues."""
    result: notes.Result
    standing: docs.Standing
    correct: bool
    quantity: Decimal                          # grams of the invoices left before this save
    code_changed: bool = False


async def needed(session: AsyncSession, txn: DealerTransaction | None, dealer: Dealer, m: MetalGst | None,
                 metals: list[dict]) -> Needed | None:
    """None: no Metal Invoice exists or is due."""
    every = [] if txn is None else list((await session.execute(
        select(GstDocument).where(GstDocument.dealer_transaction_id == txn.id).order_by(GstDocument.id)
        .execution_options(populate_existing=True))).scalars())
    if not every and m is None:
        return None
    today = business_today()
    s = await docs.standing(session, every, MI, today)
    held = _ZERO
    for d in every:
        if d.status == ISSUED:
            sign = {MI: 1, DN: 1, CN: -1}[d.doc_type]
            held += sum((sign * ln.quantity for ln in (await docs.lines_of(session, [d.id]))[d.id]), _ZERO)
    for i in s.issued:
        # An invoice credited in full is finished: silver entered again gets a new one.
        i.active = i.active and (i.current or i.line.taxable > 0)
    last = next((d for d in reversed(every) if d.doc_type == MI and d.status == ISSUED), None)
    gstin = (dealer.gstin_number or "").strip().upper()
    billed_as = (await docs.lines_of(session, [last.id]))[last.id][0].hsn_code if last is not None else ""
    correct = m is not None and last is not None and any(i.active for i in s.issued) and (
        last.supply != m.supply or last.party_gstin != gstin or last.place_of_supply != m.place or billed_as != m.hsn)
    if m is None:
        bill = notes.Bill([], _ZERO, _ZERO, _ZERO, _ZERO, {t: _ZERO for t in notes.TAXES})
    else:
        bill = notes.Bill([_line(m, metals)], m.cgst, m.sgst, m.igst, m.taxable + m.gst, m.rates)
    try:
        r = notes.changes(s.issued, s.current.total if s.current is not None else None, bill, s.documented, correct=correct)
    except notes.DocumentsDisagree as e:
        raise ConflictError(f"{e}. Nothing was saved; ask for this entry to be checked.") from None
    if not correct:
        now = bill.lines[0].quantity if bill.lines else _ZERO
        for c, moved in [(c, held - now) for c in r.credits] + [(c, now - held) for c in r.debits]:
            if len(r.credits) + len(r.debits) == 1:
                c.line.quantity = max(moved, _ZERO)                    # the grams taken back or added, not only the value
    return Needed(r, s, correct, held, correct and billed_as != m.hsn)


def _draft(txn: DealerTransaction, party: docs.PartyDetails, branch_id: int, doc_type: str, day: dt.date, lines, version: int,
           **kw) -> docs.Draft:
    return docs.Draft(doc_type=doc_type, day=day, transaction_date=txn.txn_date, party=party, branch_id=branch_id,
                      lines=lines, line_items=[None] * len(lines), dealer_transaction_id=txn.id, source_version=version,
                      source_ref=txn.txn_no, rule=supply.DEALER, **kw)


async def _issue(session: AsyncSession, txn: DealerTransaction, dealer: Dealer, m: MetalGst | None, metals: list[dict],
                 settles: list[str], actor: int, *, reason: str, version: int) -> None:
    n = await needed(session, txn, dealer, m, metals)
    if n is None or n.result.nothing:
        return
    r, s, today = n.result, n.standing, business_today()
    party, branch_id = sale_documents.dealer_party(dealer), await branches.current_id(session)
    code = sale_documents.R_CANCEL if m is None else sale_documents.R_CORRECT if n.correct else sale_documents.R_EDIT

    def originals(group) -> list[docs.Related]:
        return [s.originals[k] for k in dict.fromkeys(c.issued.document for c in group)]

    for doc_type, group, round_off in ((CN, r.credits, r.credit_round), (DN, r.debits, r.debit_round)):
        if not group:
            continue
        first = await session.get(GstDocument, group[0].issued.document)
        d = _draft(txn, replace(party, name=first.party_name, gstin=first.party_gstin,
                                state_code=first.party_gstin[:2] or first.party_state_code), branch_id, doc_type, today,
                   [c.line for c in group], version, reason_code=code, reason=reason, round_off=round_off,
                   line_originals=[c.issued.line_id for c in group], related=originals(group),
                   gst_effective=all(today <= periods.last_day_for_notes(s.dates[c.issued.document]) for c in group),
                   supply=first.supply, place=first.place_of_supply,
                   tax_rate=(await docs.lines_of(session, [first.id]))[first.id][0].tax_rate)
        await docs.issue(session, d, actor)
    if r.cancel_invoice:
        await docs.cancel(session, s.current, reason, actor)
    elif r.invoice is not None:
        old = s.current
        day = txn.txn_date if not periods.ended(periods.month_of(txn.txn_date), today) else (
            old.document_date if old is not None else today)
        related = await sale_documents._links(session, old.id) if old is not None else []
        if n.correct:
            related += [replace(o, relation=REPLACES) for o in originals(r.credits)]
        elif old is None and s.originals:
            related.append(replace(s.originals[min(s.dates, key=s.dates.get)], relation=ADDED_TO))
        if old is not None:
            await docs.supersede(session, old, actor)
        extra = {"settles": settles, "rate_per_gram": str(m.rate)}
        await docs.issue(session, _draft(
            txn, party, branch_id, MI, day, r.invoice, version, tax_rate=m.tax_rate, supply=m.supply, place=m.place, related=related,
            round_off=r.invoice_round, number=old.doc_no if old is not None else None,
            revision=old.revision_no + 1 if old is not None else 1, reason_code=code if version > 1 else "", reason=reason,
            extra=extra), actor)


async def preview(session: AsyncSession, txn: DealerTransaction | None, dealer: Dealer, direction: str, m: MetalGst | None,
                  metals: list[dict]) -> tuple[list[dict], list[str]]:
    """The documents the save would issue, and warnings."""
    if direction != PAY:
        return [], []
    n = await needed(session, txn, dealer, m, metals)
    if n is None:
        return [], []
    plans = sale_documents.planned(n.result, n.standing.current, "Metal Invoice", "New Metal Invoice")
    warnings = []
    if sale_documents.dealer_party(dealer).address_missing:
        warnings.append("The dealer's address or State is missing. Add it so that the Metal Invoice is complete.")
    if n.correct and n.code_changed:
        warnings.append("The HSN code of the silver changed, so the Metal Invoice is issued again.")
    elif n.correct:
        warnings.append("The dealer's GSTIN or State changed since the Metal Invoice was issued, so it is issued again.")
    return [{k: v if isinstance(v, str) else str(v) for k, v in asdict(x).items()} for x in plans], warnings


# ------------------------------------------------------------------ save
async def record(session: AsyncSession, txn: DealerTransaction, dealer: Dealer, m: MetalGst | None, p, actor: int, *,
                 reason: str = "", cancelled: bool = False) -> int | None:
    """After the settlement and the stock movement of the entry's new version: its tax documents, the one ledger line of
    the GST and the tax record. ``m`` is None when the version holds no silver, or the entry is cancelled. Returns the
    ledger line's id."""
    if txn.direction == PAY:
        await _issue(session, txn, dealer, m, [] if p is None else p.metals,
                     [] if p is None else [a["ref"] for a in p.allocations if a["metal_by_metal"] or a["value_by_metal"]],
                     actor, reason=reason, version=txn.version + int(cancelled))
    if m is None:
        if txn.direction != PAY:
            await itc_register.sync_silver(session, txn, dealer, None, actor, reason=reason)
        return None
    entry_id = None
    if m.gst:
        sign = -1 if m.kind == GIVEN else 1
        what = (f"GST on Metal Invoice {(await invoice_numbers(session, [txn.id])).get(txn.id, '')}" if m.kind == GIVEN
                else "GST on dealer's invoice" + (f" {m.invoice_no}" if m.invoice_no else ""))
        entry = ledger.DealerLedgerEntry(
            dealer_id=txn.dealer_id, entry_date=txn.txn_date, source_type="dealer_txn", source_id=txn.id,
            source_ref=txn.txn_no, operation=OP_GST, amendment_no=txn.version, value=sign * m.gst, metal=_ZERO,
            narration=f"{what} ({txn.txn_no})", created_by=actor)
        session.add(entry)
        await session.flush()
        entry_id = entry.id
    row = G(transaction_id=txn.id, version=txn.version, kind=m.kind, hsn_code=m.hsn, pure_wt=m.pure, rate_per_gram=m.rate,
            tax_rate=m.tax_rate, supply=m.supply, taxable=m.taxable, cgst=m.cgst, sgst=m.sgst, igst=m.igst,
            round_off=m.round_off, supplier_invoice_no=m.invoice_no, supplier_invoice_date=m.invoice_date,
            ledger_entry_id=entry_id, created_by=actor)
    session.add(row)
    await session.flush()
    if m.kind == RECEIVED:
        await itc_register.sync_silver(session, txn, dealer, row, actor, reason=reason)
    return entry_id


def same(m: MetalGst | None, row: DealerTransactionGst | None, last: GstDocument | None, dealer: Dealer) -> bool:
    """Whether an edit leaves the GST as it is, so that "nothing was changed" can be said."""
    if (m is None) != (row is None):
        return False
    if m is None:
        return True
    if last is not None and last.party_gstin != (dealer.gstin_number or "").strip().upper():
        return False
    return (m.hsn, m.supply, m.taxable, m.cgst, m.sgst, m.igst, m.round_off, m.invoice_no, m.invoice_date) == (
        row.hsn_code, row.supply, row.taxable, row.cgst, row.sgst, row.igst, row.round_off, row.supplier_invoice_no,
        row.supplier_invoice_date)


async def last_invoice(session: AsyncSession, txn_id: int) -> GstDocument | None:
    return (await session.execute(select(GstDocument).where(
        GstDocument.dealer_transaction_id == txn_id, GstDocument.doc_type == MI, GstDocument.status == ISSUED)
        .order_by(GstDocument.id.desc()).limit(1))).scalar_one_or_none()
