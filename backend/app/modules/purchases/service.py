"""Dealer Purchase business logic.

Two calculations exist side by side:

* the **settlement rules** (``Purchase.calc_version == 2``, every purchase saved since
  the owner decisions of 2026-12-04): line figures without line tax, then
  ``_compute_settlement`` — purchase-level tax, Txn Adjust Type settlement, Summary
  figures — and the dealer ledger (``dealers.ledger``);
* the **historical** calculation (calc_version NULL), unchanged: ``_compute_header_legacy``
  (Bill Value / Charges section, line tax). Historical purchases keep it on amendment
  and never enter the dealer ledger.
"""
import dataclasses
import datetime as dt
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload

from app.audit.service import record_audit
from app.common.list_query import ListParams, apply_list_query, ilike, name_of, paginate
from app.common.locking import lock_row
from app.common.money import money
from app.core.config import settings
from app.core.exceptions import ConflictError, PermissionDeniedError, ValidationError
from app.core.uploads import has_file
from app.modules.branches.models import Branch
from app.modules.dealer_transactions import guards as dt_guards
from app.modules.dealers import ledger
from app.modules.dealers.models import Dealer
from app.modules.gst import imports as gst_imports
from app.modules.gst import metal as metal_gst
from app.modules.gst import self_invoice
from app.modules.itc import cost as gst_cost
from app.modules.itc import register as itc_register
from app.modules.purchase_returns import service as pr_service
from app.modules.purchases import gst_snapshot, lifecycle, pricing, receipts, silver
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, STATUS_REVERSED
from app.modules.purchases.models import (
    STATUS_CANCELLED,
    STATUS_DRAFT,
    STATUS_POSTED,
    Purchase,
    PurchaseChangeLog,
    PurchaseItem,
)
from app.modules.purchases.schemas import (
    ChangeLogOut,
    DealerCrDr,
    PaymentOut,
    PurchaseAmend,
    PurchaseCreate,
    PurchaseDetail,
    PurchasePost,
    SilverOut,
    SilverPreview,
    SilverPreviewIn,
    PurchaseItemRow,
    PurchaseListRow,
    PurchaseSummary,
    PurchaseUpdate,
    TaxLine,
)
from app.modules.taxes.models import Tax
from app.rbac.models import User

_WT_Q = Decimal("0.001")
_MONEY_Q = Decimal("0.01")
_ZERO = Decimal("0")


def _d(v) -> Decimal:
    return Decimal(v or 0)


def _q(v, q, rounding=ROUND_HALF_EVEN) -> Decimal:
    """Quantize. ROUND_HALF_EVEN is Decimal's default and the historical rule for
    weights; purchases under the settlement rules round weights with
    ``pricing.round_weight`` (ROUND_HALF_UP) instead."""
    return Decimal(v or 0).quantize(q, rounding=rounding)


async def _next_receipt_no(session: AsyncSession, day: dt.date, dealer_short_code: str | None) -> str:
    """Next Receipt No (``receipts``): one shop-wide counter per financial year. The caller
    holds the branch lock, so the highest counter cannot change underneath it."""
    prefix = receipts.year_prefix(day)
    rows = (
        await session.execute(select(Purchase.receipt_no).where(Purchase.receipt_no.like(f"{prefix}%")))
    ).scalars().all()
    counters = [c for c in (receipts.counter_of(no, prefix) for no in rows) if c is not None]
    return receipts.build(day, dealer_short_code, max(counters, default=0) + 1)


async def _tax_rate_map(session: AsyncSession, tax_ids: set[int]) -> dict[int, Decimal]:
    tax_ids = {t for t in tax_ids if t}
    if not tax_ids:
        return {}
    rows = (await session.execute(select(Tax.id, Tax.rate).where(Tax.id.in_(tax_ids)))).all()
    return {r.id: _d(r.rate) for r in rows}


def _compute_item(src, tax_rates: dict[int, Decimal], *, settlement: bool = False) -> dict:
    """Per-line derived fields. See inline notes for the assumed formulas.

    The line's Transaction Type picks the pricing method (see ``pricing``):
    ``piece`` -> Piece Rate x Pcs only; ``gm`` -> the weight-based formulas only;
    legacy (None) -> the original combined calculation, unchanged.

    Money (``app.common.money``): every currency figure is rounded to the nearest paisa
    (ROUND_HALF_UP) where it is produced, and totals are sums of those rounded figures,
    so sub total + tax = total exactly.

    ``settlement`` (a purchase under the settlement rules): weights are rounded to 3 dp
    ROUND_HALF_UP (the approved rule) and the metal value is the STORED (rounded) Pure Wt x
    Rate/Grm, to the paisa, so the value matches the weight the user sees. Otherwise (a
    historical purchase) the original calculation is kept exactly: weights ROUND_HALF_EVEN
    and the metal value from the unrounded pure weight, so amending one never shifts it."""
    wt_rounding = ROUND_HALF_UP if settlement else ROUND_HALF_EVEN
    if src.transaction_type == pricing.PIECE:
        return _compute_piece_item(src, tax_rates, wt_rounding=wt_rounding)
    by_weight_only = src.transaction_type == pricing.GM
    gross = _d(src.gross_wt)
    net = _d(src.net_wt) or gross  # blank Net Wt falls back to Gross Wt
    pcs = int(src.pcs or 0)
    wastage = _d(src.wastage)
    # Tot Wst: interpret the entered wastage per Wst Type.
    if src.wst_type == "%":
        tot_wst = net * wastage / Decimal("100")
    elif src.wst_type == "/gm":
        tot_wst = net * wastage
    elif src.wst_type == "/pcs":
        tot_wst = Decimal(pcs) * wastage
    else:  # flat
        tot_wst = wastage
    # Fineness: Touch% drives it when Calc Type uses touch; else declared Purity.
    use_touch = src.calc_type in ("Touch in %", "Both") and _d(src.touch_pct) > 0
    # A purity correction (owner 2026-12-12) keeps the billed purity for the calculation.
    billed = getattr(src, "billed_purity", None)
    fineness = _d(src.touch_pct) if use_touch else _d(billed if billed is not None else src.purity)
    base_fine = net * fineness / Decimal("100")
    # Wastage adds fine metal when Calc Type includes wastage.
    add_wst = tot_wst if src.calc_type in ("Wastage", "Both") else _ZERO
    pure_wt = base_fine + add_wst
    # Making charge.
    mc_value = money(src.mc_value)
    if src.mc_units == "gm":
        mc_per_gram = mc_value
        mc_amt = money(mc_value * net)
    else:  # flat
        mc_amt = mc_value
        mc_per_gram = money(mc_value / net) if net else _ZERO
    # Piece rate (legacy lines only: a gm line is priced by weight alone).
    piece_rate = _ZERO if by_weight_only else money(src.piece_rate)
    tot_piece_rate = money(piece_rate * net if src.piece_rate_units == "gm" else piece_rate * Decimal(pcs))
    # Sub total = metal value (pure x rate/gm) + Piece Value + charges.
    rate_per_gram = money(src.rate_per_gram)
    misc = money(src.misc_cost)
    stone = money(src.stone_cost)
    if settlement:
        # Metal value from the final (stored, displayed) Pure Wt, to the paisa.
        metal_value = money(_q(pure_wt, _WT_Q, wt_rounding) * rate_per_gram)
        sub_total = metal_value + mc_amt + tot_piece_rate + misc + stone
    else:
        # Historical: the original calculation (unrounded pure weight).
        sub_total = money(pure_wt * rate_per_gram + mc_amt + tot_piece_rate + misc + stone)
    tax_val = money(sub_total * tax_rates.get(src.tax_id, _ZERO) / Decimal("100"))
    return {
        "net_wt": _q(net, _WT_Q, wt_rounding),
        "tot_wst": _q(tot_wst, _WT_Q, wt_rounding),
        "pure_wt": _q(pure_wt, _WT_Q, wt_rounding),
        "mc_per_gram": mc_per_gram,
        "mc_amt": mc_amt,
        "tot_piece_rate": tot_piece_rate,
        "sub_total": sub_total,
        "tax_val": tax_val,
        "total_with_tax": sub_total + tax_val,
    }


