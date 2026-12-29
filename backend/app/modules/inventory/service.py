"""Inventory (product item) business logic."""
import datetime as dt
from decimal import Decimal

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common.list_query import ListParams, Reversed, apply_list_query, ilike, name_of, paginate, user_name_of
from app.common.dates import business_today
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, raise_field_errors, reference_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.branches import service as branches
from app.modules.dealers.models import Dealer
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.inventory import charges, numbering
from app.modules.inventory.models import Product
from app.modules.inventory.schemas import (
    InventorySummary,
    NonTagCreate,
    ProductCreate,
    ProductListRow,
)
from app.modules.metal_rates.models import Purity
from app.modules.product_categories.models import ProductCategory
from app.modules.product_labels.models import ProductLabel
from app.modules.product_sections.models import ProductSection
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.rbac.models import User


_SCALAR = [
    "tag_number", "rfid_tag_number", "tray_no", "huid", "receipt_number", "inward_date", "name",
    "product_type_id", "category_id", "subcategory_id", "purity_id", "floor_id",
    "section_id", "weight_range_id", "inward_type_id", "order_type_id",
    "product_label_id", "dealer_id", "purchase_order_number", "pcs", "pcs_rate",
    "purchase_rate", "gross_wt", "less_wt", "net_mc", "mc", "mc_type", "sale_mc", "wastage",
    "wastage_type", "sale_wastage", "sale_wastage_type", "hm_charge", "hm_tax_pct", "is_stone_product", "stone_pcs",
    "stone_wt", "stone_cost", "product_video", "brand", "description",
    "placeholder1", "placeholder2", "allow_ecatalogue", "sale_price",
]

COST_PERMISSION = "sale:view_cost"


def can_view_cost(codes: set[str]) -> bool:
    """Purchase Value (and later Markup) is internal: only for ``sale:view_cost``."""
    return "*" in codes or COST_PERMISSION in codes


# A Piece item's Purchase Piece Price is its cost (owner 2026-12-24), and a Piece item tagged from a purchase has
# Total Amount = that price: both are hidden like the Purchase Value.
_IS_PIECE = Product.transaction_type == charges.PIECE
_PCS_RATE_SHOWN = case((_IS_PIECE, None), else_=Product.pcs_rate)
_TOTAL_SHOWN = case((and_(_IS_PIECE, Product.purchase_item_id.isnot(None)), None), else_=Product.total_amount)


def hides_total(row) -> bool:
    """Whether the row's Total Amount is its purchase cost (a Piece item tagged from a purchase)."""
    return row.transaction_type == charges.PIECE and row.purchase_item_id is not None


def strip_cost(row, codes: set[str]):
    """Remove the cost from a row/detail sent to a user without the permission: the Purchase Value, and on a Piece
    item the Purchase Piece Price (with the Total Amount of a tagged one)."""
    if not can_view_cost(codes):
        row.purchase_value = None
        row.gst_cost = None
        if row.transaction_type == charges.PIECE:
            row.pcs_rate = None
            if hides_total(row):
                row.total_amount = None
    return row


async def _purity_value(session: AsyncSession, purity_id: int | None) -> Decimal:
    if purity_id is None:
        return Decimal("0")
    p = (await session.execute(select(Purity.value).where(Purity.id == purity_id))).scalar_one_or_none()
    return Decimal(p) if p is not None else Decimal("0")


_WT_Q = Decimal("0.001")


def _q(value: Decimal, q: Decimal) -> Decimal:
    return Decimal(value).quantize(q)


def sale_mc_type_of(data) -> str:
    """The Sale MC Type sent, or (earlier clients) the MC Type when it is a valid one."""
    chosen = getattr(data, "sale_mc_type", None)
    if chosen:
        return chosen
    return data.mc_type if data.mc_type in charges.SALE_MC_TYPES else "/gm"


