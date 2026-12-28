"""Stock Report and Stock Ageing (Reporting Phase 2, owner 2026-12-19). Read-only, **current**
stock only: no earlier day's stock is reconstructed.

Saleable stock = live tagged pieces (``in_stock``, not deleted). Sold, returned to a dealer,
voided and reversed pieces are not stock. The other stock components (``components``) are shown
beside it, never added to it, because the same silver moves between them (a purchase line
becomes pieces when tagged, old silver becomes a receipt's pieces or Shop Metal Stock).

Values
    * Known acquisition value = Σ recorded Purchase Value. A piece with no Purchase Value (blank
      or 0, the approved "cost unknown" rule of the Profit & Loss) is counted as unknown, never
      as 0.
    * Indicative metal value = each purity's Net Wt at **today's** rate of that purity (the
      dashboard's rule); pieces without a purity or a rate for today are counted apart. It is
      not an accounting value, a selling price or a profit.
    * Expected MC markup = the dashboard's rule (net Sale MC - net Purchase MC of comparable
      pieces).
    Cost, value and markup are returned only to holders of ``sale:view_cost`` (as on the
    Inventory screens).

Acquisition source: reacquired own product (taken back on an active exchange bill and back in
stock), Old Silver Receipt (retagged), Product Order (acquired directly for an order), dealer
purchase, otherwise Non-Tag Entry. A piece reserved for an order is still stock.

Age = today - Inward Date. A reacquired piece keeps its **original** Inward Date (the date is
not reset); the date it came back to stock is shown beside it. A piece without an Inward Date is
"Unknown age"."""
import datetime as dt
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import String, and_, case, exists, func, literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, load_only, noload

from app.common.dates import business_today
from app.common.list_query import Reversed, SortParams, ilike, name_of, order_for
from app.common.money import money
from app.modules.branches import service as branches
from app.modules.dealers.models import Dealer
from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_IN_STOCK, can_view_cost
from app.modules.metal_rates.models import DailyRate, Purity
from app.modules.metal_stock import service as metal_stock
from app.modules.old_silver.models import MELTING, OPEN, PENDING, RECEIPT, OldSilverBatch, OldSilverBatchLine
from app.modules.orders.models import ProductOrderItem
from app.modules.product_categories.models import ProductCategory
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.modules.purchases.models import STATUS_POSTED, Purchase, PurchaseItem
from app.modules.reports.schemas import (
    StockAgeRow, StockComponent, StockGroupRow, StockPiece, StockReport, StockSummaryOut,
)
from app.modules.sales.models import ACTIVE as SALE_ACTIVE
from app.modules.sales.models import OS_RECEIVED, OS_RESTOCKED, OldSilverItem, Sale
from app.modules.transfers import balances
from app.modules.transfers.models import IN_TRANSIT, StockTransfer, StockTransferLine

_ZERO = Decimal("0")
_WQ = Decimal("0.001")

SOURCE_LABELS = {"purchase": "Dealer purchase", "non_tag": "Non-Tag Entry", "old_silver": "Old Silver Receipt",
                 "reacquired": "Reacquired Our Product", "order": "Product Order"}
AGE_BUCKETS = (("0-30 days", 0, 30), ("31-60 days", 31, 60), ("61-90 days", 61, 90), ("91-180 days", 91, 180),
               ("181-365 days", 181, 365), ("Over 365 days", 366, None))
UNKNOWN_AGE = "Unknown age"
# Shown in place of a dealer on a piece retagged from old silver (owner 2026-12-20; mirrored in the
# frontend's inventory/assetDisplay.ts). The piece itself keeps no dealer.
EXCHANGE = "Exchange"
EXCHANGE_KEY = "exchange"

GROUPS = ("product_type", "category", "subcategory", "section", "purity", "dealer", "source")


def _w(v) -> Decimal:
    return Decimal(v or 0).quantize(_WQ)


def age_bucket(age: int | None) -> str:
    if age is None:
        return UNKNOWN_AGE
    for label, lo, hi in AGE_BUCKETS:
        if age >= lo and (hi is None or age <= hi):
            return label
    return AGE_BUCKETS[0][0]


