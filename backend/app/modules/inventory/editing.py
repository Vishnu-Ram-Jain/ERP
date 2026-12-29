"""Editing an inventory asset (ERP-DEV-033, owner 2026-12-09).

Supersedes the rule of 2026-09-25 that tagged inventory is read-only. An authorised
user (``inventory:update``) may correct the business attributes of an asset that is in
stock. Wrong pieces can still be voided.

Never editable: the Tag Number (it never changes, even when the Category or Subcategory
changes), the asset id, its Purchase ID and purchase line, its Dealer, its status, its
Transaction Type and its creation details (Inward Date, created by / at). An asset tagged
against the wrong purchase is voided and tagged again against the right one.

What else an asset accepts depends on how it was created:

* **weight piece** (tagged from a gm or legacy purchase line): classification, Purity,
  Gross Wt, Sale MC and its Sale MC Type (/gm, /pcs, %), Sale Wastage and its type, Sale
  Rate (>= 0) and the descriptive fields. Its Product Type, Invoice No, Purchase Rate, Piece
  Rate, Purchase MC, MC Type, Wastage and Wst Type come from the purchase (owner 2026-12-12,
  decision D: after a Gross Wt change they are taken from the line again,
  ``inventory/charges.py``); Pcs, Less Wt, Net MC and Total Amount (= the Sale Rate) are
  calculated as at tagging. H/M is no longer editable on any asset (decision G).
* **Piece-Rate piece** (tagged from a Piece line): classification, Sale Piece Price (> 0)
  and the descriptive fields. Its Purchase Piece Price (Piece Rate) comes from the purchase
  (read-only since Sales Stage 2) and it has no weight, purity or making charges.

Purchase Value (Sales Stage 2) is never typed: after a Gross Wt change it is recalculated
for the piece and the later in-stock pieces of its line (``inventory/costing.py``).
* **direct entry** (Non-Tag Entry, no purchase): every field of the Non-Tag Entry form
  except the locked ones above, checked with the Non-Tag Entry rules.
* **Piece Rate direct entry** (owner 2026-12-24, ``direct_piece``): classification, Pcs, Purchase Value (> 0, typed;
  only with sale:view_cost), Sale Value (> 0) and the descriptive fields; both values are the total of the entry. It
  has no weight, purity, silver rate, wastage or making charges; its Purchase Piece Price (Purchase Value / Pcs) and
  Total Amount (= the Sale Value) are recalculated.

Calculated values (Net Wt, Pure Wt, Net MC, the Sale MC amount, H/M with tax, Total
Amount) are recalculated with the same rules as tagging / Non-Tag Entry. Editing an asset
changes only that asset: the purchase, its lines, its payments and the dealer ledger are
never touched.

Weight: a weight piece's new Gross Wt is checked under the purchase lock (taken first,
like tagging, amendment, cancellation and voiding), against the line's purchased Gross Wt
minus the weight of the line's other live pieces (GM-012, zero tolerance), so a
concurrent tagging or edit cannot together exceed the line. A decrease frees weight for
tagging.

Every successful edit needs a reason and writes one audit entry (action ``edit``) with
the changed fields' old and new values, in the same transaction. A refused edit writes
nothing.
"""
import datetime as dt
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.models import AuditLog
from app.audit.service import record_audit
from app.common.locking import lock_row
from app.common.money import money
from app.common.references import Ref, raise_field_errors, reference_errors
from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.inventory import charges, service
from app.modules.inventory.models import Product
from app.modules.inventory.schemas import AssetHistoryEntry, ProductEdit
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.product_categories.models import ProductCategory
from app.modules.product_labels.models import ProductLabel
from app.modules.product_sections.models import ProductSection
from app.modules.product_specifications import service as specifications
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType

REASON_MIN = 5
_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")