async def _compute(session: AsyncSession, data) -> dict:
    net_wt = (data.gross_wt or Decimal("0")) - (data.less_wt or Decimal("0"))
    pv = await _purity_value(session, data.purity_id)
    pure_wt = (net_wt * pv / Decimal("100")) if pv else Decimal("0")
    hm_charge = money(data.hm_charge)
    hm_with_tax = hm_charge + money(hm_charge * (data.hm_tax_pct or Decimal("0")) / Decimal("100"))
    total = data.total_amount
    if total is None:
        total = money(data.pcs_rate) * Decimal(data.pcs or 0)
    # Sale MC amount, in the Sale MC Type (owner 2026-12-12, decision E; until then it shared
    # the MC Type), the same rule as tagging: /pcs flat, /gm rate x net weight, % of the metal
    # value at sale (unknown before the sale: 0; the dashboard leaves the piece out).
    sale_mc_type = sale_mc_type_of(data)
    net_sale_mc = charges.sale_mc_amount(getattr(data, "sale_mc", None) or 0, sale_mc_type, net_wt)
    return {
        "sale_mc_type": sale_mc_type,
        "net_sale_mc": net_sale_mc,
        "net_wt": _q(net_wt, _WT_Q),
        "pure_wt": _q(pure_wt, _WT_Q),
        "hm_with_tax": hm_with_tax,
        "total_amount": money(total),
    }


# Non-Tag Entry: the master-data fields that must be chosen (approved business rule).
_NON_TAG_REQUIRED = (
    ("product_type_id", "Product Type", ProductType),
    ("category_id", "Category", ProductCategory),
    ("subcategory_id", "Subcategory", ProductSubcategory),
    ("purity_id", "Purity", Purity),
    ("section_id", "Section", ProductSection),
)
# Optional references: checked only when given.
_NON_TAG_OPTIONAL = (
    ("dealer_id", "Dealer", Dealer, None),
    ("product_label_id", "Product Label", ProductLabel, None),
    ("floor_id", "Floor", LookupItem, LookupCategory.FLOOR),
    ("weight_range_id", "Weight Range", LookupItem, LookupCategory.WEIGHT_RANGE),
    ("inward_type_id", "Inward Type", LookupItem, LookupCategory.INWARD_TYPE),
    ("order_type_id", "Order Type", LookupItem, LookupCategory.ORDER_TYPE),
)


async def validate_non_tag_entry(session: AsyncSession, data: ProductCreate) -> None:
    """Raises one 422 with every Non-Tag Entry problem (``non_tag_errors``)."""
    raise_field_errors(await non_tag_errors(session, data), "Cannot save this Non-Tag Entry: ")


async def non_tag_errors(session: AsyncSession, data) -> dict[str, str]:
    """Approved Non-Tag Entry rules, checked before anything is written (also when a
    direct entry is edited, ERP-DEV-033):

    * Product Type, Category, Subcategory, Purity and Section are required, and every
      chosen reference (also the optional Dealer, Product Label and lookups) must exist;
    * the Subcategory must belong to the Category (same rule as purchase lines);
    * Gross Wt is required and > 0; Less Wt may not be negative or exceed Gross Wt, so
      Net Wt (= Gross - Less) stays between 0 and Gross Wt;
    * Sale MC is required and > 0 (Phase 3, owner 2026-12-09: a direct entry is always a
      weight item, so making charges apply). Purchase MC / Net MC are unchanged.

    A Piece Rate entry (owner 2026-12-24, ``transaction_type`` "piece") has no Purity, weight or Sale MC: it needs a
    Purchase Value > 0, a Sale Value > 0 and Pcs >= 1 (``charges.non_tag_piece_errors``).

    Returns every problem as {field: message} (``details.field_errors`` of the 422)."""
    errors: dict[str, str] = {}
    piece = getattr(data, "transaction_type", None) == charges.PIECE
    required = [r for r in _NON_TAG_REQUIRED if not (piece and r[0] == "purity_id")]
    for f, label, _model in required:
        if getattr(data, f) is None:
            errors[f] = f"{label} is required."
    if piece:
        errors.update(charges.non_tag_piece_errors(purchase_value=getattr(data, "purchase_value", None),
                                                   sale_value=getattr(data, "sale_price", None), pcs=data.pcs))
    else:
        gross = data.gross_wt
        less = data.less_wt or Decimal("0")
        if gross is None or gross <= 0:
            errors["gross_wt"] = "Gross Wt is required and must be greater than 0."
        if less < 0:
            errors["less_wt"] = "Less Wt cannot be negative (Net Wt cannot be more than Gross Wt)."
        elif gross is not None and gross > 0 and less > gross:
            errors["less_wt"] = "Less Wt cannot be more than Gross Wt (Net Wt cannot be negative)."
        mc_error = charges.sale_mc_error(data.sale_mc, getattr(data, "sale_price", None))
        if mc_error:
            errors["sale_mc"] = mc_error
        if getattr(data, "sale_mc_type", None) and data.sale_mc_type not in charges.SALE_MC_TYPES:
            errors["sale_mc_type"] = "Sale MC Type must be /gm, /pcs or %."
        if getattr(data, "sale_wastage_type", "%") not in charges.SALE_WASTAGE_TYPES:
            errors["sale_wastage_type"] = "Sale Wst Type must be %, /gm or /pcs."
    refs = [Ref(f, label, model, getattr(data, f)) for f, label, model in required]
    refs += [Ref(f, label, model, getattr(data, f), cat) for f, label, model, cat in _NON_TAG_OPTIONAL]
    for f, msg in (await reference_errors(session, refs)).items():
        errors.setdefault(f, msg)
    if "category_id" not in errors and "subcategory_id" not in errors and data.subcategory_id:
        sub = await session.get(ProductSubcategory, data.subcategory_id)
        if sub is not None and sub.category_id is not None and sub.category_id != data.category_id:
            errors["subcategory_id"] = f"Subcategory '{sub.name}' does not belong to the selected Category."
    return errors


