"""Savings Scheme, Batch C (owner-approved 2026-12-23; R2 §1, §6, §7): using a disbursement on a sales bill or
as a Product Order advance, and returning it exactly.

What Sales and Orders call. It imports no scheme service at module level, so Sales can import it.

**On a bill** (R2 §1.2), priced by the released Sales engine (``sales.pricing``), never by a second one:

1. *Waiver* (only NO_WA_MC / NO_WT_WA_MC; never after an early closure), before GST, per covered calculated line
   in bill order (the cashier may untick lines)::

       b = round3(Net x purity / 100)                       base fine grams (P3)
       c = min(b, grams the balance still covers)          a ₹ balance covers round3(₹ / R)
       k = c / b
       waiver = round2(k x (Sale Wastage value + Sale MC [+ purchase wastage value, P2]))
                - the chit's purity-table charge on the covered part (P12, never above the piece's own); >= 0

   Sale Wastage value = metal - metal with Sale Wastage 0; purchase wastage value = metal with Sale Wastage 0 -
   metal with no wastage. The waiver is the line's discount (type "scheme"): ordinary line discounts stay
   possible on the other lines (P8); a % or Final Amount discount cannot go with it.
2. *Chit payment*, after GST: min(what is left to pay, the disbursement's value). With a waiver it pays all it can
   (the covered metal must be paid from the chit); otherwise the cashier may enter less. Used in the order offer ->
   bonus -> principal. Grams (P5/P6): grams used = round3(₹ / R) half up, all of them when the whole value is used;
   the rounding difference ₹ - round2(grams x R) is stored. Money is never redeemed without consuming grams.

Repair bills never (P9); a Product Order bill takes the scheme as an order advance (a transfer) while the order is
open, never on its bill. Reversal (bill cancel, transfer return, order cancel, delivery bill cancel) restores the
exact parts stored on the use row, never recalculated, never as cash or Customer Credit.

Locks: ... product order -> chit -> disbursement -> branch -> party.
"""
import datetime as dt
from dataclasses import dataclass, field, replace
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.locking import lock_row
from app.common.money import money
from app.core.exceptions import ConflictError, NotFoundError
from app.modules.sales import pricing
from app.modules.sales.pricing import w3
from app.modules.schemes import rules
from app.modules.schemes.models import (
    BASIS_INR, BASIS_WEIGHT, CHARGE_PCT, CLOSE_EARLY, DISB_ACTIVE, E_REVERSAL, E_USE, INR, NO_WA_MC, NO_WT_WA_MC,
    SRC_ORDER, SRC_SALE, WEIGHT, SchemeChit, SchemeChitAdjustment, SchemeDisbursement, SchemeDisbursementEntry,
)

_ZERO = Decimal("0")
_HUNDRED = Decimal("100")
_MG = Decimal("0.001")
WAIVER_TYPES = (NO_WA_MC, NO_WT_WA_MC)


def effective_type(chit: SchemeChit, d: SchemeDisbursement) -> str:
    """The adjustment type a disbursement redeems with: an early closure is plain INR (P4); a Weight chit
    closed in rupees redeems as its rupee twin (WEIGHT -> INR, NO_WT_WA_MC -> NO_WA_MC)."""
    if d.closure_type == CLOSE_EARLY:
        return INR
    if d.basis == BASIS_INR:
        return {WEIGHT: INR, NO_WT_WA_MC: NO_WA_MC}.get(chit.adjustment_type, chit.adjustment_type)
    return chit.adjustment_type


def value_of(d: SchemeDisbursement, rate: Decimal | None) -> Decimal:
    """The ₹ the disbursement can pay now: rupees left, or offer + grams left x R."""
    if d.basis == BASIS_INR:
        return money(d.offer_left + d.bonus_left + d.principal_left)
    if rate is None:
        return money(d.offer_left)
    return money(Decimal(d.offer_left) + money(w3(d.bonus_left + d.principal_left) * rate))


def cover_budget(d: SchemeDisbursement, rate: Decimal) -> Decimal:
    """Fine grams the balance covers: grams left (+ the offer in grams), or round3(₹ left / R)."""
    if d.basis == BASIS_WEIGHT:
        return w3(Decimal(d.bonus_left) + Decimal(d.principal_left) + w3(Decimal(d.offer_left) / rate))
    return w3(value_of(d, rate) / rate)