def _compute_piece_item(src, tax_rates: dict[int, Decimal], *, wt_rounding=ROUND_HALF_EVEN) -> dict:
    """A Piece line: Tot P.Rate = Piece Rate x Pcs. No weight-based figure is
    calculated or added (weights, purity, wastage, touch, MC, misc, rate/gm)."""
    tot_piece_rate = money(money(src.piece_rate) * Decimal(int(src.pcs or 0)))
    sub_total = tot_piece_rate + money(src.stone_cost)
    tax_val = money(sub_total * tax_rates.get(src.tax_id, _ZERO) / Decimal("100"))
    return {
        "net_wt": _q(src.net_wt, _WT_Q, wt_rounding),
        "tot_wst": _q(_ZERO, _WT_Q),
        "pure_wt": _q(_ZERO, _WT_Q),
        "mc_per_gram": money(_ZERO),
        "mc_amt": money(_ZERO),
        "tot_piece_rate": tot_piece_rate,
        "sub_total": sub_total,
        "tax_val": tax_val,
        "total_with_tax": sub_total + tax_val,
    }


def _compute_header_legacy(data, items: list[PurchaseItem], tax_rates: dict[int, Decimal]) -> dict:
    """The ORIGINAL purchase calculation, kept for historical purchases (calc_version
    NULL): Bill Value By x Current Rate, Hallmark / H-M tax, line or Tax Details tax."""
    pcs = sum(int(i.pcs or 0) for i in items)
    gross = sum((_d(i.gross_wt) for i in items), _ZERO)
    net = sum((_d(i.net_wt) for i in items), _ZERO)
    pure = sum((_d(i.pure_wt) for i in items), _ZERO)
    # Line money figures are already rounded to the paisa: their sums are exact.
    mc_amt = sum((money(i.mc_amt) for i in items), _ZERO)
    piece_rate = sum((money(i.tot_piece_rate) for i in items), _ZERO)
    stone = sum((money(i.stone_cost) for i in items), _ZERO)
    misc = sum((money(i.misc_cost) for i in items), _ZERO)
    line_sub = sum((money(i.sub_total) for i in items), _ZERO)
    line_tax = sum((money(i.tax_val) for i in items), _ZERO)

    rate = money(data.current_rate)
    charges = mc_amt + piece_rate + misc + stone
    by = data.bill_value_by
    if by == "Pure Weight":
        bill_value = pure * rate
    elif by == "Net Weight":
        bill_value = net * rate
    elif by == "MC & Other Charge":
        bill_value = charges
    elif by == "Net Weight & Value":
        bill_value = net * rate + charges
    elif by == "Pure Weight & Value":
        bill_value = pure * rate + charges
    elif by == "Cash For Purchase":
        bill_value = line_sub
    else:  # NIL
        bill_value = _ZERO
    bill_value = money(bill_value)

    hm_charge = money(data.hallmark_charge)
    hm_tax_value = money(hm_charge * _d(data.hm_tax_pct) / Decimal("100"))
    hm_tax_with_charge = hm_charge + hm_tax_value

    # Header tax: from the chosen Tax Details rate on the bill value, else the
    # sum of the line taxes.
    if data.tax_detail_id:
        tax_amount = money(bill_value * tax_rates.get(data.tax_detail_id, _ZERO) / Decimal("100"))
    else:
        tax_amount = line_tax

    round_off = money(data.round_off)
    tcs = money(data.tcs_collected)
    total_with_tax = bill_value + hm_tax_with_charge + tax_amount + tcs + round_off

    tds_amt = money(money(data.tds_applicable_amt) * _d(data.tds_slab_pct) / Decimal("100"))
    pay_amount = total_with_tax - tds_amt

    return {
        "total_pcs": pcs,
        "gross_wt": _q(gross, _WT_Q), "net_wt": _q(net, _WT_Q), "pure_wt": _q(pure, _WT_Q),
        "mc_amt": mc_amt, "tot_piece_rate": piece_rate,
        "stone_cost": stone, "misc_cost": misc,
        "hm_tax_value": hm_tax_value,
        "hm_tax_with_charge": hm_tax_with_charge,
        "bill_value": bill_value,
        "tax_amount": tax_amount,
        "total_with_tax": money(total_with_tax),
        "tds_amount": tds_amt,
        "pay_amount": money(pay_amount),
        "curr_txn_value": money(total_with_tax),
        "curr_txn_metal": _q(pure, _WT_Q),
    }