# Never editable (sent with a different value: refused).
LOCKED = {
    "id": "Asset ID",
    "tag_number": "Tag Number",
    "receipt_number": "Purchase ID",
    "purchase_item_id": "Purchase line",
    "dealer_id": "Dealer",
    "status": "Status",
    "transaction_type": "Transaction Type",
    "inward_date": "Inward Date",
    "branch_id": "Branch",
    "created_by": "Created By",
    "created_at": "Created On",
}

# Every field an edit may carry (the schema's fields), stored on the asset as is.
EDITABLE = [f for f in ProductEdit.model_fields if f != "reason"]

# Fields a piece tagged from a purchase takes from the purchase or calculates.
_FROM_PURCHASE = {
    "product_type_id": "Product Type",
    "purchase_order_number": "Invoice No",
    "purchase_rate": "Purchase Rate",
    "pcs_rate": "Piece Rate (Purchase Piece Price)",
    "mc": "Purchase MC",
    "mc_type": "Purchase MC Type",
    "wastage": "Purchase Wastage",
    "wastage_type": "Purchase Wst Type",
    "pcs": "Pcs",
    "less_wt": "Less Wt",
    "net_mc": "Net MC",
    "total_amount": "Total Amount",
}
# A Piece-Rate piece has no weight, purity or making charges.
_NO_WEIGHT = {
    "purity_id": "Purity",
    "gross_wt": "Gross Wt",
    "mc": "Purchase MC",
    "mc_type": "MC Type",
    "sale_mc": "Sale MC",
    "sale_mc_type": "Sale MC Type",
    "wastage": "Wastage",
    "wastage_type": "Wst Type",
    "sale_wastage": "Sale Wastage",
    "sale_wastage_type": "Sale Wst Type",
}
# A Piece Rate direct entry: these are derived (Purchase Piece Price, Total Amount) or not used.
_DIRECT_PIECE = {
    "purchase_rate": "Purchase Silver Rate",
    "less_wt": "Less Wt",
    "net_mc": "Net MC",
    "pcs_rate": "Purchase Piece Price",
    "total_amount": "Total Amount",
}
# No longer entered on any asset (owner 2026-12-12, decision G).
_REMOVED = {"hm_charge": "H/M Charge", "hm_tax_pct": "H/M Tax"}

# Calculated columns, recorded in the audit entry when they change.
_CALCULATED = ["net_wt", "pure_wt", "avail_wt", "net_mc", "net_sale_mc", "hm_with_tax",
               "total_amount", "floor_id", "mc", "mc_type", "wastage", "wastage_type", "sale_mc_type"]

_WEIGHTS = {"gross_wt", "less_wt", "stone_wt", "sale_wastage"}
_MONEY = {"pcs_rate", "purchase_rate", "net_mc", "sale_mc", "hm_charge", "total_amount",
          "stone_cost", "mc", "sale_price", "purchase_value"}


def kind_of(product: Product) -> str:
    """``direct`` (no purchase), ``piece`` (Piece line), ``weight`` (gm / legacy line) or
    ``old_silver`` (retagged from an Old Silver Receipt, ERP-DEV-087: edited like a weight
    piece; its weight and cost share are checked within its receipt line), or ``order`` (acquired
    directly for a Product Order: edited like a weight piece, with no line to check its weight
    against; its Purchase Value is what was paid and never changes here)."""
    if getattr(product, "old_silver_line_id", None) is not None:
        return "old_silver"
    if getattr(product, "order_item_id", None) is not None:
        return "piece" if product.transaction_type == "piece" else "order"
    if product.purchase_item_id is None:
        return "direct_piece" if product.transaction_type == charges.PIECE else "direct"
    return "piece" if product.transaction_type == "piece" else "weight"


