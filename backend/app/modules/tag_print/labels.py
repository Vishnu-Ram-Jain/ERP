"""Label data and print eligibility (Design v5 sections 3 and 6.4, Tag Printing P4).

Label data is built ONLY from the stored inventory item and the saved configuration:

* a field switched off in the saved template appears nowhere in the label data;
* a field switched on but without a value is left out of ``values`` (so neither its caption nor
  its box is printed) and listed in ``suppressed`` with the reason;
* MRP is the item's Sale Rate, ``products.sale_price`` (owner decision 2026-12-17, P4a, superseding
  Design v5 D1): the stored rupee amount formatted only (Indian grouping, ``₹``, two decimals,
  ROUND_HALF_UP), never multiplied, recalculated, taxed or replaced by any other price or cost.
  Every stored value prints, ``0.00`` included (``₹0.00``: the billing workflow's "priced at sale"
  reading of zero does not apply to the label); only a NULL Sale Rate ("Not Set") is suppressed;
* Gross Wt. 0.000 means no weight was recorded (D6); Net Wt. is suppressed only when Gross Wt.
  is 0.000, otherwise its stored value prints, even ``0.000 g`` (D6a); three decimals, grams;
* Purity: the stored purity's display text, the existing rule ``label or str(value)``
  (``metal_rates.service``); suppressed when the item has no purity (owner decision Q1);
* the Tag Number and the QR payload are the item's stored ``tag_number``, exactly: this module
  never creates, changes or allocates a Tag Number (it does not use ``inventory.numbering``).

Print and the read-only preview use the same per-item mapping (``item_values`` / ``build_label``).

Eligibility is the established "in stock" rule of asset editing (``inventory/editing.py``):
``status == in_stock`` and not deleted, plus the existing "has a Tag Number" guard.
"""
from decimal import ROUND_HALF_UP, Decimal

from app.modules.inventory.models import Product
from app.modules.inventory.service import STATUS_GIFTED, STATUS_IN_STOCK, STATUS_REVERSED, STATUS_VOIDED, is_tagged
from app.modules.sales.service import STATUS_SOLD
from app.modules.tag_print.catalog import CATALOG, TagPrintConfig

# Reasons a switched-on field prints nothing.
BLANK = "blank"            # Shop Code not set
MISSING = "missing"        # the item has no value for it
NO_SOURCE = "no_source"    # MRP before P4a (no data source, D1): kept because older history rows carry it
NOT_SET = "not_set"        # MRP: the item's Sale Rate is NULL ("Not Set")
TEST_LABEL = "test_label"  # MRP on the test label: no inventory item, so no Sale Rate
NO_WEIGHT = "no_weight"    # Gross Wt. is 0.000: no weight recorded (D6, D6a)

_WT_Q = Decimal("0.001")
_ZERO = Decimal("0")
_RUPEE_Q = Decimal("0.01")

# The test label (owner decision Q5). Never an inventory Tag Number: generated Tag Numbers are
# 8 digits (P1) or PREFIX-PURITY-NNNNNN with no spaces (before P1); Tag Numbers typed in by hand
# before P1 could be anything, so the service also refuses the test label if any item, live,
# voided or deleted, carries this text (compared as Find the Asset compares).
TEST_LABEL_ID = "TEST ONLY"
TEST_MARKING = "TEST ONLY"


# --------------------------------------------------------------------------------------------
# Eligibility
# --------------------------------------------------------------------------------------------
def refusal(product: Product | None, product_id: int) -> str | None:
    """Why this item cannot be printed now, or None if it can (in stock, not deleted, tagged)."""
    if product is None:
        return f"Inventory item {product_id} does not exist."
    tag = product.tag_number
    if product.status == STATUS_VOIDED:
        return f"Tag Number {tag} was voided."
    if product.is_deleted:
        return f"Tag Number {tag} has been deleted."
    if product.status == STATUS_SOLD:
        return f"Tag Number {tag} has been sold."
    if product.status == STATUS_REVERSED:
        return f"Tag Number {tag} is not in stock: its purchase was cancelled."
    if product.status == STATUS_GIFTED:
        return f"Tag Number {tag} was given as a gift."
    if product.status == "in_transit":
        return f"Tag Number {tag} is on the way to another branch. Print it where it arrives."
    if product.status != STATUS_IN_STOCK:
        return f"Tag Number {tag} is '{product.status}' and is not in stock."
    if not is_tagged(product):
        return f"Inventory item {product_id} has no Tag Number yet."
    return None


def current_status(product: Product | None) -> str | None:
    """The item's stock status today, for history screens (information only)."""
    if product is None:
        return None
    if product.is_deleted and product.status != STATUS_VOIDED:
        return "deleted"
    return product.status