@dataclass
class Take:
    """What a use takes out of a disbursement (same units as the disbursement's parts)."""
    amount: Decimal
    offer: Decimal
    bonus: Decimal
    principal: Decimal
    cost: Decimal
    rounding: Decimal = _ZERO
    rate: Decimal | None = None

    @property
    def grams(self) -> Decimal:
        return w3(self.bonus + self.principal)


def take(d: SchemeDisbursement, amount: Decimal, rate: Decimal | None) -> Take:
    """Split ``amount`` ₹ of a disbursement: offer -> bonus -> principal; grams at ``rate`` for a Weight basis.
    Raises ConflictError when the amount cannot be taken (above the value, or too small to use a gram)."""
    amount = money(amount)
    if amount <= 0:
        raise ConflictError("The scheme amount must be greater than 0.")
    if amount > value_of(d, rate):
        raise ConflictError(f"Disbursement {d.disb_no} holds only {value_of(d, rate):,.2f} now; {amount:,.2f} "
                            "was asked for.")
    if d.basis == BASIS_INR:
        o, b, p = rules.split_out(amount, money(d.offer_left), money(d.bonus_left), money(d.principal_left))
        return Take(amount, o, b, p, rules.cost_share(p, d.principal_left, d.cost_left))
    o = min(amount, money(d.offer_left))
    rest = money(amount - o)
    left = w3(Decimal(d.bonus_left) + Decimal(d.principal_left))
    if rest >= money(left * rate):
        g = left                                                # the whole value: every gram goes
    else:
        g = min(w3(rest / rate), left)
    if rest > 0 and g <= 0:
        raise ConflictError(f"{rest:,.2f} is too little to use a milligram at {rate:,.2f}/g. Use a larger amount.")
    _, b, p = rules.split_out(g, _ZERO, w3(d.bonus_left), w3(d.principal_left))
    return Take(amount, o, b, p, rules.cost_share(p, d.principal_left, d.cost_left),
                rounding=money(rest - money(g * rate)), rate=money(rate))


@dataclass
class Cover:
    index: int
    tag: str
    base: Decimal
    covered: Decimal
    k: Decimal
    sale_wastage: Decimal
    purchase_wastage: Decimal
    mc: Decimal
    wastage_charge: Decimal
    mc_charge: Decimal
    waiver: Decimal

    def out(self) -> dict:
        return {k: (str(v) if isinstance(v, Decimal) else v) for k, v in self.__dict__.items()}


@dataclass
class BillUse:
    chit: SchemeChit
    disb: SchemeDisbursement
    kind: str                      # effective adjustment type
    rate: Decimal | None
    covers: list[Cover] = field(default_factory=list)
    taken: Take | None = None

    @property
    def waiver_total(self) -> Decimal:
        return money(sum((c.waiver for c in self.covers), _ZERO))

    @property
    def covered_total(self) -> Decimal:
        return w3(sum((c.covered for c in self.covers), _ZERO))

    def waiver_of(self, index: int) -> Decimal:
        return next((c.waiver for c in self.covers if c.index == index), _ZERO)


# ------------------------------------------------------------------ locks and checks
async def locked(session: AsyncSession, disb_id: int) -> tuple[SchemeChit, SchemeDisbursement]:
    """Lock the disbursement's chit, then the disbursement, and read both again."""
    d = await session.get(SchemeDisbursement, disb_id)
    if d is None:
        raise NotFoundError("Scheme disbursement not found.")
    await lock_row(session, SchemeChit, d.chit_id)
    await lock_row(session, SchemeDisbursement, disb_id)
    chit = (await session.execute(select(SchemeChit).where(SchemeChit.id == d.chit_id)
                                  .execution_options(populate_existing=True))).scalar_one()
    d = (await session.execute(select(SchemeDisbursement).where(SchemeDisbursement.id == disb_id)
                               .execution_options(populate_existing=True))).scalar_one()
    return chit, d