def _norm(field: str, value):
    """A value as it is stored, so "unchanged" compares exactly."""
    if value is None:
        return None
    if field in _WEIGHTS:
        return Decimal(value).quantize(_WT_Q)
    if field in _MONEY:
        return money(value)
    if field in ("wastage", "hm_tax_pct"):
        return Decimal(value)
    if field == "specifications":
        return [s.model_dump() if hasattr(s, "model_dump") else dict(s) for s in value]
    if field == "additional_charges":
        out = []
        for c in value:
            d = c.model_dump() if hasattr(c, "model_dump") else dict(c)
            d["value"] = str(d.get("value", "0"))
            out.append(d)
        return out
    return value


def _same(a, b) -> bool:
    if isinstance(a, Decimal) or isinstance(b, Decimal):
        return Decimal(a or 0) == Decimal(b or 0)
    return a == b


def _json(value):
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


async def _classification_errors(session: AsyncSession, values: dict) -> dict[str, str]:
    """Category, Subcategory and Section are required; the Subcategory must belong to the
    Category (its own, or one tied to no Category), as at tagging."""
    errors: dict[str, str] = {}
    for f, label in (("category_id", "Category"), ("subcategory_id", "Subcategory"),
                     ("section_id", "Section")):
        if not values.get(f):
            errors[f] = f"{label} is required."
    if "category_id" not in errors and "subcategory_id" not in errors:
        cat = await session.get(ProductCategory, values["category_id"])
        sub = await session.get(ProductSubcategory, values["subcategory_id"])
        if (cat is not None and sub is not None and not getattr(sub, "is_deleted", False)
                and sub.category_id is not None and sub.category_id != cat.id):
            errors["subcategory_id"] = (
                f"Subcategory '{sub.name}' does not belong to Category '{cat.name}'.")
    return errors


def _references(values: dict) -> list[Ref]:
    return [
        Ref("product_type_id", "Product Type", ProductType, values.get("product_type_id")),
        Ref("category_id", "Category", ProductCategory, values.get("category_id")),
        Ref("subcategory_id", "Subcategory", ProductSubcategory, values.get("subcategory_id")),
        Ref("section_id", "Section", ProductSection, values.get("section_id")),
        Ref("purity_id", "Purity", Purity, values.get("purity_id")),
        Ref("product_label_id", "Product Label", ProductLabel, values.get("product_label_id")),
        Ref("floor_id", "Floor", LookupItem, values.get("floor_id"), LookupCategory.FLOOR),
        Ref("weight_range_id", "Weight Range", LookupItem, values.get("weight_range_id"),
            LookupCategory.WEIGHT_RANGE),
        Ref("inward_type_id", "Inward Type", LookupItem, values.get("inward_type_id"),
            LookupCategory.INWARD_TYPE),
        Ref("order_type_id", "Order Type", LookupItem, values.get("order_type_id"),
            LookupCategory.ORDER_TYPE),
    ]


async def _check_line_weight(session: AsyncSession, product: Product, old_gross: Decimal,
                             new_gross: Decimal) -> None:
    """GM-012 for an edit (called under the purchase lock): the line's other live pieces
    plus this piece's new weight may equal but never exceed the line's purchased Gross Wt.
    Only an increase is checked: a decrease is always allowed."""
    from app.modules.inventory.tagging import TagWeightExceededError
    from app.modules.purchases.models import PurchaseItem
    from app.modules.transfers import balances

    if new_gross <= old_gross:
        return
    if product.old_silver_line_id is not None:
        await _check_old_silver_weight(session, product, old_gross, new_gross)
        return
    line = await session.get(PurchaseItem, product.purchase_item_id)
    if line is None:
        return
    # The weight that the branch where it was tagged still holds; what was returned or sent to a branch is used up.
    use = (await balances.line_use(session, [line], branch_id=product.tagged_branch_id))[line.id]
    whole = (await balances.line_use(session, [line]))[line.id]
    purchased = Decimal(line.gross_wt or 0).quantize(_WT_Q)
    others = purchased - min(use.pending_g, whole.pending_g) - old_gross
    available = purchased - others
    if new_gross > available:
        shown = max(available, _ZERO)
        raise TagWeightExceededError(
            f"Cannot set G.Wt to {new_gross:.3f} g. Only {shown:.3f} g is available for this "
            f"piece on its purchase line (purchased {purchased:.3f} g, other pieces "
            f"{others:.3f} g).",
            details={"attempted_g": f"{new_gross:.3f}", "available_g": f"{shown:.3f}",
                     "purchased_g": f"{purchased:.3f}", "tagged_g": f"{others:.3f}",
                     "field_errors": {"gross_wt": f"Only {shown:.3f} g is available for this piece."}},
        )