# --------------------------------------------------------------------------------------------
# Field values
# --------------------------------------------------------------------------------------------
def _text(value) -> str | None:
    text = (value or "").strip() if isinstance(value, str) or value is None else str(value).strip()
    return text or None


def _grams(value: Decimal) -> str:
    return f"{Decimal(value).quantize(_WT_Q, rounding=ROUND_HALF_UP)} g"


def rupees(value) -> str:
    """The printed-invoice currency format: ``₹`` + Indian digit grouping + exactly two decimals,
    ROUND_HALF_UP (``₹1,23,456.50``). Formatting only: the amount itself is not changed."""
    amount = value if isinstance(value, Decimal) else Decimal(str(value))
    q = amount.quantize(_RUPEE_Q, rounding=ROUND_HALF_UP)
    if q.is_zero():
        q = abs(q)                                        # never "-0.00"
    whole, frac = f"{abs(q):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"₹{'-' if q < 0 else ''}{','.join(groups + [tail])}.{frac}"


def _mrp(p: Product) -> tuple[str | None, str]:
    """MRP = the stored Sale Rate (``sale_price``), the ONLY price this module reads. ``None`` is the
    only missing value: ``Decimal("0.00")`` is a stored value and prints as ₹0.00."""
    sale_rate = p.sale_price
    if sale_rate is None:
        return None, NOT_SET
    return rupees(sale_rate), NOT_SET


def purity_text(purity) -> str | None:
    """The existing purity display rule: its label, or its value when the label is blank."""
    if purity is None:
        return None
    return _text(purity.label) or (_text(str(purity.value)) if purity.value is not None else None)


def _item_value(key: str, p: Product, cfg: TagPrintConfig) -> tuple[str | None, str]:
    """(value, reason if no value) for one catalogue field of one item."""
    if key in ("qr_code", "tag_number"):
        return p.tag_number, MISSING
    if key == "shop_code":
        return _text(cfg.shop.shop_code), BLANK
    if key == "product":
        return (_text(p.category.name) if p.category is not None else None), MISSING
    if key == "subproduct":
        return (_text(p.subcategory.name) if p.subcategory is not None else None), MISSING
    if key == "pcs":
        return (str(int(p.pcs)) if p.pcs is not None and int(p.pcs) > 0 else None), MISSING
    if key == "mrp":
        return _mrp(p)
    gross = Decimal(p.gross_wt if p.gross_wt is not None else _ZERO)
    if key == "gross_wt":
        return (_grams(gross) if gross != _ZERO else None), NO_WEIGHT
    if key == "net_wt":
        if gross == _ZERO:
            return None, NO_WEIGHT
        return _grams(Decimal(p.net_wt if p.net_wt is not None else _ZERO)), MISSING
    if key == "purity":
        return purity_text(p.purity), MISSING
    if key == "item_name":
        return _text(p.name), MISSING
    if key == "section":
        return (_text(p.section.name) if p.section is not None else None), MISSING
    if key == "huid":
        return _text(p.huid), MISSING
    raise KeyError(key)                                   # every catalogue field is handled above


def _assemble(cfg: TagPrintConfig, value_of) -> dict:
    fields = cfg.template.fields
    values: dict[str, str] = {}
    suppressed: dict[str, str] = {}
    for f in CATALOG:                                     # catalogue order
        if not getattr(fields, f.key).enabled:
            continue                                      # switched off: not part of the label
        value, reason = value_of(f.key)
        if value is None:
            suppressed[f.key] = reason
        else:
            values[f.key] = value
    return {"values": values, "suppressed": suppressed}


def item_values(product: Product, cfg: TagPrintConfig) -> dict[str, tuple[str | None, str | None]]:
    """Every catalogue field's ``(value, reason if no value)`` for one item, switched on or not, in
    catalogue order: the read-only preview's data. Same mapping as ``build_label``."""
    out = {}
    for f in CATALOG:
        value, reason = _item_value(f.key, product, cfg)
        out[f.key] = (value, None if value is not None else reason)
    return out


def build_label(product: Product, cfg: TagPrintConfig) -> dict:
    """``{"values": {...}, "suppressed": {...}}`` for one inventory item."""
    return _assemble(cfg, lambda key: _item_value(key, product, cfg))


def build_test_label(cfg: TagPrintConfig) -> dict:
    """The TEST ONLY label: the saved layout and Shop Code, every other switched-on field showing
    TEST ONLY (the QR payload too). MRP is suppressed (``test_label``): there is no item, so no Sale
    Rate, and no amount is ever invented."""
    def value_of(key: str):
        if key == "shop_code":
            return _text(cfg.shop.shop_code), BLANK
        if key == "mrp":
            return None, TEST_LABEL
        return TEST_LABEL_ID, MISSING
    return _assemble(cfg, value_of)