def _back_item():
    """The take-back of a piece as our own product on an active bill (it is back in stock)."""
    return and_(OldSilverItem.own_product.is_(True), OldSilverItem.status == OS_RESTOCKED,
                OldSilverItem.product_id == Product.id)


def _source_expr():
    back = exists(select(OldSilverItem.id).join(Sale, OldSilverItem.sale_id == Sale.id)
                  .where(_back_item(), Sale.status == SALE_ACTIVE))
    return case((back, literal("reacquired")), (Product.old_silver_line_id.is_not(None), literal("old_silver")),
                (Product.order_item_id.is_not(None), literal("order")),
                (Product.purchase_item_id.is_not(None), literal("purchase")), else_=literal("non_tag"))


def _where(today: dt.date, f: dict, here):
    w = [Product.is_deleted.is_(False), Product.status == STATUS_IN_STOCK, Product.branch_id.in_(here)]
    for key, col in (("product_type_id", Product.product_type_id), ("category_id", Product.category_id),
                     ("subcategory_id", Product.subcategory_id), ("section_id", Product.section_id),
                     ("purity_id", Product.purity_id), ("dealer_id", Product.dealer_id)):
        if f.get(key):
            w.append(col == f[key])
    if f.get("source"):
        w.append(_source_expr() == f["source"])
    if f.get("search") and f["search"].strip():
        w.append(or_(ilike(Product.tag_number, f["search"]), ilike(Product.name, f["search"]),
                     ilike(Product.receipt_number, f["search"])))
    if f.get("min_age") is not None:
        w.append(Product.inward_date <= today - dt.timedelta(days=int(f["min_age"])))
    if f.get("age_bucket"):
        label = f["age_bucket"]
        if label == UNKNOWN_AGE:
            w.append(Product.inward_date.is_(None))
        else:
            _l, lo, hi = next(b for b in AGE_BUCKETS if b[0] == label)
            w.append(Product.inward_date <= today - dt.timedelta(days=lo))
            if hi is not None:
                w.append(Product.inward_date >= today - dt.timedelta(days=hi))
    return w


async def _rates(session: AsyncSession, today: dt.date) -> dict[int, Decimal]:
    return {r.purity_id: r.rate_per_gram for r in (await session.execute(
        select(DailyRate).where(DailyRate.rate_date == today))).scalars() if r.rate_per_gram is not None}


def _known_cost():
    return and_(Product.purchase_value.is_not(None), Product.purchase_value > 0)


async def stock_report(session: AsyncSession, codes: set[str], filters: dict, *, page: int = 1,
                       page_size: int = 50, sort: SortParams | None = None) -> StockReport:
    today = business_today()
    cost = can_view_cost(codes)
    where = _where(today, filters, await branches.seen(session))
    s, c = func.sum, func.coalesce
    known = _known_cost()
    n, gw, lw, nw, pw, kv, kn = (await session.execute(select(
        func.count(Product.id), c(s(Product.gross_wt), 0), c(s(Product.less_wt), 0), c(s(Product.net_wt), 0),
        c(s(Product.pure_wt), 0), c(s(case((known, Product.purchase_value), else_=0)), 0),
        c(s(case((known, 1), else_=0)), 0)).where(*where))).one()
    rates = await _rates(session, today)
    value, valued, unrated, no_purity = _ZERO, 0, 0, 0
    for purity_id, cnt, net in (await session.execute(
            select(Product.purity_id, func.count(Product.id), c(s(Product.net_wt), 0))
            .where(*where).group_by(Product.purity_id))).all():
        if purity_id is None:
            no_purity += cnt
        elif purity_id in rates:
            value += money(_w(net) * rates[purity_id])
            valued += cnt
        else:
            unrated += cnt
    weight_piece = or_(Product.transaction_type.is_(None), Product.transaction_type != "piece")
    has_sale = and_(Product.sale_mc > 0, Product.sale_mc_type.in_(["/gm", "/pcs"]))
    markup = (await session.execute(select(c(s(case((has_sale, Product.net_sale_mc - Product.net_mc), else_=0)), 0))
                                    .where(*where, weight_piece))).scalar_one()
    summary = StockSummaryOut(
        pieces=int(n), gross_wt=_w(gw), less_wt=_w(lw), net_wt=_w(nw), pure_wt=_w(pw),
        known_value=money(kv) if cost else None, known_value_pieces=int(kn), unknown_cost_pieces=int(n) - int(kn),
        metal_value=money(value) if valued else None, valued_pieces=valued, unrated_pieces=unrated,
        no_purity_pieces=no_purity, rate_date=today, expected_markup=money(markup) if cost else None)
    groups = {g: await _group(session, where, g, cost) for g in GROUPS}
    ageing, ageing_by_category = await _ageing(session, where, today, cost, int(n))
    pieces, total = await _pieces(session, where, today, cost, page, page_size, sort)
    return StockReport(as_of=today, can_view_cost=cost, summary=summary, groups=groups, ageing=ageing,
                       ageing_by_category=ageing_by_category, components=await components(session),
                       rows=pieces, total=total)


