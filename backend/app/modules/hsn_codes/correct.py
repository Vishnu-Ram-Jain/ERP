"""Change a wrong HSN code everywhere it applies (owner 2026-12-27): for the code itself, or for one category.

First a preview, then one step that does all of it or nothing. Only the code changes; no amount, tax, stock or balance does.

Every line follows its own category (owner 2026-12-28): the new code when its category had the wrong one, else the code its
category has now. A line whose category gives no usable code is never guessed: it keeps its code, is named as ``unclear``,
and the wrong code stays switched on so that the change can be repeated once the category is put right.

* Categories, and with them the stock and open orders, which read the code of their category; gift items.
* Purchases, as an amendment in their own history. Their saved tax figures stay.
* The running month's bills. An invoice already issued gets a new revision in the usual way and the old one is kept.
* Left as they are, and named in the preview: bills of earlier months, purchases of a month that was reviewed or filed, those
  whose Self-Invoice belongs to a month that has ended, lines with goods on a purchase return, and imported documents.

The old code is switched off (unless a line is unclear), never deleted: what was left still shows it.
"""
import datetime as dt
import hashlib
import json
from dataclasses import dataclass, field
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.dates import business_today
from app.common.locking import lock_row
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.gst import imports, periods, self_invoice
from app.modules.gst import sale_documents as tax_docs
from app.modules.gst import service as gst
from app.modules.gst.dealer_models import GiftItem
from app.modules.gst.document_models import INV, ISSUED, OPEN, SI, GstDocument, GstPeriod
from app.modules.gst.models import GstRate
from app.modules.gst.reference import SILVER_CODES
from app.modules.gst.schemas import Reason
from app.modules.hsn_codes import service
from app.modules.hsn_codes.models import HsnCode
from app.modules.inventory.models import Product
from app.modules.product_categories.models import ProductCategory
from app.modules.purchase_returns import queries as returns
from app.modules.purchases import lifecycle
from app.modules.purchases.models import STATUS_CANCELLED, STATUS_DRAFT, STATUS_POSTED, Purchase, PurchaseItem
from app.modules.sales import correct as sale_correct
from app.modules.sales import service as sales
from app.modules.sales.models import CANCELLED, EV_EDIT, Sale, SaleEvent, SaleItem

IMPORTED = "Imported, and reported in the old system or not decided yet"
_SHOWN = 100                                  # rows of each list on the screen; the totals count all of them


class ChangeIn(BaseModel):
    """``category_id``: only this category and its records; without it, the code everywhere."""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    to_code: str = Field(pattern=r"^([0-9]{4}|[0-9]{6}|[0-9]{8})$")
    category_id: int | None = None
    description: str = Field(default="", max_length=150)      # only for a code that is not in the list yet


class ChangeConfirm(ChangeIn):
    reason: Reason
    seen: str = Field(min_length=64, max_length=64)           # ``token`` of the preview


class Affected(BaseModel):
    ref: str
    day: dt.date | None = None
    note: str = ""


class ChangeOut(BaseModel):
    from_code: str
    to_code: str
    to_name: str
    new_code: bool                             # not in the list yet: it is added
    gst_rate: Decimal | None
    categories: list[str]
    in_stock: int
    gift_items: list[str]
    purchases: list[Affected]
    purchases_total: int
    drafts: int
    bills: list[Affected]
    bills_total: int
    revisions: int                             # GST invoices issued again as a new revision
    others: list[str]                          # categories with a code of their own that some lines follow: "Coins: 7118"
    unclear: list[Affected]                    # no usable code from the category: kept, and to be checked by a person
    unclear_total: int
    left: list[Affected]
    left_total: int
    token: str


@dataclass
class Plan:
    old: HsnCode
    code: str
    name: str
    target: HsnCode | None
    known: bool
    rate: Decimal | None
    categories: list[ProductCategory]
    whole: bool
    in_stock: int = 0
    gifts: list[GiftItem] = field(default_factory=list)
    purchases: list[Purchase] = field(default_factory=list)
    lines: dict[int, dict[int, str]] = field(default_factory=dict)  # purchase id -> its lines, each with its right code
    drafts: list[int] = field(default_factory=list)
    sales: list[tuple[int, str, dt.date]] = field(default_factory=list)
    items: dict[int, dict[int, str]] = field(default_factory=dict)  # bill id -> its lines, each with its right code
    revised: set[int] = field(default_factory=set)
    mapped: dict[int, tuple[str, HsnCode | None]] = field(default_factory=dict)       # category id -> its name and code today
    own_rates: dict[str, list[GstRate]] = field(default_factory=dict)
    others: dict[str, HsnCode] = field(default_factory=dict)        # the codes of other categories in use here
    other_names: set[str] = field(default_factory=set)
    unclear: list[Affected] = field(default_factory=list)
    left: list[Affected] = field(default_factory=list)
    token: str = ""