async def _new_entry_errors(session: AsyncSession, data: ProductCreate) -> dict[str, str]:
    """Rules of a NEW Non-Tag Entry (owner 2026-12-22, items 5 and 9); an existing entry is
    never re-checked against them."""
    errors: dict[str, str] = {}
    if data.transaction_type == charges.PIECE:
        return errors            # weight, purity, rate, wastage and MC are not used (non_tag_errors checks the rest)
    purity = await session.get(Purity, data.purity_id) if data.purity_id else None
    if purity is not None and data.product_type_id:
        if purity is not None and purity.product_type_id != data.product_type_id:
            errors["purity_id"] = "That purity is not one of the selected Product Type."
        elif purity is not None and not purity.is_active:
            errors["purity_id"] = "That purity is no longer active."
    if data.mc_type not in charges.NON_TAG_MC_TYPES:
        errors["mc_type"] = "MC Type must be /gm, /pcs or %."
    if data.wastage_type != "%":
        errors["wastage_type"] = "Purchase Wastage is a percentage (%) on a Non-Tag Entry."
    if data.wastage is None or data.wastage < 0:
        errors["wastage"] = "Purchase Wastage cannot be negative."
    if data.mc is None or data.mc < 0:
        errors["mc"] = "Purchase MC cannot be negative."
    if data.purchase_rate is None or data.purchase_rate <= 0:
        errors["purchase_rate"] = "Purchase Silver Rate is required and must be greater than 0."
    if not data.pcs or data.pcs < 1:
        errors["pcs"] = "Pcs must be at least 1."
    if (purity is not None and "wastage" not in errors and "sale_wastage" not in data.model_fields_set
            and charges.non_tag_sale_wastage(purity.value, data.wastage) is None):
        errors["sale_wastage"] = ("Purity + Purchase Wastage is above 100%, so there is no default Sale Wastage: "
                                  "enter the Sale Wastage (0 or more).")
    return errors


def _age_days(inward: dt.date | None) -> int:
    if not inward:
        return 0
    return max((business_today() - inward).days, 0)


async def _added_by_names(session: AsyncSession, products: list[Product]) -> dict[int, str]:
    return await _user_names(session, {p.created_by for p in products})


def _order_update(refs: dict) -> dict:
    from app.modules.inventory.schemas import OrderRef
    return {k: OrderRef(**v) for k, v in refs.items() if v}


def to_row(product: Product, names: dict[int, str]) -> ProductListRow:
    row = ProductListRow.model_validate(product)
    row.age_days = _age_days(product.inward_date)
    if product.created_by:
        row.added_by_name = names.get(product.created_by, "")
    return row


