"""The product master data the tests work with. A new instance starts without any (owner 2026-12-29), so it is not in
``app/seed.py``. Entered once per test session by ``conftest._prepare_db``. For a scratch database of a developer (also needed by ``qa/uat.py``
and ``qa/scenarios.py``):  DATABASE_URL=… python -m tests._product_data"""
from decimal import Decimal

from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.modules.hsn_codes.models import HsnCode
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.metal_rates.models import Purity
from app.modules.metal_standards.models import MetalStandard
from app.modules.product_categories.models import ProductCategory
from app.modules.product_labels.models import ProductLabel
from app.modules.product_sections.models import ProductSection
from app.modules.product_specifications.models import ProductSpecification
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType

# The canonical Product Types (order matches Zinger's list).
PRODUCT_TYPES: list[str] = [
    "Stone", "Non Sale Purchase", "Bar-Gold", "Diamond", "Platinum",
    "Kacha Silver", "Gold", "Silver Articles", "Bar-Silver", "Purchase",
    "Gift Articles", "Silver",
]

# Product Type -> purity values (only Silver & Silver Articles are priced).
PURITIES: dict[str, list[str]] = {
    "Silver": ["99.9", "96.8", "92.5", "90", "80", "70", "65"],
    "Silver Articles": ["90", "85", "80"],
}

# name -> product type
METAL_STANDARDS: list[tuple[str, str]] = [
    ("999", "Silver"), ("92.5", "Silver"), ("999", "Silver Articles"),
    ("BIS Hallmark", "Gold"), ("916", "Gold"), ("Carat", "Diamond"),
]

PRODUCT_LABELS: list[str] = [
    "Bangles", "Earrings", "CZ Long Haram", "CZ Necklace", "BestSellers",
    "MostLikedProducts", "ShopOurExclusives", "TrendOnShop", "New Arrival",
]

# name, product type, HSN code
CATEGORIES: list[tuple[str, str, str]] = [
    ("BAR SILVER", "Silver", "7106"),
    ("SILVER COIN", "Non Sale Purchase", "7118"),
    ("SILVER PHOTO FRAME", "Silver Articles", "7114"),
    ("AGARBATHI STANDS", "Silver Articles", "7114"),
    ("LINKS", "Silver", "7113"),
    ("HOOKS", "Silver", "7113"),
]

# Subcategories (name, category, product type, tag prefix, short code) — the tag
# prefix drives Tag Numbers, so tagging needs at least these.
SUBCATEGORIES: list[tuple[str, str, str, str, str]] = [
    ("Bar Silver", "BAR SILVER", "Silver", "SBB", "BSe"),
    ("Silver Photo Frame", "SILVER PHOTO FRAME", "Silver Articles", "SSS", "SFS"),
]

# Product specifications (name, value, subcategory)
SPECIFICATIONS: list[tuple[str, str, str]] = [
    ("SIZE 1.14", "1.14", "Bar Silver"),
    ("SIZE 2.16", "2.16", "Bar Silver"),
]

# Product Sections (name, floor label). Floor resolved from the FLOOR lookup.
SECTIONS: list[tuple[str, str]] = [
    ("Silver Coins", "Ground Floor"), ("Kadas section", "Ground Floor"),
    ("Silver Section", "Ground Floor"), ("Polki Section", "Ground Floor"),
    ("Toe Rings section", "Ground Floor"), ("Silver Artilcles", "Ground Floor"),
    ("Necklace Section", "Ground Floor"), ("Anklet Section", "Ground Floor"),
    ("Braclet Section", "Ground Floor"), ("Pendant Section", "Ground Floor"),
    ("Mozonite Section", "Ground Floor"),
]

LISTS: dict[str, list[str]] = {
    LookupCategory.FLOOR: ["Ground Floor", "First Floor"],
    LookupCategory.SECTION: ["General", "Ladies", "Gents"],
    LookupCategory.WEIGHT_RANGE: ["0-10 g", "10-50 g", "50-100 g", "100 g +"],
}