def _refuse(field_name: str, message: str) -> None:
    raise ValidationError(message, details={"field_errors": {field_name: message}})


# ------------------------------------------------------------------ what would change
async def _rates(session: AsyncSession, code: str) -> list[GstRate]:
    return [r for r in await gst.rates(session) if r.code == code and not r.variant]


def _on(rows: list[GstRate], day: dt.date) -> tuple[Decimal, str] | None:
    return next(((Decimal(r.rate), r.treatment) for r in rows
                 if r.valid_from <= day and (r.valid_to is None or r.valid_to >= day)), None)


async def _target(session: AsyncSession, old: HsnCode, body: ChangeIn) -> tuple[HsnCode | None, bool, str, Decimal | None]:
    """The row to point to, whether the code is in the list, its name and its GST rate. Another rate is refused."""
    if body.to_code == old.hsn_code:
        _refuse("to_code", f"The code is {old.hsn_code} already.")
    if body.to_code.startswith("99"):
        _refuse("to_code", "Codes that start with 99 are for services. Enter a goods code.")
    was, now = await _rates(session, old.hsn_code), await _rates(session, body.to_code)
    if now:
        since = business_today().replace(day=1)
        days = {since, business_today(), *(r.valid_from for r in [*was, *now] if r.valid_from > since)}
        for day in sorted(days):
            a, b = _on(was, day), _on(now, day)
            if a != b:
                shown = "no GST rate" if b is None else f"{b[0].normalize():f}% GST"
                _refuse("to_code", f"{body.to_code} has {shown} on {day:%d-%m-%Y}, {old.hsn_code} has "
                                   f"{'none' if a is None else f'{a[0].normalize():f}%'}. A code can be corrected only to one with the "
                                   "same GST rate.")
    else:
        await gst.check_length(session, body.to_code)
        if not was:
            _refuse("to_code", f"{body.to_code} is not in the list yet. Add it with its GST rate first.")
    target = (await session.execute(select(HsnCode).where(HsnCode.hsn_code == body.to_code, HsnCode.is_deleted.is_(False))
                                    .order_by(HsnCode.is_active.desc(), HsnCode.id).limit(1))).scalar_one_or_none()
    name = now[0].description if now else body.description or was[0].description
    today = _on(now or was, business_today())
    return target, bool(now), name, today[0] if today else None


async def _plan(session: AsyncSession, hsn_id: int, body: ChangeIn) -> Plan:
    old = await service.get(session, hsn_id)
    if not old.is_active:
        raise ConflictError(f"{old.hsn_code} is switched off. {old.note}".strip())
    if body.category_id is None and old.hsn_code in SILVER_CODES:
        raise ConflictError(f"{old.hsn_code} is the code of silver given to or received from dealers, so it stays. Change the code "
                            "of a category instead.")
    target, known, name, rate = await _target(session, old, body)
    cats = list((await session.execute(select(ProductCategory).where(
        ProductCategory.hsn_id == old.id, ProductCategory.is_deleted.is_(False),
        *([ProductCategory.id == body.category_id] if body.category_id else [])).order_by(ProductCategory.name)
        .execution_options(populate_existing=True))).scalars())
    if body.category_id and not cats:
        raise NotFoundError(f"This category does not have the code {old.hsn_code}.")
    p = Plan(old, body.to_code, name, target, known, rate, cats, whole=body.category_id is None)
    ids = [c.id for c in cats]
    p.in_stock = (await session.execute(select(func.count()).select_from(Product).where(
        Product.category_id.in_(ids), Product.status == "in_stock", Product.is_deleted.is_(False)))).scalar_one()
    p.mapped = {i: (name, code) for i, name, code in (await session.execute(
        select(ProductCategory.id, ProductCategory.name, HsnCode).outerjoin(HsnCode, HsnCode.id == ProductCategory.hsn_id))).all()}
    for r in await gst.rates(session):
        if not r.variant:
            p.own_rates.setdefault(r.code, []).append(r)
    if p.whole:
        p.gifts = list((await session.execute(select(GiftItem).where(GiftItem.hsn_code == old.hsn_code).order_by(GiftItem.name))).scalars())
    await _purchases(session, p, ids)
    await _bills(session, p, ids)
    p.token = hashlib.sha256(json.dumps([
        old.id, old.hsn_code, p.code, p.name, str(p.rate), ids, [g.id for g in p.gifts],
        sorted((i, sorted(x.items())) for i, x in p.lines.items()), sorted(p.drafts), sorted((i, sorted(x.items())) for i, x in p.items.items()),
        sorted(p.revised), sorted((a.ref, a.note) for a in [*p.left, *p.unclear])]).encode()).hexdigest()
    return p