async def _user_names(session: AsyncSession, ids: set[int]) -> dict[int, str]:
    ids = {i for i in ids if i}
    if not ids:
        return {}
    rows = (
        await session.execute(
            select(User.id, User.full_name, User.username).where(User.id.in_(ids))
        )
    ).all()
    return {r.id: (r.full_name or r.username) for r in rows}


async def build_detail(session: AsyncSession, product: Product) -> "ProductDetail":
    """Full read-only detail: computed age + created/updated user names."""
    from app.modules.inventory.schemas import ProductDetail
    names = await _user_names(session, {product.created_by, product.updated_by})
    detail = ProductDetail.model_validate(product)
    detail.age_days = _age_days(product.inward_date)
    detail.added_by_name = names.get(product.created_by, "")
    detail.updated_by_name = names.get(product.updated_by, "")
    if product.status == STATUS_VOIDED and product.voided_by:
        detail.voided_by_name = (await _user_names(session, {product.voided_by})).get(
            product.voided_by, ""
        )
    if product.purchase_item_id:
        await _overlay_purchase(session, product, detail)
    from app.modules.orders.reservations import order_refs
    detail = detail.model_copy(update=_order_update((await order_refs(session, [product]))[product.id]))
    return detail


async def _overlay_purchase(session: AsyncSession, product: Product, detail) -> None:
    """Purchase-derived fields come from the linked Purchase / Purchase Item, not
    from the copies taken at tagging time, so an authorised amendment of the
    purchase is reflected on the tag. Item-specific fields entered during tagging
    (weights, MC, wastage, piece rate, H/M, current section) are left untouched."""
    from app.modules.inventory.schemas import LabelRef, NameRef
    from app.modules.purchases.models import Purchase, PurchaseItem

    item = await session.get(PurchaseItem, product.purchase_item_id)
    if item is None:
        return
    purchase = await session.get(Purchase, item.purchase_id)
    if purchase is None:
        return
    detail.purchase_id = purchase.id
    detail.purchase_line_no = item.line_no
    detail.purchase_date = purchase.transaction_date
    detail.receipt_number = purchase.receipt_no or detail.receipt_number
    detail.purchase_order_number = purchase.invoice_no
    detail.dealer = NameRef(id=purchase.dealer.id, name=purchase.dealer.name) if purchase.dealer else None
    if purchase.product_type:
        detail.product_type = LabelRef(id=purchase.product_type.id, label=purchase.product_type.label)
    # Category / Subcategory are the piece's own (Phase 3 item 10; editable since ERP-DEV-033),
    # so they are not replaced by the purchase line's.


def _visible(include_voided: bool):
    """Live rows; optionally also voided pieces (kept for traceability, never stock)."""
    live = Product.is_deleted.is_(False)
    return or_(live, Product.status == STATUS_VOIDED) if include_voided else live


async def get_by_tag(session: AsyncSession, tag_number: str) -> Product:
    """Find the Asset: live pieces and voided ones (shown read-only as VOIDED)."""
    p = (
        await session.execute(
            select(Product).where(
                func.lower(Product.tag_number) == tag_number.strip().lower(),
                _visible(True),
            )
        )
    ).scalar_one_or_none()
    p = await branches.known(session, p)
    if p is None:
        not_found = f"No inventory item found for Tag '{tag_number}'"
        # Only when NO record carries the number (not even a hidden one) is an 8-digit number
        # with a wrong check digit reported as probably mistyped. Historical Tag Numbers are
        # never checked against the new format.
        hidden = (await session.execute(select(Product.id).where(
            func.lower(Product.tag_number) == tag_number.strip().lower()).limit(1))).first()
        raise NotFoundError(not_found if hidden else numbering.lookup_miss_message(tag_number, not_found))
    return p