def check_use(chit: SchemeChit, d: SchemeDisbursement, *, customer_id: int | None, errors: dict[str, str],
              field_name: str = "scheme") -> None:
    if d.status != DISB_ACTIVE:
        errors[field_name] = f"Disbursement {d.disb_no} is cancelled."
    elif customer_id != chit.customer_id:
        errors[field_name] = (f"Disbursement {d.disb_no} belongs to {chit.customer_name} (Chit {chit.chit_no}); it is "
                              "used only for that customer.")
    elif money(d.offer_left) <= 0 and w3(d.bonus_left) <= 0 and w3(d.principal_left) <= 0:
        errors[field_name] = f"Nothing is left on disbursement {d.disb_no}."


async def _table(session: AsyncSession, chit_id: int) -> dict[int, SchemeChitAdjustment]:
    return {a.purity_id: a for a in (await session.execute(
        select(SchemeChitAdjustment).where(SchemeChitAdjustment.chit_id == chit_id))).scalars()}


def _charge(kind: str, value, *, covered: Decimal, covered_net: Decimal, rate: Decimal, cap: Decimal) -> Decimal:
    """A purity-table charge on the covered part: % of the covered metal value (c x R) or ₹ per covered gram
    (net weight covered); never above the piece's own charge on that part (``cap``)."""
    v = Decimal(value or 0)
    if v <= 0:
        return Decimal("0.00")
    amount = money(covered * rate * v / _HUNDRED) if kind == CHARGE_PCT else money(covered_net * v)
    return min(amount, money(cap))


def cover_line(index: int, tag: str, *, base: Decimal, budget: Decimal, sw: Decimal, pw: Decimal, mc: Decimal,
               row: SchemeChitAdjustment | None, net_wt: Decimal, rate: Decimal) -> Cover:
    """One covered line (the formula in the module doc): ``sw`` / ``pw`` / ``mc`` are the line's Sale Wastage,
    purchase wastage (0 unless the chit waives it) and making charge values; ``rate`` values the covered metal for
    a %-of-metal purity-table charge."""
    covered = min(base, budget)
    k = covered / base
    covered_net = Decimal(net_wt) * k
    w_charge = _charge(row.wastage_charge_type, row.wastage_charge, covered=covered, covered_net=covered_net,
                       rate=rate, cap=k * (sw + pw)) if row else Decimal("0.00")
    m_charge = _charge(row.mc_charge_type, row.mc_charge, covered=covered, covered_net=covered_net,
                       rate=rate, cap=k * mc) if row else Decimal("0.00")
    waiver = max(money(k * (sw + pw + mc)) - w_charge - m_charge, Decimal("0.00"))
    return Cover(index, tag, base, covered, k.quantize(Decimal("0.000001")), sw, pw, mc, w_charge, m_charge, waiver)


def line_values(pin, lp, rate: Decimal, waive_purchase_wastage: bool) -> tuple[Decimal, Decimal, Decimal]:
    """(Sale Wastage value, purchase wastage value, making charge value) of a calculated line priced at ``rate``."""
    no_sale_wastage = pricing.price_line(replace(pin, wastage=_ZERO), rate).metal_value
    sw = money(lp.metal_value - no_sale_wastage)
    pw = _ZERO
    if waive_purchase_wastage:
        pw = money(no_sale_wastage - pricing.price_line(replace(pin, wastage=_ZERO, purchase_wastage=_ZERO),
                                                        rate).metal_value)
    return sw, pw, money(lp.mc_value)