def _code_of(p: Plan, category: int | None, day: dt.date, rate: Decimal | None) -> tuple[str, str]:
    """The right code of one line, or "" and why its category does not give one. ``rate``: the GST its record was made with."""
    if category not in p.mapped:
        return "", "It has no category"
    name, code = p.mapped[category]
    if code is not None and code.hsn_code == p.old.hsn_code:
        return p.code, ""
    if code is None or not code.is_active or code.is_deleted:
        return "", f"Its category {name} has no HSN code in use"
    own = _on(p.own_rates.get(code.hsn_code, []), day)
    if rate is not None and (own is None or own[0] != rate):
        return "", f"{code.hsn_code}, the code of its category {name}, has another GST rate on that day"
    p.others[code.hsn_code] = code
    p.other_names.add(f"{name}: {code.hsn_code}")
    return code.hsn_code, ""


async def _purchases(session: AsyncSession, p: Plan, categories: list[int]) -> None:
    where = [PurchaseItem.hsn_id == p.old.id, PurchaseItem.is_deleted.is_(False), Purchase.is_deleted.is_(False)]
    if not p.whole:
        where.append(PurchaseItem.category_id.in_(categories))
    rows = (await session.execute(select(Purchase, PurchaseItem.id, PurchaseItem.category_id).join(PurchaseItem, PurchaseItem.purchase_id == Purchase.id)
                                  .where(*where).order_by(Purchase.id, PurchaseItem.id))).unique().all()
    closed = set((await session.execute(select(GstPeriod.period).where(GstPeriod.status != OPEN))).scalars())
    old_si = {i for i, month in (await session.execute(select(GstDocument.purchase_id, GstDocument.reporting_period).where(
        GstDocument.doc_type == SI, GstDocument.status == ISSUED, GstDocument.purchase_id.is_not(None)))).all() if periods.ended(month)}
    held = await returns.returned_line_ids(session, *{x.id for x, *_ in rows})
    blocked = await imports.blocked_ids(session, "purchase")
    left: dict[tuple[int, str], Affected] = {}
    unclear: dict[tuple[int, str], Affected] = {}
    was = p.own_rates.get(p.old.hsn_code, [])
    for x, line, category in rows:
        ref, why = x.receipt_no or f"Draft {x.id}", ""
        if x.status == STATUS_DRAFT:
            pass
        elif x.status == STATUS_CANCELLED:
            why = "Cancelled"
        else:
            month = periods.month_of(x.transaction_date)
            if month in closed:
                why = f"The GST month {month} is reviewed or filed"
            elif x.id in old_si:
                why = "Its Self-Invoice belongs to a month that has ended"
            elif x.id in blocked:
                why = IMPORTED
            elif line in held:
                why = f"Goods of this line are on {', '.join(held[line])}"
        if why:
            left[x.id, why] = Affected(ref=ref, day=x.transaction_date, note=why)
            continue
        before = _on(was, x.transaction_date)
        code, why = _code_of(p, category, x.transaction_date, before and before[0])
        if not code:
            unclear[x.id, why] = Affected(ref=ref, day=x.transaction_date, note=why)
            continue
        if x.id not in p.lines:
            p.lines[x.id] = {}
            if x.status == STATUS_DRAFT:
                p.drafts.append(x.id)
            else:
                p.purchases.append(x)
        p.lines[x.id][line] = code
    p.left += left.values()
    p.unclear += unclear.values()