async def _check_old_silver_weight(session: AsyncSession, product: Product, old_gross: Decimal,
                                   new_gross: Decimal) -> None:
    """The receipt line's other live pieces plus the new weight may equal, never exceed, the
    exchange item's Gross Wt (called under the receipt lock)."""
    from sqlalchemy import func

    from app.modules.inventory.tagging import TagWeightExceededError
    from app.modules.old_silver.models import OldSilverBatchLine

    line = await session.get(OldSilverBatchLine, product.old_silver_line_id)
    if line is None:
        return
    tagged = (await session.execute(select(func.coalesce(func.sum(Product.gross_wt), 0)).where(
        Product.old_silver_line_id == line.id, Product.is_deleted.is_(False)))).scalar()
    others = Decimal(tagged).quantize(_WT_Q) - old_gross
    available = Decimal(line.gross_wt).quantize(_WT_Q) - others
    if new_gross > available:
        shown = max(available, _ZERO)
        raise TagWeightExceededError(
            f"Cannot set G.Wt to {new_gross:.3f} g. Only {shown:.3f} g is available for this piece on its "
            f"Old Silver Receipt line.",
            details={"attempted_g": f"{new_gross:.3f}", "available_g": f"{shown:.3f}",
                     "field_errors": {"gross_wt": f"Only {shown:.3f} g is available for this piece."}})