def _compute_settlement(data, items: list[PurchaseItem], tax_rates: dict[int, Decimal]) -> dict:
    """Header figures under the settlement rules (formulas: ``pricing`` and below).

    Lines carry no tax. Per line: MV = stored Pure Wt x Rate/Grm (to the paisa), PV =
    Tot P.Rate (Piece Value), C = MC Amt + Misc + Stone (Other Charges); Sub Total =
    MV + PV + C. Then:

    * Metal Value        = sum MV                (metal at each line's own Rate/Grm)
    * MC Value / Piece Value / Misc Cost / Stone Cost = sums of the line figures
    * Other Charges      = sum C                 (MC + Misc + Stone; Piece Value excluded)
    * Gross Value        = Metal Value + Piece Value + Other Charges
    * Charges as Wt      = sum C / Rate/Grm per gm line, 3 dp half-up (that type only)
    * Settlement Pure Wt = by Txn Adjust Type (pricing.SETTLEMENT)
    * Total Cost (Value) = by Txn Adjust Type: Piece Value + Other Charges / Gross Value / 0
    * Tax Base           = Gross Value (Whole Purchase) or Other Charges (Other Charges Only)
    * Tax Amount         = sum of money(Tax Base x component rate / 100), once, when complete
    * Monetary Settlement (total_with_tax) = Total Cost + Tax + TCS - Round Off (deducted, ERP-DEV-005)
    * TDS                = money(TDS Applicable x Slab / 100); only from money (posting
                           refuses TDS without a monetary settlement or above it)
    * Net Payable (pay_amount)             = Monetary Settlement - TDS
    """
    lines = list(items)
    pure = sum((_d(i.pure_wt) for i in lines), _ZERO)
    charges = {id(i): pricing.line_charges(i) for i in lines}
    other_charges = sum(charges.values(), _ZERO)
    piece_value = sum((pricing.line_piece_value(i) for i in lines), _ZERO)
    # Metal value: the line's Sub Total less its Piece Value and charges, i.e. exactly the
    # stored Pure Wt x Rate/Grm the line was priced with (_compute_item, settlement=True).
    metal_value = sum((money(i.sub_total) - charges[id(i)] - pricing.line_piece_value(i) for i in lines), _ZERO)
    gross_value = metal_value + piece_value + other_charges

    metal_mode, money_mode = pricing.settles(data.txn_adjust_type) or ("", "")
    converting = metal_mode == "pure+charges"
    w = pricing.round_weight                       # 3 dp, ROUND_HALF_UP (approved rule)
    charges_wt = w(_ZERO)
    for i in lines:
        i.charges_wt = (pricing.charge_weight(charges[id(i)], i.rate_per_gram)
                        if converting and i.transaction_type == pricing.GM else w(_ZERO))
        charges_wt += i.charges_wt
    settle_pure = {"pure": pure, "pure+charges": pure + charges_wt}.get(metal_mode, _ZERO)
    total_cost = {"non_metal": piece_value + other_charges, "full": gross_value}.get(money_mode, _ZERO)

    tax_base = {pricing.TAX_BASIS_WHOLE: gross_value, pricing.TAX_BASIS_CHARGES: other_charges}.get(
        data.tax_basis, _ZERO)
    tax_amount = _ZERO          # each part is rounded by itself, and the total is their sum (kept in ``gst_snapshot``)
    if pricing.tax_is_complete(data):
        for tid in pricing.tax_row_ids(data):
            tax_amount += money(tax_base * tax_rates.get(tid, _ZERO) / Decimal("100"))

    round_off = money(data.round_off)
    tcs = money(data.tcs_collected)
    # Round Off is DEDUCTED (owner decision 2026-12-09, ERP-DEV-005): 15000.43 - 0.43 = 15000.00.
    # It is entered as 0 or more (lifecycle.prepare_inputs); a negative value can only be one
    # held by a purchase whose sign was converted by migration e5c1a7d3f9b2 (it added to the total).
    settlement_value = total_cost + tax_amount + tcs - round_off
    tds_amt = money(money(data.tds_applicable_amt) * _d(data.tds_slab_pct) / Decimal("100"))
    pay_amount = settlement_value - tds_amt
    return {
        "total_pcs": sum(int(i.pcs or 0) for i in lines),
        "gross_wt": w(sum((_d(i.gross_wt) for i in lines), _ZERO)),
        "net_wt": w(sum((_d(i.net_wt) for i in lines), _ZERO)),
        "pure_wt": w(pure),
        "mc_amt": sum((money(i.mc_amt) for i in lines), _ZERO),
        "tot_piece_rate": sum((money(i.tot_piece_rate) for i in lines), _ZERO),
        "stone_cost": sum((money(i.stone_cost) for i in lines), _ZERO),
        "misc_cost": sum((money(i.misc_cost) for i in lines), _ZERO),
        # The Bill Value / Charges section does not take part.
        "hm_tax_value": _ZERO, "hm_tax_with_charge": _ZERO, "bill_value": _ZERO,
        "metal_value": metal_value, "other_charges": other_charges, "gross_value": gross_value,
        "charges_wt": w(charges_wt), "settle_pure_wt": w(settle_pure),
        "total_cost_value": total_cost,
        "tax_base": tax_base, "tax_amount": tax_amount,
        "total_with_tax": money(settlement_value),
        "tds_amount": tds_amt,
        "pay_amount": money(pay_amount),
        "curr_txn_value": money(pay_amount),
        "curr_txn_metal": w(settle_pure),
    }


async def _cr_dr(session: AsyncSession, purchase: Purchase) -> DealerCrDr:
    """Dealer CR/DR Details of a purchase. Signed: + Credit (shop owes dealer)."""
    d = purchase.dealer
    out = DealerCrDr(in_ledger=purchase.is_settlement)
    if d is None:
        return out
    out.credit_value, out.debit_value = _d(d.credit_value), _d(d.debit_value)
    out.credit_metal, out.debit_metal = _d(d.credit_metal), _d(d.debit_metal)
    bal = await ledger.balance(session, d, exclude_purchase_id=purchase.id)
    out.opening_value, out.opening_metal = bal.opening_value, bal.opening_metal
    out.previous_value, out.previous_metal = bal.value, bal.metal
    out.curr_txn_value, out.curr_txn_metal = _d(purchase.curr_txn_value), _d(purchase.curr_txn_metal)
    if not purchase.is_settlement:
        added = (money(_ZERO), _q(_ZERO, _WT_Q))                  # historical: not in the ledger
    elif purchase.status == STATUS_DRAFT:
        added = ledger.would_leave(purchase)                      # preview, nothing written
    else:
        added = await ledger.purchase_movement(session, purchase.id, d.id)  # what the ledger holds
    out.added_value, out.added_metal = added
    if pricing.two_sales(purchase) and purchase.status != STATUS_DRAFT:
        # The silver given on the purchase is part of it, not of the balance before it.
        v, m = await silver.movement(session, purchase.id, d.id)
        out.previous_value, out.previous_metal = money(out.previous_value - v), _q(out.previous_metal - m, _WT_Q)
        out.curr_txn_metal = _q(0, _WT_Q)              # settled in full in money and silver at its value
        out.added_value, out.added_metal = money(out.added_value + v), _q(out.added_metal + m, _WT_Q)
    out.bal_value = money(out.previous_value + out.added_value)
    out.bal_metal = _q(out.previous_metal + out.added_metal, _WT_Q)
    return out


async def dealer_balance(session: AsyncSession, dealer: Dealer) -> DealerCrDr:
    """A dealer's current position (opening + ledger), for a new purchase's CR/DR."""
    bal = await ledger.balance(session, dealer)
    return DealerCrDr(
        credit_value=dealer.credit_value, debit_value=dealer.debit_value,
        credit_metal=dealer.credit_metal, debit_metal=dealer.debit_metal,
        opening_value=bal.opening_value, opening_metal=bal.opening_metal,
        previous_value=bal.value, previous_metal=bal.metal,
        bal_value=bal.value, bal_metal=bal.metal,
    )