async def _bills(session: AsyncSession, p: Plan, categories: list[int]) -> None:
    """The bills of the running month; one from an earlier month keeps its code."""
    today = business_today()
    category = func.coalesce(SaleItem.category_id, Product.category_id)            # as it was sold
    stmt = (select(Sale.id, Sale.bill_no, Sale.bill_date, SaleItem.id, SaleItem.tag_number, category,
                   Sale.cgst_rate + Sale.sgst_rate + Sale.igst_rate)
            .join(SaleItem, SaleItem.sale_id == Sale.id).join(Product, Product.id == SaleItem.product_id)
            .where(SaleItem.hsn_code == p.old.hsn_code, SaleItem.is_active.is_(True), Sale.is_deleted.is_(False),
                   Sale.status != CANCELLED).order_by(Sale.id, SaleItem.id))
    if not p.whole:
        stmt = stmt.where(category.in_(categories))
    rows = (await session.execute(stmt)).all()
    earlier = {i for i, _, day, *_ in rows if periods.ended(periods.month_of(day), today)}
    if earlier:
        p.left.append(Affected(ref=f"{len(earlier)} bill(s) of earlier months", note="Bills of earlier months keep their code"))
    blocked = await imports.blocked_ids(session, "sale", notes=await tax_docs.active(session))
    p.left += [Affected(ref=no, day=day, note=IMPORTED) for no, day in dict.fromkeys(
        (no, day) for i, no, day, *_ in rows if i in blocked and i not in earlier)]
    rates = await _rates(session, p.code if p.known else p.old.hsn_code)
    for sale_id, no, day, item, tag, cat, charged in rows:
        if sale_id in earlier or sale_id in blocked:
            continue
        code, why = _code_of(p, cat, day, Decimal(charged))
        if not code:
            p.unclear.append(Affected(ref=no, day=day, note=f"{tag}: {why}"))
            continue
        rate = _on(rates, day)
        if code == p.code and (rate is None or rate[0] != Decimal(charged)):
            raise ConflictError(f"Bill {no} was charged {Decimal(charged).normalize():f}% GST, and {p.code} has another rate on its "
                                "date. Nothing was changed.")
        if sale_id not in p.items:
            p.items[sale_id] = {}
            p.sales.append((sale_id, no, day))
        p.items[sale_id][item] = code
    p.revised = set((await session.execute(select(GstDocument.sale_id).where(
        GstDocument.sale_id.in_(p.items), GstDocument.doc_type == INV, GstDocument.status == ISSUED,
        GstDocument.reporting_period == periods.month_of(today)))).scalars())


def _out(p: Plan) -> ChangeOut:
    def codes(lines: dict[int, str]) -> str:
        """Named only where a line gets another code than the new one."""
        return "" if set(lines.values()) == {p.code} else ", ".join(sorted(set(lines.values())))
    return ChangeOut(
        from_code=p.old.hsn_code, to_code=p.code, to_name=p.name, new_code=not p.known, gst_rate=p.rate,
        categories=[c.name for c in p.categories], in_stock=p.in_stock, gift_items=[g.name for g in p.gifts],
        purchases=[Affected(ref=x.receipt_no or "", day=x.transaction_date, note=codes(p.lines[x.id])) for x in p.purchases[:_SHOWN]],
        purchases_total=len(p.purchases), drafts=len(p.drafts),
        bills=[Affected(ref=no, day=day, note=" · ".join(filter(None, (
            codes(p.items[i]), "New revision of the GST invoice" if i in p.revised else "")))) for i, no, day in p.sales[:_SHOWN]],
        bills_total=len(p.sales), revisions=len(p.revised), others=sorted(p.other_names),
        unclear=p.unclear[:_SHOWN], unclear_total=len(p.unclear), left=p.left[:_SHOWN], left_total=len(p.left), token=p.token)


async def preview(session: AsyncSession, hsn_id: int, body: ChangeIn) -> ChangeOut:
    """What would change, and what would stay. Writes nothing."""
    return _out(await _plan(session, hsn_id, body))