async def edit_product(session: AsyncSession, product_id: int, body: ProductEdit,
                       actor_user_id: int, *, can_view_cost: bool = False) -> Product:
    # Lock order purchase -> piece, as for tagging, amendment, cancellation and voiding
    # (an old silver piece: its Old Silver Receipt -> piece).
    purchase_id = await service._purchase_id_of(session, product_id)
    if purchase_id is not None:
        from app.modules.purchases.models import Purchase

        await lock_row(session, Purchase, purchase_id)
    from app.modules.old_silver import service as old_silver

    receipt_id = await old_silver.batch_of_product(session, product_id)
    if receipt_id is not None:
        from app.modules.old_silver.models import OldSilverBatch

        await lock_row(session, OldSilverBatch, receipt_id)
    await lock_row(session, Product, product_id)
    product = (await session.execute(
        select(Product).where(Product.id == product_id, service._visible(True))
        .execution_options(populate_existing=True))).scalar_one_or_none()
    if product is None:
        raise NotFoundError("Product not found")
    if product.status != service.STATUS_IN_STOCK or product.is_deleted:
        state = {"voided": "voided", "reversed": "reversed (its purchase was cancelled)",
                 "in_transit": "on the way to another branch (Stock Transfer)", "lost": "lost on the way to another branch",
                 "returned": "returned to its dealer (Purchase Return)", "gifted": "given as a gift"}.get(
            product.status, f"'{product.status}'")
        raise ConflictError(
            f"Inventory item {product.tag_number} is {state} and cannot be edited.")

    reason = (body.reason or "").strip()
    if len(reason) < REASON_MIN:
        raise ValidationError(
            f"A reason (at least {REASON_MIN} characters) is required to edit an inventory item.",
            details={"field_errors": {"reason": "Enter the reason for this edit (min 5 characters)."}},
        )

    kind = kind_of(product)
    # model_fields_set also names extra keys (``model_extra``): only editable fields here.
    given = {f: getattr(body, f) for f in body.model_fields_set if f in EDITABLE}
    errors: dict[str, str] = {}

    # Locked fields: a different value is refused; the same value is ignored.
    for key, value in (body.model_extra or {}).items():
        label = LOCKED.get(key)
        if label is None:
            errors[key] = f"'{key}' cannot be edited."
            continue
        current = getattr(product, key, None)
        if str(_json(current) if current is not None else "") != str(value if value is not None else ""):
            if key == "tag_number":
                errors[key] = "The Tag Number never changes."
            elif key in ("receipt_number", "purchase_item_id", "dealer_id"):
                errors[key] = (f"{label} cannot be changed. A piece tagged against the wrong "
                               "purchase must be voided and tagged against the right one.")
            else:
                errors[key] = f"{label} cannot be changed."
    direct = kind in ("direct", "direct_piece")
    locked_here = dict(_REMOVED)
    if not direct:
        locked_here.update(_FROM_PURCHASE)
    if kind in ("piece", "direct_piece"):
        locked_here.update(_NO_WEIGHT)
    if kind == "direct_piece":
        locked_here.update(_DIRECT_PIECE)
    else:
        locked_here["purchase_value"] = "Purchase Value"
    if "purchase_value" in given and kind == "direct_piece" and not can_view_cost:
        errors["purchase_value"] = "Changing the Purchase Value needs the permission sale:view_cost."
        del given["purchase_value"]
    for f in list(given):
        if f in locked_here:
            if not _same(_norm(f, given[f]), _norm(f, getattr(product, f))):
                why = ("a piece bought at a Piece Rate has no weight, purity or making charges"
                       if kind in ("piece", "direct_piece") and f in _NO_WEIGHT else "it is no longer used" if f in _REMOVED
                       else "it is calculated" if kind == "direct_piece" or f == "purchase_value"
                       else "it comes from the purchase or is calculated")
                errors[f] = f"{locked_here[f]} cannot be changed on this item: {why}."
            del given[f]

    # The asset after the edit (every editable field), before the calculated values.
    values = {f: _norm(f, getattr(product, f)) for f in EDITABLE}
    for f, v in given.items():
        values[f] = _norm(f, v)
    if "name" in given and not (values["name"] or "").strip():
        errors["name"] = "Product Name cannot be blank."
    for f in ("huid", "rfid_tag_number", "tray_no", "purchase_order_number", "brand", "description",
              "placeholder1", "placeholder2", "product_video"):
        if values.get(f) is None:
            values[f] = ""

    if direct:
        ns = SimpleNamespace(**values, dealer_id=product.dealer_id, transaction_type=product.transaction_type)
        for f, msg in (await service.non_tag_errors(session, ns)).items():
            errors.setdefault(f, msg)
    else:
        for f, msg in (await _classification_errors(session, values)).items():
            errors.setdefault(f, msg)
        for f, msg in (await reference_errors(session, _references(values))).items():
            errors.setdefault(f, msg)
        if kind in ("weight", "old_silver", "order"):
            if not values["purity_id"]:
                errors.setdefault("purity_id", "Purity is required.")
            if not (values["gross_wt"] and values["gross_wt"] > 0):
                errors.setdefault("gross_wt", "Gross Wt is required and must be greater than 0.")
            mc_error = charges.sale_mc_error(values["sale_mc"], values.get("sale_price"))
            if mc_error:
                errors.setdefault("sale_mc", mc_error)
        if kind == "piece" and "sale_price" in given and not (values["sale_price"] and values["sale_price"] > 0):
            errors.setdefault("sale_price", "Sale Piece Price must be greater than 0.")
    if kind not in ("piece", "direct_piece") and "sale_price" in given and values["sale_price"] is None:
        errors.setdefault("sale_price", "Enter a Sale Value (0 = priced at sale).")
    if "specifications" in given and (why := await specifications.not_on_the_list(
            session, values["specifications"] or [], _norm("specifications", product.specifications) or [], values)):
        errors.setdefault("specifications", why)
    raise_field_errors(errors, "Cannot save this edit: ")

    # Recalculate, with the rules the asset was created with.
    if kind in ("weight", "old_silver", "order"):
        if kind != "order":
            await _check_line_weight(session, product, _norm("gross_wt", product.gross_wt),
                                     values["gross_wt"])
        net = values["gross_wt"] - (values["less_wt"] or _ZERO)
        pv = await service._purity_value(session, values["purity_id"])
        mc = money(values["mc"] or 0)
        calc = {
            "net_wt": net.quantize(_WT_Q),
            "pure_wt": (net * pv / Decimal("100")).quantize(_WT_Q) if pv else _ZERO.quantize(_WT_Q),
            "avail_wt": net.quantize(_WT_Q),
            "net_mc": mc if values["mc_type"] == "/pcs" else money(mc * net),
            "net_sale_mc": charges.sale_mc_amount(values["sale_mc"], values["sale_mc_type"], net),
            "total_amount": money(values["sale_price"] or 0),
        }
        if kind == "weight" and not _same(values["gross_wt"], _norm("gross_wt", product.gross_wt)):
            # The purchase charges follow the new weight, from the line (decision D).
            from app.modules.purchases.models import PurchaseItem

            line = await session.get(PurchaseItem, product.purchase_item_id)
            if line is not None:
                calc.update(charges.purchase_charges(line, values["gross_wt"]))
    elif kind == "piece":
        calc = {"total_amount": money(values["pcs_rate"] or 0)}
    elif kind == "direct_piece":
        calc = {"pcs_rate": charges.piece_rate_of(values["purchase_value"], values["pcs"]),
                "total_amount": money(values["sale_price"] or 0)}
    else:
        computed = await service._compute(session, SimpleNamespace(**values))
        computed.pop("hm_with_tax", None)       # H/M is no longer entered (decision G)
        calc = {**computed, "avail_wt": computed["net_wt"]}
    # A tagged piece's Floor follows its Section, as at tagging (unless one is chosen).
    if (not direct and "section_id" in given and "floor_id" not in given
            and values["section_id"] != product.section_id):
        section = await session.get(ProductSection, values["section_id"])
        calc["floor_id"] = section.floor_id if section else None

    # What actually changes.
    before: dict = {}
    after: dict = {}
    for f in EDITABLE:
        if f in calc:
            continue
        old = _norm(f, getattr(product, f))
        if f in given and not _same(values[f], old):
            before[f], after[f] = old, values[f]
    for f, new in calc.items():
        old = getattr(product, f)
        if not _same(_norm(f, new), _norm(f, old)):
            before[f], after[f] = old, new
    if not after:
        raise ValidationError("Nothing to save: no field was changed.")

    for f, new in after.items():
        setattr(product, f, new)
    product.reason_for_edit = reason
    product.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id, action="edit",
        entity_type="product", entity_id=product.id,
        before={"tag": product.tag_number, **{f: _json(v) for f, v in before.items()}},
        after={**{f: _json(v) for f, v in after.items()}, "reason": reason},
    )
    if kind == "weight" and "gross_wt" in after:
        # Its cost share follows its weight (and the later in-stock pieces of the line).
        from app.modules.inventory import costing
        from app.modules.purchases.models import PurchaseItem

        line = await session.get(PurchaseItem, product.purchase_item_id)
        if line is not None:
            await costing.recalc_line(session, line, actor=actor_user_id,
                                      action="purchase_value_recalc",
                                      context={"after_edit_of": product.tag_number})
    if kind == "old_silver" and "gross_wt" in after:
        # Its share of the exchange value follows its weight; the receipt's progress too.
        await old_silver.after_piece_change(session, product, actor=actor_user_id,
                                            context={"after_edit_of": product.tag_number})
    await session.commit()
    # Reload, so the Category / Subcategory / Purity... shown are the new ones.
    return (await session.execute(
        select(Product).where(Product.id == product.id)
        .execution_options(populate_existing=True))).unique().scalar_one()