def _to_list_row(purchase: Purchase) -> PurchaseListRow:
    row = PurchaseListRow.model_validate(purchase)
    lines = purchase.active_items
    cats = {i.category.name for i in lines if i.category}
    subs = {i.subcategory.name for i in lines if i.subcategory}
    floors = {i.section.floor.label for i in lines if i.section and i.section.floor}
    secs = {i.section.name for i in lines if i.section}
    row.category_display = ", ".join(sorted(cats)) if cats else "-"
    row.subcategory_display = ", ".join(sorted(subs)) if subs else "-"
    row.floor_display = ", ".join(sorted(floors)) if floors else "-"
    row.section_display = ", ".join(sorted(secs)) if secs else "-"
    return row


@dataclasses.dataclass
class PurchaseFilters:
    """The Purchase List filter panel (ERP-DEV-012). Every filter given must match (AND);
    text is matched case-insensitively anywhere in the value; dates are inclusive whole days."""
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    receipt_no: str | None = None        # the current or the earlier Receipt No
    dealer_name: str | None = None
    dealer_id: int | None = None
    short_code: str | None = None
    contact_number: str | None = None
    product_type_id: int | None = None
    invoice_no: str | None = None
    status: str | None = None

    def validate(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValidationError(
                f"From date ({self.date_from:%d-%m-%Y}) is after To date ({self.date_to:%d-%m-%Y})",
                details={"date_from": "must be on or before To date"})


def _purchase_filter_clauses(f: PurchaseFilters | None, dealer_alias) -> list:
    if f is None:
        return []
    out = []
    if f.date_from:
        out.append(Purchase.transaction_date >= f.date_from)
    if f.date_to:
        out.append(Purchase.transaction_date <= f.date_to)          # a date: the whole day
    if f.receipt_no and f.receipt_no.strip():
        out.append(or_(ilike(Purchase.receipt_no, f.receipt_no), ilike(Purchase.original_receipt_no, f.receipt_no)))
    for value, column in ((f.dealer_name, dealer_alias.name), (f.short_code, dealer_alias.short_code),
                          (f.contact_number, dealer_alias.contact_number), (f.invoice_no, Purchase.invoice_no)):
        if value and value.strip():
            out.append(ilike(column, value))
    if f.product_type_id:
        out.append(Purchase.product_type_id == f.product_type_id)
    if f.dealer_id:
        out.append(Purchase.dealer_id == f.dealer_id)
    if f.status:
        out.append(Purchase.status == f.status)
    return out


def _list_sorts(dealer_alias) -> dict:
    """Sort-only keys of the Purchase List columns that are not a purchase column (owner 2026-12-20):
    a multi-line column sorts by its first value, as the list shows them in alphabetical order."""
    from app.modules.product_categories.models import ProductCategory
    from app.modules.product_sections.models import ProductSection
    from app.modules.product_types.models import ProductType

    def first(label, *joins):
        q = select(func.min(label)).select_from(PurchaseItem)
        for model, on in joins:
            q = q.join(model, on)
        return (q.where(PurchaseItem.purchase_id == Purchase.id, PurchaseItem.is_deleted.is_(False))
                .correlate(Purchase).scalar_subquery())

    line_rate = (select(func.max(PurchaseItem.rate_per_gram))
                 .where(PurchaseItem.purchase_id == Purchase.id, PurchaseItem.is_deleted.is_(False),
                        PurchaseItem.transaction_type != "piece")
                 .correlate(Purchase).scalar_subquery())
    return {
        "contact": dealer_alias.contact_number,
        "product_type": name_of(ProductType, "name", Purchase.product_type_id),
        "metal_rate": case((Purchase.calc_version == 2, line_rate), else_=Purchase.current_rate),
        "cat_sub": first(ProductCategory.name, (ProductCategory, ProductCategory.id == PurchaseItem.category_id)),
        # The "Section" column (Floor left the screens, owner 2026-12-22); the key is kept so
        # saved list states keep sorting.
        "floor_sec": first(ProductSection.name, (ProductSection, ProductSection.id == PurchaseItem.section_id)),
    }


async def list_purchases(session: AsyncSession, params: ListParams, *, filters=None,
                         panel: PurchaseFilters | None = None):
    dealer_alias = aliased(Dealer)
    if panel is not None:
        panel.validate()
    stmt = (
        select(Purchase)
        .options(selectinload(Purchase.items))
        .outerjoin(dealer_alias, Purchase.dealer_id == dealer_alias.id)
        .where(Purchase.is_deleted.is_(False), *_purchase_filter_clauses(panel, dealer_alias))
    )
    columns = {
        "receipt_no": Purchase.receipt_no,
        "original_receipt_no": Purchase.original_receipt_no,
        "invoice_no": Purchase.invoice_no,
        "transaction_date": Purchase.transaction_date,
        "dealer": dealer_alias.name,
        "received_type": Purchase.received_type,
        "status": Purchase.status,
    }
    stmt = apply_list_query(
        stmt, columns, params,
        # The search also finds a purchase by its earlier Receipt No (ERP-DEV-006).
        search_fields=["receipt_no", "original_receipt_no", "invoice_no"],
        filters=filters, default_sort=Purchase.transaction_date.desc(), tiebreak=Purchase.id,
        sorts=_list_sorts(dealer_alias), model=Purchase,
    )
    result = await paginate(session, stmt, params.page, params.page_size)
    rows = [_to_list_row(p) for p in result.items]

    # Totals over EVERY row matching the search and filters (the same query, not only the
    # page; ERP-DEV-012). Cancelled purchases stay listed but don't count towards them.
    matching = stmt.with_only_columns(Purchase.id).order_by(None)
    agg = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Purchase.gross_wt), 0),
                func.coalesce(func.sum(Purchase.net_wt), 0),
                func.coalesce(func.sum(Purchase.pure_wt), 0),
                func.coalesce(func.sum(Purchase.bill_value), 0),
                func.coalesce(func.sum(Purchase.total_with_tax), 0),
                func.coalesce(func.sum(Purchase.total_cost_value), 0),
            ).where(Purchase.id.in_(matching), Purchase.status != STATUS_CANCELLED)
        )
    ).one()
    summary = PurchaseSummary(
        count=agg[0], gross_wt=_d(agg[1]), net_wt=_d(agg[2]), pure_wt=_d(agg[3]),
        bill_value=_d(agg[4]), total_with_tax=_d(agg[5]), total_cost_value=_d(agg[6]),
    )
    return rows, result.total, summary


async def get_purchase(session: AsyncSession, purchase_id: int) -> Purchase:
    return await lifecycle.load(session, purchase_id)