def _list_sorts(cost: bool) -> dict:
    """Sort-only keys of the Inventory List (owner 2026-12-20): linked names, Age (days) (inward date,
    reversed) and Added By. Purchase Value sorts only for holders of sale:view_cost."""
    from app.modules.lookups.models import LookupItem
    from app.modules.metal_rates.models import Purity
    from app.modules.product_categories.models import ProductCategory
    from app.modules.product_sections.models import ProductSection
    from app.modules.product_subcategories.models import ProductSubcategory
    from app.modules.product_types.models import ProductType

    lookup = {k: name_of(LookupItem, "label", getattr(Product, f"{k}_id"))
              for k in ("floor", "weight_range", "inward_type", "order_type")}
    return {
        **lookup,
        "stock_status": Product.status,
        "age_days": Reversed(Product.inward_date),
        "product_type": name_of(ProductType, "name", Product.product_type_id),
        "category": name_of(ProductCategory, "name", Product.category_id),
        "subcategory": name_of(ProductSubcategory, "name", Product.subcategory_id),
        "purity": name_of(Purity, "label", Product.purity_id),
        "section": name_of(ProductSection, "name", Product.section_id),
        "added_by_name": user_name_of(Product.created_by),
        # Without sale:view_cost a Piece item's cost never orders the list (it sorts as blank).
        **({} if cost else {"purchase_value": None, "gst_cost": None, "pcs_rate": _PCS_RATE_SHOWN}),
    }


async def list_inventory(
    session: AsyncSession,
    params: ListParams,
    *,
    filters: dict[str, str] | None = None,
    status: str | None = None,
    receipt_no: str | None = None,
    ids: dict[str, int | None] | None = None,
    cost: bool = False,
):
    """Inventory List (ERP-DEV-012 filters: all given must match). ``status`` "all" (or
    empty) lists every status. ``receipt_no`` also finds pieces by their purchase's earlier
    Receipt No (ERP-DEV-006). ``ids``: exact Category / Subcategory / Section / Product Type."""
    from app.modules.purchases.models import Purchase, PurchaseItem   # no import cycle

    dealer_alias = aliased(Dealer)
    stmt = (
        select(Product)
        .outerjoin(dealer_alias, Product.dealer_id == dealer_alias.id)
        .where(Product.is_deleted.is_(False), await branches.shown(session, Product.branch_id))
    )
    if status and status != "all":
        stmt = stmt.where(Product.status == status)
    if receipt_no and receipt_no.strip():
        earlier = (select(PurchaseItem.id).join(Purchase, Purchase.id == PurchaseItem.purchase_id)
                   .where(ilike(Purchase.original_receipt_no, receipt_no)))
        stmt = stmt.where(or_(ilike(Product.receipt_number, receipt_no), Product.purchase_item_id.in_(earlier)))
    for field, value in (ids or {}).items():
        if value:
            stmt = stmt.where(getattr(Product, field) == value)

    columns = {
        "tag_number": Product.tag_number,
        "receipt_number": Product.receipt_number,
        "name": Product.name,
        "inward_date": Product.inward_date,
        "huid": Product.huid,
        "rfid_tag_number": Product.rfid_tag_number,
        "tray_no": Product.tray_no,
        "dealer": dealer_alias.name,
        "total_amount": Product.total_amount if cost else _TOTAL_SHOWN,
        "net_wt": Product.net_wt,
    }
    stmt = apply_list_query(
        stmt,
        columns,
        params,
        search_fields=["tag_number", "receipt_number", "name", "huid", "rfid_tag_number"],
        filters=filters,
        sorts=_list_sorts(cost), model=Product,
        default_sort=Product.inward_date.desc(),
        tiebreak=Product.id,
    )
    result = await paginate(session, stmt, params.page, params.page_size)
    names = await _added_by_names(session, result.items)
    from app.modules.orders.reservations import order_refs
    orders = await order_refs(session, result.items)
    rows = [to_row(p, names).model_copy(update=_order_update(orders[p.id])) for p in result.items]

    # Summary across EVERY row matching the search and filters (the same query), not just the page.
    matching = stmt.with_only_columns(Product.id).order_by(None)
    agg = (
        await session.execute(
            select(
                func.count(),
                func.coalesce(func.sum(Product.pcs), 0),
                func.coalesce(func.sum(Product.gross_wt), 0),
                func.coalesce(func.sum(Product.net_wt), 0),
                func.coalesce(func.sum(Product.pure_wt), 0),
                # Without sale:view_cost the tagged Piece items' Total Amount (their cost) is left out.
                func.coalesce(func.sum(Product.total_amount if cost else _TOTAL_SHOWN), 0),
            ).where(Product.id.in_(matching))
        )
    ).one()
    summary = InventorySummary(
        count=agg[0], total_pcs=int(agg[1]),
        # An empty sum is a plain 0 on PostgreSQL: always written with its decimal places.
        total_gross_wt=charges.w3(agg[2]), total_net_wt=charges.w3(agg[3]),
        total_pure_wt=charges.w3(agg[4]), total_amount=money(agg[5]),
    )
    return rows, result.total, summary