# Reference fields shown by name in the Change History (the audit entry keeps the id).
_NAMED = {
    "product_type_id": (ProductType, "name"), "category_id": (ProductCategory, "name"),
    "subcategory_id": (ProductSubcategory, "name"), "section_id": (ProductSection, "name"),
    "purity_id": (Purity, "label"), "product_label_id": (ProductLabel, "name"),
    "floor_id": (LookupItem, "label"), "weight_range_id": (LookupItem, "label"),
    "inward_type_id": (LookupItem, "label"), "order_type_id": (LookupItem, "label"),
}


async def _with_names(session: AsyncSession, values: dict | None) -> dict | None:
    if not values:
        return values
    out = dict(values)
    for f, (model, attr) in _NAMED.items():
        v = out.get(f)
        if isinstance(v, int):
            obj = await session.get(model, v)
            out[f] = f"{getattr(obj, attr)} (#{v})" if obj is not None else f"#{v}"
    return out


# The request fingerprint of a Non-Tag Entry from Add Sale is a hash of the form, Purchase Value included: a
# guessable figure could be found from it, so it is left out too.
_COST_KEYS = {"purchase_value", "purchase_values", "gst_cost", "request_hash"}
# A Piece item (owner 2026-12-24): its Purchase Piece Price, and the Total Amount that equals it when tagged.
_PIECE_COST_KEYS = {"pcs_rate", "total_amount"}