async def _user_names(session: AsyncSession, ids: set) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(select(User.id, User.full_name, User.username).where(User.id.in_(ids)))
    ).all()
    return {r.id: (r.full_name or r.username) for r in rows}


def image_url(purchase_id: int, key: str | None) -> str:
    """Authenticated API URL of the bill image ('' if none) — never the storage key."""
    if not has_file(key):
        return ""
    version = key.rsplit("/", 1)[-1].split(".", 1)[0][:12]
    return f"{settings.api_prefix}/purchases/{purchase_id}/image?v={version}"


async def build_detail(session: AsyncSession, purchase: Purchase) -> PurchaseDetail:
    """Full detail incl. per-line tagging status and which fields are locked."""
    tagged = await lifecycle.tagged_for(session, purchase)
    detail = PurchaseDetail.model_validate(purchase)
    detail.image_path = image_url(purchase.id, purchase.image_path)
    row = _to_list_row(purchase)
    for f in ("category_display", "subcategory_display", "floor_display", "section_display"):
        setattr(detail, f, getattr(row, f))
    items: list[PurchaseItemRow] = []
    for it in purchase.active_items:
        r = PurchaseItemRow.model_validate(it)
        t_qty, t_g = tagged.get(it.id, (0, _ZERO))
        r.tagged_qty, r.tagged_g_wt = t_qty, _q(t_g, _WT_Q)
        r.pending_qty = max(int(it.pcs or 0) - t_qty, 0)
        r.locked_fields = sorted(lifecycle.LINE_IDENTITY) if t_qty else []
        items.append(r)
    detail.items = items
    detail.tagged_qty = sum(i.tagged_qty for i in items)
    detail.cr_dr = await _cr_dr(session, purchase)
    detail.tax_lines = await _tax_lines(session, purchase)
    dealer = await session.get(Dealer, purchase.dealer_id) if purchase.dealer_id else None
    detail.gst_warning = gst_snapshot.warning(purchase, dealer)
    detail.tax_choice_needed = purchase.status == STATUS_POSTED and gst_snapshot.needs_choice(purchase)
    detail.import_blocked = await gst_imports.blocker(session, "purchase", purchase.id) or ""
    if purchase.is_settlement:
        detail.invoice_total = pricing.invoice_total(purchase)
    if pricing.two_sales(purchase) and purchase.status != STATUS_DRAFT:
        given = await silver.detail(session, purchase)
        detail.silver = SilverOut(**given) if given else None
    detail.payments = [PaymentOut.model_validate(p) for p in purchase.active_payments]
    for k, v in lifecycle.payment_state(purchase).items():
        setattr(detail, k, v)
    names = await _user_names(session, {purchase.posted_by, purchase.cancelled_by})
    detail.posted_by_name = names.get(purchase.posted_by, "")
    detail.cancelled_by_name = names.get(purchase.cancelled_by, "")
    detail.amendment_count = (
        await session.execute(
            select(func.count(func.distinct(PurchaseChangeLog.amendment_no))).where(
                PurchaseChangeLog.purchase_id == purchase.id,
                PurchaseChangeLog.change_type.in_(
                    ["update", "add_line", "remove_line", "add_payment", "remove_payment", "image"]),
            )
        )
    ).scalar_one()
    return detail


async def _tax_lines(session: AsyncSession, purchase: Purchase) -> list[TaxLine]:
    """The purchase-level tax components and their amounts (settlement rules only)."""
    if not purchase.is_settlement or not pricing.tax_is_complete(purchase):
        return []
    if purchase.status != STATUS_DRAFT:
        # Posted: its own rates and parts, or none when no split was kept. Never the Tax Master's rate of today.
        if not gst_snapshot.has_rates(purchase):
            return []
        names = ("cgst", "sgst") if purchase.tax_type == pricing.TAX_TYPE_CGST_SGST else ("igst",)
        return [TaxLine(label=f"{n.upper()} - {lifecycle._pct(getattr(purchase, f'{n}_rate'))}", tax_type=n.upper(),
                        rate=getattr(purchase, f"{n}_rate"), amount=getattr(purchase, n) or _ZERO) for n in names]
    out = []
    for tid in pricing.tax_row_ids(purchase):
        row = await session.get(Tax, tid)
        if row is not None:
            rate = _d(row.rate)
            out.append(TaxLine(label=row.label, tax_type=row.tax_type, rate=rate,
                               amount=money(_d(purchase.tax_base) * rate / Decimal("100"))))
    return out


async def _recompute(session: AsyncSession, purchase: Purchase, *, tax_kept: bool = False) -> dict[int, Decimal]:
    """Recompute every derived line and header figure from the stored inputs, with the
    purchase's own calculation (settlement rules, or historical). ``tax_kept``: with the rates saved on the
    purchase, not the Tax Master's (GST Phase 1A). Returns the rates used."""
    lines = purchase.active_items
    if purchase.is_settlement:
        tax_rates = (gst_snapshot.saved_rates(purchase) if tax_kept and pricing.tax_is_complete(purchase)
                     else await _tax_rate_map(session, set(pricing.tax_row_ids(purchase))))
        for it in lines:
            # No line tax under the settlement rules (tax is purchase-level only).
            for k, v in _compute_item(it, {}, settlement=True).items():
                setattr(it, k, v)
        header = _compute_settlement(purchase, lines, tax_rates)
    else:
        tax_ids = {i.tax_id for i in lines} | {purchase.tax_detail_id}
        tax_rates = await _tax_rate_map(session, {t for t in tax_ids if t})
        for it in lines:
            for k, v in _compute_item(it, tax_rates).items():
                setattr(it, k, v)
        header = _compute_header_legacy(purchase, lines, tax_rates)
    for k, v in header.items():
        setattr(purchase, k, v)
    return tax_rates


async def _draft_net_payable(session: AsyncSession, purchase: Purchase) -> None:
    """A Cash and Carry draft: its Net Payable before any silver, which is entered when it is posted."""
    if purchase.business_model == pricing.CASH_AND_CARRY and purchase.transaction_date is not None:
        silver.set_net_payable(purchase, await metal_gst.two_supply(session, purchase.transaction_date))