async def _group(session: AsyncSession, where, group: str, cost: bool) -> list[StockGroupRow]:
    s, c = func.sum, func.coalesce
    known = _known_cost()
    if group == "source":
        key, label, j = _source_expr(), _source_expr(), None
    else:
        model, fk, name = {
            "product_type": (ProductType, Product.product_type_id, ProductType.name),
            "category": (ProductCategory, Product.category_id, ProductCategory.name),
            "subcategory": (ProductSubcategory, Product.subcategory_id, ProductSubcategory.name),
            "section": (ProductSection, Product.section_id, ProductSection.name),
            "purity": (Purity, Product.purity_id, Purity.label),
            "dealer": (Dealer, Product.dealer_id, Dealer.name),
        }[group]
        key, label, j = fk, name, (model, fk == model.id)
    pt = aliased(ProductType)
    if group == "dealer":
        # Retagged old silver has no dealer: its own row, apart from Non-Tag entries without one.
        key = case((and_(Product.dealer_id.is_(None), Product.old_silver_line_id.is_not(None)), literal(EXCHANGE_KEY)),
                   else_=func.cast(Product.dealer_id, String))
    # A purity belongs to one product type, and types can share a value (92.5 for Silver and for Silver
    # Articles): purity rows carry the type in their own column so the rows are told apart (owner 2026-12-20).
    ptype = func.coalesce(pt.name, "") if group == "purity" else literal("")
    stmt = select(key, label, ptype, func.count(Product.id), c(s(Product.gross_wt), 0), c(s(Product.net_wt), 0),
                  c(s(Product.pure_wt), 0), c(s(case((known, Product.purchase_value), else_=0)), 0),
                  c(s(case((known, 0), else_=1)), 0)).select_from(Product)
    if j:
        stmt = stmt.outerjoin(*j)
    if group == "purity":
        stmt = stmt.outerjoin(pt, Purity.product_type_id == pt.id)
    rows = (await session.execute(stmt.where(*where).group_by(key, label, ptype).order_by(label, ptype))).all()
    out = []
    for k, lab, typ, n, g, nt, p, kv, unk in rows:
        if group == "source":
            lab = SOURCE_LABELS.get(k, k)
        elif group == "dealer" and k == EXCHANGE_KEY:
            lab = EXCHANGE
        out.append(StockGroupRow(key=str(k) if k is not None else "", label=lab or "Not set", product_type=typ or "",
                                 pieces=int(n),
                                 gross_wt=_w(g), net_wt=_w(nt), pure_wt=_w(p), known_value=money(kv) if cost else None,
                                 unknown_cost_pieces=int(unk)))
    return out