async def get_product(
    session: AsyncSession, product_id: int, *, include_voided: bool = False
) -> Product:
    p = (
        await session.execute(
            select(Product).where(Product.id == product_id, _visible(include_voided))
        )
    ).scalar_one_or_none()
    if p is None:
        raise NotFoundError("Product not found")
    return p


async def create_product(
    session: AsyncSession, data: NonTagCreate, actor_user_id: int, branch_id: int
) -> Product:
    """Direct (Non-Tag Entry) creation. Items received on a purchase must come in
    through receipt tagging, so a Receipt Number can't be typed in here — otherwise
    a piece could claim a receipt without counting towards its Tagged/Pending."""
    product = await add_non_tag_product(session, data, actor_user_id, branch_id)
    if data.gst_bill is not None:
        from app.modules.inventory import gst_bill

        await gst_bill.attach(session, product, data.gst_bill, actor_user_id)
    await session.commit()
    return await get_product(session, product.id)


async def add_non_tag_product(
    session: AsyncSession, data: ProductCreate, actor_user_id: int, branch_id: int
) -> Product:
    """The Non-Tag Entry piece: every check, its Purchase Value, its Tag Number and its audit row, in the caller's
    transaction (not committed). Used by Non-Tag Entry and by Add Sale (owner 2026-12-24)."""
    if (data.receipt_number or "").strip():
        raise ValidationError(
            "Purchase ID cannot be entered on a direct entry. Items received on a "
            "purchase must be tagged from that purchase (Products → Add)."
        )
    if (data.tag_number or "").strip():
        # The Tag Number always comes from the shop-wide counter (inventory/numbering.py).
        raise ValidationError(
            "Tag Number cannot be entered: it is generated automatically when the item is saved.",
            details={"field_errors": {"tag_number": "Tag Number is generated automatically; leave it out."}},
        )
    await validate_non_tag_entry(session, data)
    raise_field_errors(await _new_entry_errors(session, data), "Cannot save this Non-Tag Entry: ")
    # Non-Tag Entry (owner 2026-12-22, item 9): the Purchase Value is calculated here (never
    # taken from the client); Less Wt, Pcs Rate, Total Amount, Total P.MC, Floor, Weight Range
    # and Inward Type are no longer entered, so no hidden value is kept; one MC Type for the
    # purchase and the sale MC. H/M is no longer entered (owner 2026-12-12, decision G).
    if data.transaction_type == charges.PIECE:
        # Piece Rate (owner 2026-12-24), like a Piece item tagged from a purchase: no weight, purity, silver rate,
        # wastage or MC. The typed totals are stored exactly; the Purchase Piece Price is derived for display.
        cost = {"purchase_value": money(data.purchase_value)}
        zero = Decimal("0")
        data = data.model_copy(update={
            "purity_id": None, "gross_wt": zero, "less_wt": zero, "purchase_rate": zero,
            "mc": zero, "mc_type": "/pcs", "net_mc": zero, "wastage": zero, "wastage_type": "/pcs",
            "sale_mc": zero, "sale_mc_type": "/pcs", "sale_wastage": zero, "sale_wastage_type": "/pcs",
            "hm_charge": zero, "hm_tax_pct": zero, "floor_id": None, "weight_range_id": None, "inward_type_id": None,
            "pcs_rate": charges.piece_rate_of(data.purchase_value, data.pcs), "total_amount": money(data.sale_price),
        })
    else:
        cost = charges.non_tag_cost(gross=data.gross_wt, purity=await _purity_value(session, data.purity_id),
                                    wastage=data.wastage, rate=data.purchase_rate, mc=data.mc,
                                    mc_type=data.mc_type, pcs=data.pcs)
        data = data.model_copy(update={
            "hm_charge": Decimal("0"), "hm_tax_pct": Decimal("0"), "less_wt": Decimal("0"),
            "pcs_rate": Decimal("0"), "floor_id": None, "weight_range_id": None, "inward_type_id": None,
            "sale_mc_type": data.mc_type, "net_mc": cost["mc_amount"], "total_amount": money(data.sale_price),
        })
    computed = await _compute(session, data)
    scalars = {f: getattr(data, f) for f in _SCALAR}
    # Issued last, after every check, in this transaction (a failure gives the number back).
    (scalars["tag_number"],) = await numbering.allocate(session, 1)
    if not (scalars.get("name") or "").strip():
        scalars["name"] = "Item"  # name is optional in the UI; a placeholder keeps the row valid
    product = Product(
        branch_id=branch_id,
        created_by=actor_user_id,
        updated_by=actor_user_id,
        avail_wt=computed["net_wt"],
        purchase_value=cost["purchase_value"],
        transaction_type=data.transaction_type,
        specifications=[s.model_dump() for s in data.specifications],
        additional_charges=[_charge_json(c) for c in data.additional_charges],
        **scalars,
        **computed,
    )
    session.add(product)
    await session.flush()
    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="product", entity_id=product.id,
        after={"tag": product.tag_number, "name": product.name},
    )
    return product