# Audit actions that only record a Purchase Value change: left out entirely for users
# without sale:view_cost (with the figures removed they would say nothing).
COST_ONLY_ACTIONS = frozenset({"purchase_value_recalc", "purchase_value_amend"})
# On a Piece item a purchase re-rate changes only its Purchase Piece Price: also cost only.
PIECE_COST_ONLY_ACTIONS = COST_ONLY_ACTIONS | {"purchase_rate_amend"}


def without_cost(entry: AssetHistoryEntry, piece: bool = False) -> AssetHistoryEntry:
    """A history entry with the internal cost figures removed (no sale:view_cost)."""
    keys = _COST_KEYS | _PIECE_COST_KEYS if piece else _COST_KEYS

    def clean(d):
        return None if d is None else {k: v for k, v in d.items() if k not in keys}
    return entry.model_copy(update={"before": clean(entry.before), "after": clean(entry.after)})


def history_for(entries: list[AssetHistoryEntry], product: Product, cost: bool) -> list[AssetHistoryEntry]:
    """The Change History a user may see: without sale:view_cost, no cost figure and no cost-only entry."""
    if cost:
        return entries
    piece = product.transaction_type == charges.PIECE
    hidden = PIECE_COST_ONLY_ACTIONS if piece else COST_ONLY_ACTIONS
    return [without_cost(e, piece) for e in entries if e.action not in hidden]


async def history(session: AsyncSession, product_id: int) -> list[AssetHistoryEntry]:
    """Every audit entry of an asset, oldest first (Non-Tag Entry creation, edits, purchase
    re-rates, void). The product must exist (voided ones included). References are shown
    by name, with their id."""
    await service.get_product(session, product_id, include_voided=True)
    rows = (await session.execute(
        select(AuditLog).where(AuditLog.entity_type == "product", AuditLog.entity_id == product_id)
        .order_by(AuditLog.created_at, AuditLog.id))).scalars().all()
    names = await service._user_names(session, {r.actor_user_id for r in rows})
    return [AssetHistoryEntry(id=r.id, action=r.action, created_at=r.created_at,
                              actor_name=names.get(r.actor_user_id, ""),
                              before=await _with_names(session, r.before),
                              after=await _with_names(session, r.after)) for r in rows]