async def _ageing(session: AsyncSession, where, today: dt.date, cost: bool, total: int):
    s, c = func.sum, func.coalesce
    known = _known_cost()
    rows = (await session.execute(
        select(Product.inward_date, ProductCategory.name, func.count(Product.id), c(s(Product.gross_wt), 0),
               c(s(Product.pure_wt), 0), c(s(case((known, Product.purchase_value), else_=0)), 0))
        .select_from(Product).outerjoin(ProductCategory, Product.category_id == ProductCategory.id)
        .where(*where).group_by(Product.inward_date, ProductCategory.name))).all()
    labels = [b[0] for b in AGE_BUCKETS] + [UNKNOWN_AGE]

    def blank():
        return {lab: [0, _ZERO, _ZERO, _ZERO] for lab in labels}
    overall, by_cat = blank(), {}
    for day, cat, n, g, p, kv in rows:
        lab = age_bucket((today - day).days if day else None)
        for acc in (overall, by_cat.setdefault(cat or "Not set", blank())):
            a = acc[lab]
            a[0] += int(n)
            a[1] += Decimal(g or 0)
            a[2] += Decimal(p or 0)
            a[3] += Decimal(kv or 0)

    def out(acc, of: int, category: str = "") -> list[StockAgeRow]:
        return [StockAgeRow(category=category, bucket=lab, pieces=a[0], gross_wt=_w(a[1]), pure_wt=_w(a[2]),
                            known_value=money(a[3]) if cost else None,
                            pct=(Decimal(a[0] * 100) / of).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if of else Decimal("0.00"))
                for lab, a in acc.items()]
    flat = []
    for cat in sorted(by_cat):
        acc = by_cat[cat]
        flat += [r for r in out(acc, sum(v[0] for v in acc.values()), cat) if r.pieces]
    return out(overall, total), flat