STATUS_IN_STOCK = "in_stock"
# Retired because its purchase was cancelled (goods reversed to the dealer). The row,
# its Tag Number and its purchase_item_id link are kept for history; never reused.
STATUS_REVERSED = "reversed"
# Sent back to its dealer on an active Purchase Return (2026-12-16). The row keeps its Tag
# Number, details and Purchase Value; it is out of stock, Sales and stock figures. Cancelling
# the return (or removing the piece from it) brings the same row back to in_stock.
STATUS_RETURNED = "returned"
# Given away with a bill or a scheme chit (GST Phase 1B). Out of stock and never sold; cancelling the gift brings the
# same row back to in_stock.
STATUS_GIFTED = "gifted"
# Voided by a user (entered wrongly). Soft-deleted too, so it never counts as stock or
# as Tagged on its purchase line; the Tag Number is retired and never reused.
STATUS_VOIDED = "voided"


def is_tagged(product: Product) -> bool:
    return bool(product.tag_number) and not product.tag_number.startswith("__pending__")


async def reject_update(session: AsyncSession, product_id: int, what: str = "changed") -> None:
    """Photo upload is not offered for inventory items (no change path for media).

    Business attributes are edited through ``editing.edit_product`` (ERP-DEV-033); a piece
    entered against the wrong purchase is voided (``delete_product``) and tagged again."""
    product = await get_product(session, product_id, include_voided=True)
    raise ConflictError(
        f"The photos of inventory item {product.tag_number} cannot be {what} here."
    )


async def _purchase_id_of(session: AsyncSession, product_id: int) -> int | None:
    """The purchase a receipt-tagged piece came from (None for a direct entry).

    Read before any lock is taken: a piece's purchase_item_id is set once at tagging
    and never changes, and a line never moves to another purchase. Only scalar
    columns are selected, so no Product is put in the session's identity map with
    pre-lock state."""
    from app.modules.purchases.models import PurchaseItem

    return (
        await session.execute(
            select(PurchaseItem.purchase_id)
            .join(Product, Product.purchase_item_id == PurchaseItem.id)
            .where(Product.id == product_id)
        )
    ).scalar_one_or_none()


def mark_voided(product: Product, actor_user_id: int, reason: str, now: dt.datetime) -> None:
    """Void + soft delete (the caller checked and locked the piece)."""
    product.status = STATUS_VOIDED
    product.voided_at = now
    product.voided_by = actor_user_id
    product.void_reason = reason
    product.is_deleted = True
    product.deleted_at = now
    product.updated_by = actor_user_id