async def create_purchase(
    session: AsyncSession, data: PurchaseCreate, actor_user_id: int, branch_id: int,
) -> Purchase:
    """Create a DRAFT. Its Receipt No is issued only when it is posted."""
    purchase = Purchase(
        branch_id=branch_id, receipt_no=None,
        created_by=actor_user_id, updated_by=actor_user_id,
    )
    purchase.items = []
    purchase.payments = []
    purchase.calc_version = pricing.CALC_SETTLEMENT
    lifecycle.prepare_inputs(purchase, data)
    lifecycle.prepare_payment_inputs(purchase, data)
    await lifecycle.validate_master_references(session, purchase, data)
    await lifecycle.follow_category_codes(session, purchase, data.items)
    await lifecycle.validate_classification(session, purchase, data)
    lifecycle.reconcile(purchase, data, {}, locked=False)
    lifecycle.reconcile_payments(purchase, data, previous_business_model=None, actor=actor_user_id)
    lifecycle.validate_credit_terms(purchase)
    lifecycle.validate_pricing(purchase)
    await lifecycle.validate_tax_selection(session, purchase)
    await _recompute(session, purchase)
    await _draft_net_payable(session, purchase)
    # PUR-029: under the dealer lock, before the purchase is written.
    await lifecycle.ensure_invoice_unique(session, purchase)
    session.add(purchase)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="purchase", entity_id=purchase.id,
        after={"status": purchase.status, "invoice_no": purchase.invoice_no},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def update_draft(
    session: AsyncSession, purchase_id: int, data: PurchaseUpdate, actor_user_id: int,
) -> Purchase:
    """Edit a DRAFT. Lines are reconciled in place — ids are preserved."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "edit")  # posted -> amend; cancelled -> final
    # A draft has no accounting yet: saving it (also a historical draft) applies the
    # settlement rules.
    purchase.calc_version = pricing.CALC_SETTLEMENT
    lifecycle.prepare_inputs(purchase, data)
    lifecycle.prepare_payment_inputs(purchase, data)
    await lifecycle.validate_master_references(session, purchase, data)
    await lifecycle.follow_category_codes(session, purchase, data.items)
    tagged = await lifecycle.tagged_for(session, purchase)
    await lifecycle.validate_classification(session, purchase, data, tagged)
    pair_before = lifecycle.invoice_pair(purchase)
    adjust_before = purchase.txn_adjust_type
    model_before = purchase.business_model
    credit_before = lifecycle.credit_terms(purchase)
    lifecycle.reconcile(purchase, data, tagged, locked=False)
    lifecycle.validate_credit_terms(purchase, before=credit_before)
    lifecycle.reconcile_payments(purchase, data, previous_business_model=model_before, actor=actor_user_id)
    lifecycle.validate_pricing(purchase, previous_adjust_type=adjust_before)
    await lifecycle.validate_tax_selection(session, purchase)
    await _recompute(session, purchase)
    await _draft_net_payable(session, purchase)
    if lifecycle.invoice_pair(purchase) != pair_before:
        # PUR-029: purchase lock (taken by load) first, then the dealer lock.
        await lifecycle.ensure_invoice_unique(session, purchase)
    purchase.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="purchase", entity_id=purchase.id, after={"status": purchase.status},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def post_purchase(
    session: AsyncSession, purchase_id: int, actor_user_id: int, branch_code: str, body: PurchasePost | None = None,
) -> Purchase:
    """DRAFT -> POSTED: validate, issue the Receipt No, lock. Silver given on a Cash and Carry purchase makes its Metal
    Invoice in the same save (``purchases.silver``)."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    # Before validation and before any Receipt No is generated: only a draft posts.
    lifecycle.ensure_can(purchase, "post")
    await lifecycle.follow_category_codes(session, purchase, purchase.active_items)
    two = await metal_gst.two_supply(session, purchase.transaction_date) if purchase.transaction_date else None
    given = await silver.for_posting(session, purchase, two, [r.model_dump() for r in body.silver] if body else [],
                                     body.silver_hsn if body else None)
    silver.set_net_payable(purchase, two, given.total)
    await lifecycle.validate_for_posting(session, purchase)
    # Serialise Receipt No issuance per branch: without this, simultaneous posts read
    # the same max sequence and collide on the unique constraint.
    await lock_row(session, Branch, purchase.branch_id, "code")
    # PUR-029: posting re-checks the invoice under the dealer lock (taken last).
    await lifecycle.ensure_invoice_unique(session, purchase)
    if purchase.business_model == pricing.CREDIT:
        purchase.payment_mode = ""    # a draft saved before ERP-DEV-008 may still hold one
    # ERP-DEV-006: Y + FY + the dealer's code + the year's shop-wide counter; fixed from now on.
    dealer = await session.get(Dealer, purchase.dealer_id) if purchase.dealer_id else None
    receipt_no = await _next_receipt_no(session, purchase.transaction_date,
                                         dealer.short_code if dealer else None)
    # GST Phase 1A: the purchase keeps its own rates, parts and supplier details from now on.
    gst = gst_snapshot.freeze(purchase, dealer, await _tax_rate_map(session, set(pricing.tax_row_ids(purchase))))
    purchase.metal_two_supply = two
    await lifecycle.post(session, purchase, actor=actor_user_id, receipt_no=receipt_no)
    # Same transaction: the purchase and its ledger entry commit (or roll back) together.
    entries = await ledger.sync_purchase(session, purchase, operation=ledger.OP_POST, actor=actor_user_id)
    await silver.write(session, purchase, given, actor_user_id)
    await itc_register.sync_purchase(session, purchase, actor_user_id)
    await self_invoice.sync(session, purchase, actor_user_id)
    await record_audit(
        session, actor_user_id=actor_user_id, action="post",
        entity_type="purchase", entity_id=purchase.id,
        after={"receipt_no": receipt_no, "gst": gst, "ledger_entries": [e.id for e in entries],
               **({"silver": silver.describe(given.rows), "metal_invoice_total": str(given.total)} if given.rows else {}),
               "payments": [{"mode": p.mode, "amount": str(p.amount), "reference": p.reference}
                            for p in purchase.active_payments]},
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def amend_purchase(
    session: AsyncSession, purchase_id: int, data: PurchaseAmend, actor_user_id: int,
) -> Purchase:
    """Controlled, field-audited change to a POSTED purchase (lines updated in place)."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "amend")
    await gst_imports.guard(session, "purchase", purchase.id)
    # A historical purchase keeps its original calculation inputs (see prepare_inputs).
    lifecycle.prepare_inputs(purchase, data)
    lifecycle.prepare_payment_inputs(purchase, data)
    await lifecycle.validate_master_references(session, purchase, data)
    await lifecycle.follow_category_codes(session, purchase, data.items)
    tagged = await lifecycle.tagged_for(session, purchase)
    before = lifecycle.snapshot_totals(purchase)
    await lifecycle.validate_classification(session, purchase, data, tagged)
    pair_before = lifecycle.invoice_pair(purchase)
    adjust_before = purchase.txn_adjust_type
    model_before = purchase.business_model
    dealer_before = purchase.dealer_id
    credit_before = lifecycle.credit_terms(purchase)
    tax_before, tax_needed = gst_snapshot.selection(purchase), gst_snapshot.needs_choice(purchase)
    date_before = purchase.transaction_date
    held = await silver.current(session, purchase.id) if pricing.two_sales(purchase) else silver.Given()
    changes = lifecycle.reconcile(purchase, data, tagged, locked=True)
    silver.guard_owner(purchase, held, dealer_before=dealer_before, model_before=model_before)
    sent = None if data.silver is None else [r.model_dump() for r in data.silver]
    if sent is not None and not silver.same_rows(sent, held.rows):
        changes.append(lifecycle.Change("Silver given", silver.describe(held.rows), silver.describe(sent)))
    if data.silver_hsn is not None and held.hsn and sent != [] and data.silver_hsn != held.hsn:
        changes.append(lifecycle.Change("HSN code of the silver given", held.hsn, data.silver_hsn))
    if held.txn is not None or sent:
        # A Dealer Transaction may be written: its number and the dealer's balance, in the usual lock order.
        await lock_row(session, Branch, purchase.branch_id, "code")
        await lock_row(session, Dealer, purchase.dealer_id, "updated_at")
    tax_kept = gst_snapshot.kept_rates(purchase, tax_before, tax_needed, data.tax_selected)
    refresh = data.refresh_supplier or purchase.dealer_id != dealer_before      # another dealer is another supplier
    lifecycle.validate_credit_terms(purchase, before=credit_before)
    await lifecycle.validate_purity_corrections(session, purchase, changes, tagged)
    changes += lifecycle.reconcile_payments(purchase, data, previous_business_model=model_before,
                                            actor=actor_user_id)
    if not changes and not (tax_needed or data.refresh_supplier):
        raise ValidationError("No changes to amend.")
    lifecycle.validate_pricing(purchase, previous_adjust_type=adjust_before)
    await lifecycle.validate_tax_selection(session, purchase, tax_kept=tax_kept)
    rates = await _recompute(session, purchase, tax_kept=tax_kept)
    given = await silver.for_amendment(session, purchase, sent, held, date_before, refresh=data.refresh_supplier,
                                       hsn=data.silver_hsn)
    silver.set_net_payable(purchase, purchase.metal_two_supply, given.total)
    gst_snapshot.amended(purchase, before, rates, kept=tax_kept, needed=tax_needed, refresh=refresh,
                         dealer=await session.get(Dealer, purchase.dealer_id) if purchase.dealer_id else None)
    if not changes and not lifecycle.derived_changes(before, purchase):
        raise ValidationError("No changes to amend.")
    if lifecycle.invoice_pair(purchase) != pair_before:
        # PUR-029: purchase lock (taken by load) first, then the dealer lock.
        await lifecycle.ensure_invoice_unique(session, purchase)
    # R6: the amended purchase must still satisfy every posting rule. Checked on the
    # final state, before any history, audit or inventory change is written.
    await lifecycle.validate_amended_state(session, purchase, tagged, tax_kept=tax_kept)
    # ERP-DEV-034 (L): never below what Dealer Transactions have settled, never another
    # dealer or Business Model while settlements are active.
    await dt_guards.guard_purchase_amendment(
        session, purchase, dealer_before=dealer_before, model_before=model_before,
        new_outstanding=silver.remaining(purchase, given.total))
    # Purchase Return (owner 2026-12-16): lines with goods on an active return keep what
    # the return is based on; the dealer and Business Model stay.
    await pr_service.guard_purchase_amendment(session, purchase, changes, dealer_before=dealer_before,
                                              model_before=model_before)
    changes += lifecycle.derived_changes(before, purchase)
    purchase.updated_by = actor_user_id
    reason = data.reason.strip()
    amendment_no = await lifecycle.next_amendment_no(session, purchase.id)
    await lifecycle.write_log(
        session, purchase, changes, reason=reason, actor=actor_user_id, amendment_no=amendment_no,
    )
    synced = await lifecycle.propagate_to_inventory(session, purchase, changes, actor=actor_user_id)
    # Reversal + replacement when what is outstanding (or the dealer) changed.
    entries = await ledger.sync_purchase(session, purchase, operation=ledger.OP_AMEND,
                                         actor=actor_user_id, amendment_no=amendment_no)
    await silver.write(session, purchase, given, actor_user_id, reason=reason)
    await gst_cost.regroup(session, await itc_register.sync_purchase(session, purchase, actor_user_id, reason=reason), actor_user_id)
    await self_invoice.sync(session, purchase, actor_user_id, reason=reason)
    await record_audit(
        session, actor_user_id=actor_user_id, action="amend",
        entity_type="purchase", entity_id=purchase.id,
        after={
            "receipt_no": purchase.receipt_no, "amendment_no": amendment_no,
            "fields": sorted({c.field for c in changes}),
            "inventory_rows_synced": synced, "reason": reason,
            "ledger_entries": [e.id for e in entries],
            **({"silver": silver.describe(given.rows), "metal_invoice_total": str(given.total)} if given.changed else {}),
        },
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def preview_silver(session: AsyncSession, body: SilverPreviewIn) -> SilverPreview:
    """The Metal Invoice a save would make or correct, for the form. Writes nothing (the session is not committed)."""
    rows = [r.model_dump() for r in body.silver]
    if body.purchase_id is None:
        two = await metal_gst.two_supply(session, body.transaction_date)
        if not two or not rows:
            return SilverPreview()
        await metal_gst.check_dates(session, two, body.transaction_date)
        held = silver.Given()
        target = Purchase(dealer_id=body.dealer_id, transaction_date=body.transaction_date)
        given = await silver.work_out(session, target, rows, held, body.transaction_date, body.silver_hsn)
    else:
        saved = await lifecycle.load(session, body.purchase_id)
        held = await silver.current(session, saved.id)
        if not saved.metal_two_supply or (held.txn is None and not rows):
            return SilverPreview()
        # A copy that never reaches the database: the purchase as the form has it now.
        target = Purchase(id=saved.id, receipt_no=saved.receipt_no, calc_version=saved.calc_version, metal_two_supply=True,
                          dealer_id=body.dealer_id, transaction_date=body.transaction_date,
                          business_model=pricing.CASH_AND_CARRY)
        given = await silver.for_amendment(session, target, rows, held, saved.transaction_date, refresh=body.refresh_supplier,
                                           hsn=body.silver_hsn)
    dealer = await session.get(Dealer, body.dealer_id)
    return await silver.preview(session, given, dealer)


async def delete_purchase(session: AsyncSession, purchase_id: int, actor_user_id: int) -> None:
    """Only DRAFTS can be deleted (soft). A posted purchase owns a Receipt No and may
    have tagged inventory, so it is never deleted — it is cancelled instead."""
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "delete")
    await gst_imports.guard(session, "purchase", purchase.id)
    now = dt.datetime.now(dt.timezone.utc)
    purchase.is_deleted = True
    purchase.deleted_at = now
    purchase.updated_by = actor_user_id
    for it in purchase.active_items:  # soft only — line ids stay intact
        it.is_deleted = True
        it.deleted_at = now
    for p in purchase.active_payments:
        p.is_deleted = True
        p.deleted_at = now
    await record_audit(
        session, actor_user_id=actor_user_id, action="delete",
        entity_type="purchase", entity_id=purchase.id, before={"status": purchase.status},
    )
    await session.commit()


async def _reverse_pieces(
    session: AsyncSession, purchase: Purchase, pieces: list[Product], actor_user_id: int,
) -> None:
    """in_stock -> reversed, as a compare-and-set on each piece's current state.

    The caller holds the purchase lock, and every piece mutation of a receipt-tagged
    piece (tagging, voiding, amendment) takes that lock first, so the pieces read are
    still current. The predicate keeps that true even if a writer ever skips the lock:
    a piece that is no longer live and in stock is never overwritten (a voided piece
    can't become reversed); the whole cancellation is refused instead and rolls back.
    On PostgreSQL (READ COMMITTED) the predicate is re-checked against the latest
    committed row version after any row-lock wait."""
    if not pieces:
        return
    result = await session.execute(
        update(Product)
        .where(
            Product.id.in_([p.id for p in pieces]),
            Product.status == STATUS_IN_STOCK,
            Product.is_deleted.is_(False),
        )
        .values(status=STATUS_REVERSED, updated_by=actor_user_id)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != len(pieces):
        raise ConflictError(
            f"Cannot cancel {purchase.receipt_no}: its tagged inventory changed while it was "
            "being cancelled. Nothing was changed — please review the pieces and try again."
        )


async def cancel_purchase(
    session: AsyncSession, purchase_id: int, actor_user_id: int, *, reason: str,
) -> Purchase:
    """Controlled cancellation / reversal of a POSTED purchase.

    Nothing is deleted. The purchase keeps its id, Receipt No and lines and becomes
    CANCELLED (fully immutable). Every tagged piece from it keeps its Tag Number and
    purchase_item_id but moves from ``in_stock`` to ``reversed`` — out of live stock.
    Refused if any tagged piece is no longer in stock (e.g. sold): that stock can't be
    reversed by cancelling the purchase.
    """
    reason = reason.strip()
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    lifecycle.ensure_can(purchase, "cancel")
    await gst_imports.guard(session, "purchase", purchase.id)
    await dt_guards.guard_purchase_cancel(session, purchase)   # ERP-DEV-034 (L)
    await pr_service.guard_purchase_cancel(session, purchase)  # Purchase Return (2026-12-16)

    item_ids = [it.id for it in purchase.items]
    pieces = (
        await session.execute(
            select(Product).where(
                Product.purchase_item_id.in_(item_ids), Product.is_deleted.is_(False)
            ).order_by(Product.id)
        )
    ).scalars().all()
    blocked = [p.tag_number for p in pieces if p.status != STATUS_IN_STOCK]
    if blocked:
        raise ConflictError(
            f"Cannot cancel {purchase.receipt_no}: tagged piece(s) {', '.join(blocked)} are no "
            "longer in stock. Only in-stock inventory can be reversed."
        )

    line_no = {it.id: it for it in purchase.items}
    changes = [lifecycle.Change("status", STATUS_POSTED, STATUS_CANCELLED, "cancel")]
    for p in pieces:
        changes.append(lifecycle.Change(
            f"Tag {p.tag_number}", STATUS_IN_STOCK, STATUS_REVERSED, "reverse",
            item=line_no.get(p.purchase_item_id),
        ))
    await _reverse_pieces(session, purchase, pieces, actor_user_id)
    from app.modules.orders.reservations import refuse_reserved

    await refuse_reserved(session, [p.id for p in pieces])     # held for a Product Order
    now = dt.datetime.now(dt.timezone.utc)
    purchase.status = STATUS_CANCELLED
    purchase.cancelled_at = now
    purchase.cancelled_by = actor_user_id
    purchase.cancel_reason = reason
    purchase.updated_by = actor_user_id
    cancel_no = await lifecycle.next_amendment_no(session, purchase.id)
    await lifecycle.write_log(
        session, purchase, changes, reason=reason, actor=actor_user_id, amendment_no=cancel_no,
    )
    entries = await ledger.sync_purchase(session, purchase, operation=ledger.OP_CANCEL_REVERSAL,
                                         actor=actor_user_id, amendment_no=cancel_no)
    returned = None
    if pricing.two_sales(purchase):
        await lock_row(session, Dealer, purchase.dealer_id, "updated_at")
        returned = await silver.cancel(session, purchase, actor_user_id, reason=reason)
    await itc_register.sync_purchase(session, purchase, actor_user_id, reason=reason)
    await self_invoice.sync(session, purchase, actor_user_id, reason=reason)
    await record_audit(
        session, actor_user_id=actor_user_id, action="cancel",
        entity_type="purchase", entity_id=purchase.id,
        after={
            "receipt_no": purchase.receipt_no, "reason": reason,
            "reversed_tags": [p.tag_number for p in pieces],
            **({"silver_returned": returned.txn_no} if returned is not None else {}),
            "ledger_entries": [e.id for e in entries],
        },
    )
    await session.commit()
    return await get_purchase(session, purchase.id)


async def set_image(
    session: AsyncSession, purchase_id: int, path: str, actor_user_id: int,
    *, perms: set[str], reason: str = "",
) -> None:
    purchase = await lifecycle.load(session, purchase_id, for_update=True)
    superuser = "*" in perms
    lifecycle.ensure_can(purchase, "image")
    if purchase.status == STATUS_POSTED:
        if not (superuser or "purchase:amend" in perms):
            raise PermissionDeniedError("A posted purchase is locked.")
        if len(reason.strip()) < 5:
            raise ValidationError(
                "A reason is required to change the bill image of a posted purchase."
            )
        await lifecycle.write_log(
            session, purchase,
            [lifecycle.Change("image_path", purchase.image_path, path, "image")],
            reason=reason.strip(), actor=actor_user_id,
            amendment_no=await lifecycle.next_amendment_no(session, purchase.id),
        )
    elif not (superuser or "purchase:update" in perms):
        raise PermissionDeniedError("You do not have permission to edit purchases.")
    purchase.image_path = path
    purchase.updated_by = actor_user_id
    await session.commit()


async def history(session: AsyncSession, purchase_id: int) -> list[ChangeLogOut]:
    await lifecycle.load(session, purchase_id)
    rows = (
        await session.execute(
            select(PurchaseChangeLog)
            .where(PurchaseChangeLog.purchase_id == purchase_id)
            .order_by(PurchaseChangeLog.changed_at.desc(), PurchaseChangeLog.id)
        )
    ).scalars().all()
    names = await _user_names(session, {r.changed_by for r in rows})
    out = []
    for r in rows:
        o = ChangeLogOut.model_validate(r)
        if r.change_type == "update":
            o.field = lifecycle.label(r.field)
        o.changed_by_name = names.get(r.changed_by, "")
        out.append(o)
    return out