async def waivers(session: AsyncSession, use: BillUse, lines: list, cover_lines: list[int] | None,
                  errors: dict[str, str]) -> None:
    """Fill ``use.covers``. ``lines``: (index, product, sales.PieceInput, LinePrice, request line) in bill order."""
    if use.kind not in WAIVER_TYPES or use.rate is None:
        return
    rate = use.rate
    table = await _table(session, use.chit.id)
    budget = cover_budget(use.disb, rate)
    wanted = None if cover_lines is None else set(cover_lines)
    for index, p, pin, lp, ln in lines:
        if budget <= 0:
            break
        if (wanted is not None and index not in wanted) or lp.pricing != pricing.CALCULATED:
            continue
        if ln.discount_value is not None and Decimal(ln.discount_value) > 0:
            errors[f"lines.{index}.discount"] = (f"{p.tag_number}: the scheme waives its wastage and making charge, so "
                                                 "it takes no other discount. Untick it on the scheme or enter 0.")
            continue
        base = w3(Decimal(pin.net_wt) * Decimal(pin.purity) / _HUNDRED)
        if base <= 0:
            continue
        sw, pw, mc = line_values(pin, lp, rate, use.chit.waive_purchase_wastage)
        c = cover_line(index, p.tag_number, base=base, budget=budget, sw=sw, pw=pw, mc=mc, row=table.get(p.purity_id),
                       net_wt=pin.net_wt, rate=rate)
        use.covers.append(c)
        budget = w3(budget - c.covered)


def pay(use: BillUse, payable: Decimal, requested: Decimal | None, errors: dict[str, str]) -> Decimal:
    """What the disbursement pays on the bill (after GST) and its split (``use.taken``). Returns the amount."""
    cap = min(money(payable), value_of(use.disb, use.rate))
    if cap <= 0:
        errors["scheme"] = "Nothing is left to pay on this bill for the scheme."
        return _ZERO
    if use.covers and use.waiver_total > 0:
        if requested is not None and money(requested) != cap:
            errors["scheme.amount"] = (f"With the wastage and making charge waived, the scheme pays all it can on this "
                                       f"bill: {cap:,.2f}.")
            return _ZERO
        amount = cap
    else:
        amount = cap if requested is None else money(requested)
        if amount > cap:
            errors["scheme.amount"] = f"The scheme can pay at most {cap:,.2f} on this bill."
            return _ZERO
    try:
        use.taken = take(use.disb, amount, use.rate)
    except ConflictError as e:
        errors["scheme.amount"] = e.message
        return _ZERO
    if use.covers and use.rate:
        t = use.taken
        consumed = (w3(t.grams + w3(t.offer / use.rate)) if use.disb.basis == BASIS_WEIGHT else w3(amount / use.rate))
        if consumed + _MG < use.covered_total:
            errors["scheme"] = (f"The scheme pays {amount:,.2f} here ({consumed} g), less than the metal it waives "
                                f"wastage on ({use.covered_total} g). Untick a line or remove the old silver exchange.")
            return _ZERO
    return amount


async def waives(session: AsyncSession, disb_id: int) -> bool:
    """Whether a disbursement waives wastage / making charge (a discount: coupon rule 7 keeps coupons off it)."""
    d = await session.get(SchemeDisbursement, disb_id)
    if d is None:
        return False
    return effective_type(await session.get(SchemeChit, d.chit_id), d) in WAIVER_TYPES


# ------------------------------------------------------------------ Sale Edit (owner-approved 2026-12-23)
@dataclass
class Balance:
    """A disbursement's balance as plain values: the balance once a bill's use is returned (nothing written)."""
    id: int
    disb_no: str
    basis: str
    status: str
    offer_left: Decimal
    bonus_left: Decimal
    principal_left: Decimal
    cost_left: Decimal


@dataclass
class EditUse:
    """The open scheme use of a bill being edited, with what the edit needs to reapply it: the balance after its
    exact return, the original terms (adjustment type, purity table, purchase-wastage choice, on the chit) and the
    original bill's rate (A1)."""
    entry: SchemeDisbursementEntry
    chit: SchemeChit
    disb: SchemeDisbursement
    restored: Balance
    kind: str
    rate: Decimal | None
    table: dict[int, SchemeChitAdjustment]
    stored: dict[str, dict]                 # tag -> the line's stored cover

    @property
    def amount(self) -> Decimal:
        return money(self.entry.amount)

    @property
    def waives(self) -> bool:
        return self.kind in WAIVER_TYPES and self.rate is not None