async def delete_product(
    session: AsyncSession, product_id: int, actor_user_id: int, *, reason: str
) -> None:
    """Void a tagged piece: soft delete with a mandatory reason. Its Tag Number is
    retired (never reused) and, for a receipt-tagged piece, the purchase line's
    Pending Qty goes back up so it can be tagged again."""
    reason = (reason or "").strip()
    if len(reason) < 5:
        raise ValidationError("A reason (at least 5 characters) is required to void an inventory item.")
    # Lock order is purchase -> piece, the same order every purchase operation uses
    # (tagging, amendment and cancellation lock the purchase before touching its pieces).
    # So voiding a receipt-tagged piece is serialised with those operations on every
    # engine — on PostgreSQL the piece lock alone would let a concurrent cancellation
    # reverse (overwrite) a piece voided under it. Direct-entry pieces have no purchase.
    purchase_id = await _purchase_id_of(session, product_id)
    if purchase_id is not None:
        from app.modules.purchases.models import Purchase

        await lock_row(session, Purchase, purchase_id)
    from app.modules.old_silver import service as old_silver

    receipt_id = await old_silver.batch_of_product(session, product_id)   # ERP-DEV-087: receipt -> piece
    if receipt_id is not None:
        from app.modules.old_silver.models import OldSilverBatch

        await lock_row(session, OldSilverBatch, receipt_id)
    await lock_row(session, Product, product_id)
    product = await get_product(session, product_id, include_voided=True)
    if product.status != STATUS_IN_STOCK:
        raise ConflictError(
            f"Inventory item {product.tag_number} is '{product.status}' and cannot be voided."
        )
    from app.modules.orders.reservations import refuse_reserved

    await refuse_reserved(session, [product.id])
    if product.order_item_id is not None:
        # Acquired for a Product Order: its cost was paid with the tagging entry, so the whole entry
        # is undone on the order (pieces and payment together), never one piece alone.
        raise ConflictError(
            f"{product.tag_number} was acquired for Product Order {product.receipt_number}. To correct it, undo its "
            "tagging on that order: the piece is voided and its payment is reversed together.")
    if (product.purchase_item_id or product.old_silver_line_id) and product.tagged_branch_id != product.branch_id:
        # Its goods would wait untagged in a branch where they are not.
        from app.modules.branches.models import Branch

        there = (await session.get(Branch, product.tagged_branch_id)).name
        raise ConflictError(f"{product.tag_number} was tagged at {there}, so it can be voided only there. Send it back first.")
    before_status = product.status
    if product.supplier_bill_id is not None:
        from app.modules.inventory import gst_bill

        await gst_bill.release(session, product, actor_user_id, reason)
    if product.purchase_item_id is not None:
        from app.modules.itc import cost as gst_cost

        await gst_cost.voided(session, product, actor_user_id)
    mark_voided(product, actor_user_id, reason, dt.datetime.now(dt.timezone.utc))
    if product.purchase_item_id is not None:
        # In-stock pieces tagged after this one may move by a paisa (inventory/costing.py).
        from app.modules.inventory import costing
        from app.modules.purchases.models import PurchaseItem

        line = await session.get(PurchaseItem, product.purchase_item_id)
        if line is not None:
            await costing.recalc_line(session, line, actor=actor_user_id,
                                      action="purchase_value_recalc",
                                      context={"after_void_of": product.tag_number})
    if product.old_silver_line_id is not None:
        # Its line can be tagged again; the other pieces' share and the receipt's progress follow.
        await old_silver.after_piece_change(session, product, actor=actor_user_id,
                                            context={"after_void_of": product.tag_number})
    await record_audit(
        session, actor_user_id=actor_user_id, action="void",
        entity_type="product", entity_id=product.id,
        before={
            "tag": product.tag_number, "name": product.name,
            "receipt_number": product.receipt_number,
            "purchase_item_id": product.purchase_item_id,
            "gross_wt": str(product.gross_wt), "status": before_status,
        },
        after={"reason": reason, "status": STATUS_VOIDED},
    )
    await session.commit()


def _charge_json(c) -> dict:
    d = c.model_dump()
    d["value"] = str(d["value"])
    return d