async def _pieces(session: AsyncSession, where, today: dt.date, cost: bool, page: int, page_size: int,
                  sort: SortParams | None = None):
    total = (await session.execute(select(func.count(Product.id)).where(*where))).scalar_one()
    BackSale = aliased(Sale)
    # Worked out once for all pieces; once for each piece took a minute with some years of bills.
    back = (select(OldSilverItem.product_id, func.max(BackSale.bill_date).label("day"))
            .join(BackSale, OldSilverItem.sale_id == BackSale.id)
            .where(OldSilverItem.own_product.is_(True), OldSilverItem.status == OS_RESTOCKED, BackSale.status == SALE_ACTIVE)
            .group_by(OldSilverItem.product_id).subquery())
    back_date = back.c.day
    stmt = (
        select(Product, _source_expr().label("source"), Purchase.id, Purchase.receipt_no, OldSilverBatch.id,
               OldSilverBatch.batch_no, back_date.label("back"), ProductOrderItem.order_id)
        .outerjoin(PurchaseItem, Product.purchase_item_id == PurchaseItem.id)
        .outerjoin(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .outerjoin(OldSilverBatchLine, Product.old_silver_line_id == OldSilverBatchLine.id)
        .outerjoin(OldSilverBatch, OldSilverBatchLine.batch_id == OldSilverBatch.id)
        .outerjoin(ProductOrderItem, Product.order_item_id == ProductOrderItem.id)
        .outerjoin(back, back.c.product_id == Product.id)
        .where(*where).order_by(*order_for(sort, _piece_sorts(back_date, cost),
                                           [Product.inward_date.is_(None), Product.inward_date], [Product.id])))
    # Only the keys are sorted; whole records are read for this page alone.
    ids = list((await session.execute(stmt.with_only_columns(Product.id, maintain_column_froms=True)
                                      .limit(page_size).offset((page - 1) * page_size))).scalars())
    rows = (await session.execute(stmt.where(Product.id.in_(ids)))).unique().all() if ids else []
    out = []
    for p, src, pid, rno, bid, bno, back, oid in rows:
        age = (today - p.inward_date).days if p.inward_date else None
        out.append(StockPiece(
            id=p.id, tag_number=p.tag_number, name=p.name, source=src, source_label=SOURCE_LABELS[src],
            purchase_id=pid, receipt_no=rno or p.receipt_number or "", batch_id=bid, batch_no=bno or "", order_id=oid,
            dealer=p.dealer.name if p.dealer else (EXCHANGE if p.old_silver_line_id else ""), inward_date=p.inward_date, returned_to_stock=back,
            product_type=p.product_type.name if p.product_type else "",
            category=p.category.name if p.category else "", subcategory=p.subcategory.name if p.subcategory else "",
            section=p.section.name if p.section else "", purity=p.purity.label if p.purity else "",
            gross_wt=_w(p.gross_wt), net_wt=_w(p.net_wt), pure_wt=_w(p.pure_wt),
            purchase_mc=money(p.mc) if cost else None, mc_type=p.mc_type or "", sale_mc=money(p.sale_mc),
            sale_mc_type=p.sale_mc_type or "", purchase_value=(money(p.purchase_value)
                                                              if cost and p.purchase_value is not None else None),
            cost_known=bool(p.purchase_value and p.purchase_value > 0),
            sale_value=money(p.sale_price) if p.sale_price is not None else None, status=p.status,
            age_days=age, age_bucket=age_bucket(age)))
    return out, int(total)


def _piece_sorts(back_date, cost: bool) -> dict:
    """Stock pieces: screen column key -> sort expression (cost columns only with sale:view_cost)."""
    age = Reversed(Product.inward_date)              # older inward date = more days in stock
    return {
        "tag": Product.tag_number, "name": Product.name,
        "src": case(SOURCE_LABELS, value=_source_expr()),
        "ref": func.coalesce(func.nullif(Purchase.receipt_no, ""), func.nullif(Product.receipt_number, ""),
                             OldSilverBatch.batch_no),
        "dealer": func.coalesce(name_of(Dealer, "name", Product.dealer_id),
                                case((Product.old_silver_line_id.is_not(None), literal(EXCHANGE)))),
        "in": Product.inward_date, "back": back_date,
        "pt": name_of(ProductType, "name", Product.product_type_id),
        "cat": name_of(ProductCategory, "name", Product.category_id),
        "sub": name_of(ProductSubcategory, "name", Product.subcategory_id),
        "sec": name_of(ProductSection, "name", Product.section_id), "pur": name_of(Purity, "label", Product.purity_id),
        "gw": Product.gross_wt, "nw": Product.net_wt, "pw": Product.pure_wt, "smc": Product.sale_mc,
        "pmc": Product.mc if cost else None, "pv": case((_known_cost(), Product.purchase_value)) if cost else None,
        "age": age, "bucket": age}


async def components(session: AsyncSession) -> list[StockComponent]:
    """The other stock stages, each on its own (never added together or to saleable stock)."""
    s, c, here = func.sum, func.coalesce, await branches.seen(session)
    T, L = StockTransfer, StockTransferLine
    arrived = select(L.purchase_item_id).join(T, L.transfer_id == T.id).where(T.to_branch_id.in_(here), L.received_pcs > 0)
    # A line that is tagged completely and never left its branch has nothing pending; after some years that is nearly every line.
    done = (select(Product.purchase_item_id, func.count(Product.id).label("pcs"), s(Product.gross_wt).label("g"))
            .where(Product.is_deleted.is_(False), Product.purchase_item_id.is_not(None)).group_by(Product.purchase_item_id).subquery())
    lines = list((await session.execute(
        select(PurchaseItem).options(noload("*"), load_only(PurchaseItem.purchase_id, PurchaseItem.pcs, PurchaseItem.gross_wt,
                                                            PurchaseItem.transaction_type)).join(Purchase, PurchaseItem.purchase_id == Purchase.id)
        .outerjoin(done, done.c.purchase_item_id == PurchaseItem.id)
        .where(or_(done.c.pcs.is_(None), done.c.pcs < c(PurchaseItem.pcs, 0), done.c.g < c(PurchaseItem.gross_wt, 0),
                   PurchaseItem.id.in_(select(L.purchase_item_id).where(L.purchase_item_id.is_not(None)))),
               Purchase.is_deleted.is_(False), Purchase.status == STATUS_POSTED,
               or_(Purchase.branch_id.in_(here), PurchaseItem.id.in_(arrived)), PurchaseItem.is_deleted.is_(False)))).scalars())
    pend_q, pend_g = 0, _ZERO
    for branch_id in here:
        for use in (await balances.line_use(session, lines, branch_id=branch_id)).values():
            pend_q += max(use.pending_qty, 0)
            pend_g += max(use.pending_g, _ZERO)
    live = and_(Product.is_deleted.is_(False))
    receipt_lines = (await session.execute(
        select(OldSilverBatchLine.id, OldSilverBatchLine.gross_wt).join(OldSilverBatch)
        .where(OldSilverBatch.kind == RECEIPT, OldSilverBatch.status == OPEN, OldSilverBatchLine.is_active.is_(True),
               OldSilverBatchLine.closed.is_(False), OldSilverBatch.branch_id.in_(here)))).all()
    tagged_os = dict((await session.execute(
        select(Product.old_silver_line_id, c(s(Product.gross_wt), 0))
        .where(live, Product.old_silver_line_id.in_([i for i, _ in receipt_lines] or [0]))
        .group_by(Product.old_silver_line_id))).all())
    os_pending = sum((max(Decimal(g or 0) - Decimal(tagged_os.get(i, 0)), _ZERO) for i, g in receipt_lines), _ZERO)
    aw_n, aw_g, aw_p = (await session.execute(
        select(func.count(OldSilverItem.id), c(s(OldSilverItem.gross_wt), 0), c(s(OldSilverItem.pure_wt), 0))
        .join(Sale, OldSilverItem.sale_id == Sale.id)
        .where(Sale.is_deleted.is_(False), Sale.status == SALE_ACTIVE, OldSilverItem.own_product.is_(False),
               OldSilverItem.status == OS_RECEIVED, OldSilverItem.branch_id.in_(here)))).one()
    mp_n, mp_g, mp_p = (await session.execute(
        select(func.count(OldSilverBatch.id), c(s(OldSilverBatch.gross_wt), 0), c(s(OldSilverBatch.pure_wt), 0))
        .where(OldSilverBatch.kind == MELTING, OldSilverBatch.status == PENDING, OldSilverBatch.branch_id.in_(here)))).one()
    metal = await metal_stock.balance(session)
    away = []
    if await branches.names(session):                          # with one branch the report is as before
        way = list((await session.execute(select(L).join(T, L.transfer_id == T.id).where(
            L.status == IN_TRANSIT, T.from_branch_id.in_(here)))).scalars())
        away = [StockComponent(key="on_the_way", label="On the way to another branch", count=sum(ln.left_pcs for ln in way),
                               gross_wt=_w(sum((ln.left_wt for ln in way), _ZERO)), pure_wt=None,
                               note="Sent from here and not yet received, sent back or settled (Stock Transfer).")]
    return [
        StockComponent(key="pending_purchase", label="Purchases not yet tagged", count=pend_q, gross_wt=_w(pend_g),
                       pure_wt=None, note="Posted purchase lines: pieces and gross weight still to tag (after "
                                          "untagged returns)."),
        StockComponent(key="pending_receipt", label="Old Silver Receipts: weight still to tag",
                       count=len(receipt_lines), gross_wt=_w(os_pending), pure_wt=None,
                       note="Open receipt lines not closed: gross weight not yet tagged."),
        StockComponent(key="awaiting", label="Old silver awaiting processing", count=int(aw_n), gross_wt=_w(aw_g),
                       pure_wt=_w(aw_p), note="Exchange items received and not yet put in a melting or a receipt."),
        StockComponent(key="melting_pending", label="Melting pending", count=int(mp_n), gross_wt=_w(mp_g),
                       pure_wt=_w(mp_p), note="Melting batches not yet processed (pure weight as taken on the bills)."),
        StockComponent(key="shop_metal", label="Shop Metal Stock", count=None, gross_wt=None, pure_wt=_w(metal),
                       note="Pure-equivalent metal held by the shop (append-only movement ledger)."),
        *away,
    ]