async def edit_use(session: AsyncSession, sale) -> EditUse | None:
    """The bill's own open use (a Product Order bill's scheme sits on the order, not here)."""
    uses = await open_uses(session, SRC_SALE, sale.id)
    if not uses:
        return None
    if len(uses) > 1:
        raise ConflictError(f"Bill {sale.bill_no} has more than one open scheme use; it cannot be edited.")
    e = uses[0]
    d = (await session.execute(select(SchemeDisbursement).where(SchemeDisbursement.id == e.disbursement_id)
                               .execution_options(populate_existing=True))).scalar_one()
    chit = await session.get(SchemeChit, d.chit_id)
    restored = Balance(d.id, d.disb_no, d.basis, d.status, money(Decimal(d.offer_left) + Decimal(e.offer)),
                       Decimal(d.bonus_left) + Decimal(e.bonus), Decimal(d.principal_left) + Decimal(e.principal),
                       money(Decimal(d.cost_left) + Decimal(e.cost)))
    kind = (e.details or {}).get("adjustment_type") or effective_type(chit, d)
    # A1: grams are converted at the original bill's rate (stored on the use; an INR waiver bill's header rate).
    rate = money(e.rate) if e.rate is not None else (money(sale.silver_rate) if sale.silver_rate is not None else None)
    return EditUse(e, chit, d, restored, kind, rate, await _table(session, chit.id),
                   {c["tag"]: c for c in (e.details or {}).get("lines", [])})


def grams_paid(b, amount: Decimal, rate: Decimal | None) -> Decimal:
    """Fine grams that ``amount`` taken from the balance pays for: what a waiver may cover."""
    if amount <= 0 or rate is None:
        return _ZERO
    if b.basis == BASIS_WEIGHT:
        t = take(b, amount, rate)
        return w3(t.grams + w3(t.offer / rate))
    return w3(amount / rate)


# ------------------------------------------------------------------ record and reverse
async def _entry(session: AsyncSession, chit: SchemeChit, d: SchemeDisbursement, t: Take, *, source_type: str,
                 source_id: int, ref: str, actor: int, day: dt.date, waiver=_ZERO, covered=_ZERO,
                 details: dict | None = None) -> SchemeDisbursementEntry:
    from app.modules.schemes import service as svc
    ev = await svc._event(session, chit, "used", actor, details={
        "disb_no": d.disb_no, "source": source_type, "source_id": source_id, "ref": ref, "amount": str(t.amount),
        **({"grams": str(t.grams), "rate": str(t.rate)} if d.basis == BASIS_WEIGHT else {})})
    e = SchemeDisbursementEntry(
        disbursement_id=d.id, event_id=ev.id, kind=E_USE, entry_date=day, offer=t.offer, bonus=t.bonus,
        principal=t.principal, cost=t.cost, amount=t.amount, rate=t.rate, rounding=t.rounding, waiver=money(waiver),
        covered_grams=w3(covered), mode="Chit", reference=ref, source_type=source_type, source_id=source_id,
        details=details, created_by=actor)
    session.add(e)
    d.offer_left = money(Decimal(d.offer_left) - t.offer)
    d.bonus_left = Decimal(d.bonus_left) - t.bonus
    d.principal_left = Decimal(d.principal_left) - t.principal
    d.cost_left = money(Decimal(d.cost_left) - t.cost)
    d.updated_by = actor
    await session.flush()
    return e


async def record_bill(session: AsyncSession, use: BillUse, sale, actor: int, *, day: dt.date | None = None,
                      extra: dict | None = None) -> SchemeDisbursementEntry:
    """A bill's use: on the bill date, or (a Sale Edit's reapplied use) on the edit day."""
    return await _entry(session, use.chit, use.disb, use.taken, source_type=SRC_SALE, source_id=sale.id,
                        ref=sale.bill_no, actor=actor, day=day or sale.bill_date, waiver=use.waiver_total,
                        covered=use.covered_total,
                        details={"bill_no": sale.bill_no, "adjustment_type": use.kind,
                                 "lines": [c.out() for c in use.covers], **(extra or {})})


async def record_transfer(session: AsyncSession, chit: SchemeChit, d: SchemeDisbursement, t: Take, order, actor: int,
                          day: dt.date) -> SchemeDisbursementEntry:
    return await _entry(session, chit, d, t, source_type=SRC_ORDER, source_id=order.id, ref=order.order_no,
                        actor=actor, day=day, details={"order_no": order.order_no})