# ------------------------------------------------------------------ the change
async def change(session: AsyncSession, hsn_id: int, body: ChangeConfirm, actor: int) -> ChangeOut:
    found = await _plan(session, hsn_id, body)
    # The usual lock order: purchases -> bills -> branch -> GST months. A new bill waits at the branch.
    for i in sorted(found.lines):
        await lock_row(session, Purchase, i)
    for i in sorted(found.items):
        await lock_row(session, Sale, i)
    await gst.lock_branch(session)
    for i in (await session.execute(select(GstPeriod.id).where(GstPeriod.period.in_(
            {periods.month_of(x.transaction_date) for x in found.purchases})).order_by(GstPeriod.period))).scalars().all():
        await lock_row(session, GstPeriod, i)
    p = await _plan(session, hsn_id, body)
    if not p.token == found.token == body.seen:
        raise ConflictError("Something changed since the preview was shown. Look at it again. Nothing was changed.")
    out = _out(p)
    if not p.known:
        await _add_code(session, p, body.reason, actor)
    new = await gst.link(session, p.code, p.name, actor, revive=True)
    ids = {**{code: row.id for code, row in p.others.items()}, p.code: new.id}
    for c in p.categories:
        await _set(session, "product_category", c, {"hsn_id": new.id}, body.reason, actor, name=c.name)
    for g in p.gifts:
        await _set(session, "gift_item", g, {"hsn_code": p.code}, body.reason, actor, name=g.name)
    for i in sorted(p.lines):
        await _purchase(session, i, {line: ids[code] for line, code in p.lines[i].items()}, p.old, body.reason, actor)
    for i in sorted(p.items):
        await _bill(session, i, p.items[i], body.reason, actor)
    if p.whole and not p.unclear:
        await _set(session, "hsn_code", p.old, {"is_active": False, "note": f"Replaced by {p.code}"}, body.reason, actor)
    await record_audit(session, actor_user_id=actor, action="correct", entity_type="hsn_code", entity_id=p.old.id,
                       before={"hsn_code": p.old.hsn_code},
                       after={"hsn_code": p.code, "hsn_id": new.id, "only_category": None if p.whole else p.categories[0].id,
                              "reason": body.reason, "categories": [c.id for c in p.categories], "purchases": sorted(p.lines),
                              "bills": sorted(p.items), "gift_items": [g.id for g in p.gifts],
                              "others": sorted(p.other_names), "unclear": [a.model_dump(mode="json") for a in p.unclear],
                              "left": [a.model_dump(mode="json") for a in p.left]})
    await session.commit()
    return out


async def _set(session: AsyncSession, entity: str, row, change_to: dict, reason: str, actor: int, **more) -> None:
    before = {k: getattr(row, k) for k in change_to}
    for k, v in change_to.items():
        setattr(row, k, v)
    row.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="update", entity_type=entity, entity_id=row.id,
                       before={**more, **before}, after={**change_to, "reason": reason})


async def _add_code(session: AsyncSession, p: Plan, reason: str, actor: int) -> None:
    """The right code, new in the list, with every rate the wrong one had."""
    for r in await _rates(session, p.old.hsn_code):
        row = GstRate(code=p.code, variant="", kind=r.kind, description=p.name, unit_code=r.unit_code, treatment=r.treatment, rate=r.rate,
                      valid_from=r.valid_from, valid_to=r.valid_to, statutory_from=r.statutory_from, reference=r.reference,
                      created_by=actor, updated_by=actor)
        session.add(row)
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="create", entity_type="gst_rate", entity_id=row.id,
                           after={**gst.values(row), "reason": reason})


async def _purchase(session: AsyncSession, purchase_id: int, lines: dict[int, int], old: HsnCode, reason: str, actor: int) -> None:
    """The code of its lines (line id -> code id), written to the purchase's own history. Its figures and its saved tax are not touched."""
    p = await lifecycle.load(session, purchase_id)
    changes = []
    for it in p.active_items:
        if it.id in lines:
            changes.append(lifecycle.Change("hsn_id", old.id, lines[it.id], item=it))
            it.hsn_id = lines[it.id]
    p.updated_by = actor
    await session.flush()
    if p.status == STATUS_DRAFT:
        return
    no = await lifecycle.next_amendment_no(session, p.id)
    await lifecycle.write_log(session, p, changes, reason=reason, actor=actor, amendment_no=no)
    await self_invoice.sync(session, p, actor, reason=reason)
    await record_audit(session, actor_user_id=actor, action="amend", entity_type="purchase", entity_id=p.id,
                       after={"receipt_no": p.receipt_no, "amendment_no": no, "fields": ["hsn_id"], "reason": reason})


async def _bill(session: AsyncSession, sale_id: int, items: dict[int, str], reason: str, actor: int) -> None:
    """One bill of the running month, as a correction of its invoice (``sales.correct``)."""
    sale = await sales.load(session, sale_id)
    issued = await tax_docs.before(session, sale)
    before = sale_correct.snapshot(sale)
    for i in sale.items:
        if i.id in items:
            i.hsn_code = items[i.id]
    after = sale_correct.snapshot(sale)
    event = SaleEvent(sale_id=sale.id, event_no=max((e.event_no for e in await sales.events_of(session, sale.id)), default=0) + 1,
                      kind=EV_EDIT, event_date=business_today(), reason=reason, created_by=actor,
                      details={"correction": True, "previous": before, "new": after, "removed": [], "added": []})
    session.add(event)
    sale.updated_by = actor
    await session.flush()
    await record_audit(session, actor_user_id=actor, action="correct_invoice", entity_type=sales.ENTITY, entity_id=sale.id,
                       before=before, after={**after, "bill_no": sale.bill_no, "reason": reason})
    await tax_docs.on_changed(session, issued, sale, event, actor, reason=reason, correct=True)