async def ensure() -> None:
    async with AsyncSessionLocal() as session:
        if (await session.execute(select(ProductType.id).limit(1))).first():
            return                                          # entered before
        for category, labels in LISTS.items():
            session.add_all(LookupItem(category=category, label=x, value=x, sort_order=i) for i, x in enumerate(labels))
        await session.flush()
        types = await _product_types(session)
        await _purities(session, types)
        await _metal_standards(session, types)
        await _categories(session, types)
        await _subcategories(session, types)
        await _product_labels(session)
        await _sections(session)
        await session.commit()


async def _product_types(session) -> dict[str, ProductType]:
    existing = {
        pt.name: pt for pt in (await session.execute(select(ProductType))).scalars()
    }
    for i, name in enumerate(PRODUCT_TYPES):
        if name not in existing:
            pt = ProductType(name=name, description=name, order_no=i)
            session.add(pt)
            existing[name] = pt
    await session.flush()
    return existing


async def _purities(session, types: dict[str, ProductType]) -> None:
    for type_name, values in PURITIES.items():
        pt = types[type_name]
        existing_vals = {
            p.value
            for p in (
                await session.execute(
                    select(Purity).where(Purity.product_type_id == pt.id)
                )
            ).scalars()
        }
        for i, val in enumerate(values):
            dval = Decimal(val)
            if dval not in existing_vals:
                session.add(
                    Purity(product_type_id=pt.id, value=dval, label=val, sort_order=i)
                )
    await session.flush()


async def _metal_standards(session, types: dict[str, ProductType]) -> None:
    if (await session.execute(select(MetalStandard.id).limit(1))).first():
        return
    for name, type_name in METAL_STANDARDS:
        pt = types.get(type_name)
        session.add(MetalStandard(name=name, product_type_id=pt.id if pt else None))
    await session.flush()


async def _categories(session, types: dict[str, ProductType]) -> None:
    if (await session.execute(select(ProductCategory.id).limit(1))).first():
        return
    codes = {h.hsn_code: h.id for h in (await session.execute(select(HsnCode).where(
        HsnCode.is_active.is_(True), HsnCode.is_deleted.is_(False)))).unique().scalars()}
    for i, (name, type_name, hsn) in enumerate(CATEGORIES):
        pt = types.get(type_name)
        session.add(
            ProductCategory(
                name=name, product_type_id=pt.id if pt else None,
                description=name.title(), order_no=i, hsn_id=codes.get(hsn),
            )
        )
    await session.flush()


async def _subcategories(session, types: dict[str, ProductType]) -> None:
    if (await session.execute(select(ProductSubcategory.id).limit(1))).first():
        return
    cats = {c.name: c for c in (await session.execute(select(ProductCategory))).scalars()}
    subs: dict[str, ProductSubcategory] = {}
    for name, cat_name, type_name, prefix, short in SUBCATEGORIES:
        sub = ProductSubcategory(
            name=name, category_id=cats[cat_name].id, product_type_id=types[type_name].id,
            tag_prefix=prefix, short_code=short, description=name,
        )
        session.add(sub)
        subs[name] = sub
    await session.flush()
    for spec_name, value, sub_name in SPECIFICATIONS:
        sub = subs[sub_name]
        session.add(ProductSpecification(
            name=spec_name, value=value, product_type_id=sub.product_type_id, subcategory_id=sub.id,
        ))
    await session.flush()


async def _sections(session) -> None:
    if (await session.execute(select(ProductSection.id).limit(1))).first():
        return
    floors = {
        i.label: i.id
        for i in (
            await session.execute(
                select(LookupItem).where(LookupItem.category == LookupCategory.FLOOR)
            )
        ).scalars()
    }
    for name, floor_label in SECTIONS:
        session.add(ProductSection(name=name, floor_id=floors.get(floor_label)))
    await session.flush()


async def _product_labels(session) -> None:
    if (await session.execute(select(ProductLabel.id).limit(1))).first():
        return
    for name in PRODUCT_LABELS:
        session.add(ProductLabel(name=name, display_name=name))
    await session.flush()


if __name__ == "__main__":
    import asyncio
    import re

    import app.main  # noqa: F401  (knows every table)
    from app.core.database import engine
    if not re.search("qa|test|scratch", str(engine.url.database)):
        raise SystemExit("These are made-up entries, only for a database with qa, test or scratch in its name")
    asyncio.run(ensure())