async def open_uses(session: AsyncSession, source_type: str, source_id: int) -> list[SchemeDisbursementEntry]:
    E, R = SchemeDisbursementEntry, SchemeDisbursementEntry.__table__.alias("r")
    reversed_ids = select(R.c.reverses_id).where(R.c.reverses_id.is_not(None))
    return list((await session.execute(select(E).where(
        E.kind == E_USE, E.source_type == source_type, E.source_id == source_id, E.id.not_in(reversed_ids))
        .order_by(E.id))).scalars())


async def lock_sources(session: AsyncSession, pairs: list[tuple[str, int]]) -> None:
    """Lock (chit -> disbursement) of every open use of the given sources, in chit order."""
    entries = [e for st, sid in pairs for e in await open_uses(session, st, sid)]
    if not entries:
        return
    ds = list((await session.execute(select(SchemeDisbursement).where(
        SchemeDisbursement.id.in_({e.disbursement_id for e in entries})))).scalars())
    for d in sorted(ds, key=lambda d: (d.chit_id, d.id)):
        await locked(session, d.id)


async def reverse(session: AsyncSession, e: SchemeDisbursementEntry, *, reason: str, actor: int,
                  day: dt.date) -> SchemeDisbursementEntry:
    """Return one use exactly: the same offer / bonus / principal / cost, never recalculated. The caller holds
    the locks (``locked`` or ``lock_sources``)."""
    from app.modules.schemes import service as svc
    d = await session.get(SchemeDisbursement, e.disbursement_id)
    chit = await session.get(SchemeChit, d.chit_id)
    ev = await svc._event(session, chit, "use_reversed", actor, reason=reason, details={
        "disb_no": d.disb_no, "source": e.source_type, "source_id": e.source_id, "ref": e.reference,
        "amount": str(e.amount)})
    r = SchemeDisbursementEntry(
        disbursement_id=d.id, event_id=ev.id, kind=E_REVERSAL, entry_date=day, offer=e.offer, bonus=e.bonus,
        principal=e.principal, cost=e.cost, amount=e.amount, rate=e.rate, rounding=e.rounding, waiver=e.waiver,
        covered_grams=e.covered_grams, mode=e.mode, reference=e.reference, source_type=e.source_type,
        source_id=e.source_id, reverses_id=e.id, reason=reason, created_by=actor)
    session.add(r)
    d.offer_left = money(Decimal(d.offer_left) + Decimal(e.offer))
    d.bonus_left = Decimal(d.bonus_left) + Decimal(e.bonus)
    d.principal_left = Decimal(d.principal_left) + Decimal(e.principal)
    d.cost_left = money(Decimal(d.cost_left) + Decimal(e.cost))
    d.updated_by = actor
    await session.flush()
    return r


async def release_source(session: AsyncSession, source_type: str, source_id: int, *, reason: str, actor: int,
                         day: dt.date) -> list[SchemeDisbursementEntry]:
    return [await reverse(session, e, reason=reason, actor=actor, day=day)
            for e in await open_uses(session, source_type, source_id)]


async def on_bill(session: AsyncSession, sale_id: int) -> dict | None:
    """The scheme use of a bill, as stored (for the bill's detail and invoice)."""
    E = SchemeDisbursementEntry
    e = (await session.execute(select(E).where(E.kind == E_USE, E.source_type == SRC_SALE, E.source_id == sale_id)
                               .order_by(E.id.desc()))).scalars().first()
    if e is None:
        return None
    d = await session.get(SchemeDisbursement, e.disbursement_id)
    chit = await session.get(SchemeChit, d.chit_id)
    back = (await session.execute(select(E.id).where(E.reverses_id == e.id))).first() is not None
    return {"disbursement_id": d.id, "disb_no": d.disb_no, "chit_id": chit.id, "chit_no": chit.chit_no,
            "adjustment_type": (e.details or {}).get("adjustment_type", chit.adjustment_type),
            "amount": money(e.amount), "waiver": money(e.waiver), "covered_grams": w3(e.covered_grams),
            "grams": w3(Decimal(e.bonus) + Decimal(e.principal)) if d.basis == BASIS_WEIGHT else None,
            "rate": e.rate, "rounding": money(e.rounding), "reversed": back}
