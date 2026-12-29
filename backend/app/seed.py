"""Idempotent seed data. Run with:  python -m app.seed

Safe to run repeatedly: it only creates what is missing.
"""
import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.common.dates import business_today
from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.auth.reset_admin import random_password
from app.core.security import hash_password
from app.modules.branches.models import Branch
from app.modules.expenses.models import ExpenseCategory, ExpenseSubcategory
from app.modules.lookups.models import LookupCategory, LookupItem
from app.modules.instance import identity, numbers
from app.modules.metal_rates.models import Purity
from app.modules.metal_standards.models import MetalStandard
from app.modules.metal_stock import service as metal_stock
from app.modules.gst.models import GstRate
from app.modules.gst.reference import GST_RATES, VALID_FROM
from app.modules.hsn_codes.models import HsnCode
from app.modules.inventory.models import TagNumberCounter
from app.modules.product_categories.models import ProductCategory
from app.modules.product_labels.models import ProductLabel
from app.modules.product_sections.models import ProductSection
from app.modules.product_specifications.models import ProductSpecification
from app.modules.product_subcategories.models import ProductSubcategory
from app.modules.product_types.models import ProductType
from app.modules.taxes.models import Tax
from app.rbac.models import Permission, Role, User
from app.rbac.permissions import PERMISSION_CATALOG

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

# Tax master — the GST rows the HSN "Tax" dropdown offers: (type, rate, purpose).
# Only the rows a workflow uses (GST Phase 1A switched the other 15 off in existing databases).
TAXES: list[tuple[str, str, str]] = [
    ("CGST", "1.5", "Purchase"), ("SGST", "1.5", "Purchase"), ("IGST", "3", "Purchase"),
    ("CGST", "1.5", "Sale"), ("SGST", "1.5", "Sale"), ("IGST", "3", "Sale_Others"),
    # Repair charges, 18 % (owner 2026-12-22; an existing database gets them from migration c4e7a1d9b2f6).
    ("CGST", "9", "Repair"), ("SGST", "9", "Repair"), ("IGST", "18", "Repair_Others"),
]

# Default expense categories and subcategories (owner 2026-12-20). Added only when missing (name, any case);
# existing ones, including deactivated or deleted ones, are never changed.
EXPENSE_CATEGORIES: list[tuple[str, list[str]]] = [
    ("Establishment", ["Rent", "Electricity", "Water", "Internet"]),
    ("Employee Expenses", ["Salary", "Incentive", "Staff Welfare"]),
    ("Marketing", ["Advertising", "Social Media", "Printing"]),
    ("Operational Expenses", ["Packaging", "Tagging", "Courier", "Stationery"]),
    ("Maintenance", ["Equipment Repairs", "Shop Maintenance"]),
    ("Professional Fees", ["Auditor", "Legal", "Consultancy"]),
    ("IT Expenses", ["ERP", "Software Subscriptions", "Hosting"]),
    ("Bank Charges", ["Transaction Charges", "Payment Gateway Charges"]),
    ("Miscellaneous", ["Other Shop Expenses"]),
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

LOOKUPS: dict[str, list[str]] = {
    LookupCategory.DEPARTMENT: ["Sales", "Purchase", "Accounts", "Admin"],
    LookupCategory.DESIGNATION: [
        "Sales Executive", "Purchase", "Manager", "Goldsmith", "Admin",
    ],
    LookupCategory.WORK_SHIFT: ["General", "Morning", "Evening"],
    LookupCategory.BLOOD_GROUP: ["A+", "A-", "B+", "B-", "O+", "O-", "AB+", "AB-"],
    LookupCategory.BANK: [
        "State Bank of India", "HDFC Bank", "ICICI Bank", "Axis Bank",
        "Bank of Baroda", "Punjab National Bank", "Kotak Mahindra Bank",
        "Union Bank of India", "Canara Bank",
    ],
    LookupCategory.CUSTOMER_TYPE: ["Customer", "Chit Customer", "Wholesale", "NRI"],
    LookupCategory.CRM_STATUS: ["New", "Active", "Follow Up", "Converted", "Inactive"],
    LookupCategory.ENQUIRY_SOURCE: [
        "Walk-in", "Reference", "Advertisement", "Social Media", "Website",
    ],
    LookupCategory.RELIGION: [
        "Hindu", "Muslim", "Christian", "Sikh", "Jain", "Buddhist", "Other",
    ],
    LookupCategory.REFERRED_BY: [
        "Friend", "Family", "Existing Customer", "Advertisement", "Staff",
    ],
    LookupCategory.DEALER_TYPE: ["Dealer", "Smith"],
    LookupCategory.PROOF_TYPE: [
        "Driving License", "Voter Id", "Aadhaar Card", "Passport", "Pan Card",
    ],
    LookupCategory.BILL_ADJUST_TYPE: ["No Adjustment", "Round Off"],
    LookupCategory.INWARD_TYPE: ["SINGLE", "BULK"],
    # Owner 2026-12-22 (item 9); an existing database is mapped by migration c4e7a1d9b2f6.
    LookupCategory.ORDER_TYPE: ["Purchases", "Product Orders", "Repairs", "Exchange", "Return"],
    LookupCategory.FLOOR: ["Ground Floor", "First Floor"],
    LookupCategory.SECTION: ["General", "Ladies", "Gents"],
    LookupCategory.WEIGHT_RANGE: ["0-10 g", "10-50 g", "50-100 g", "100 g +"],
}


async def _seed_permissions(session) -> dict[str, Permission]:
    existing = {p.code: p for p in (await session.execute(select(Permission))).scalars()}
    before = set(existing)
    for code, module, desc in PERMISSION_CATALOG:
        if code not in existing:
            perm = Permission(code=code, module=module, description=desc)
            session.add(perm)
            existing[code] = perm
    await session.flush()
    if before and "gst:import_2b" not in before:          # GST Phase 2: an Accountant role made earlier gets it once
        role = (await session.execute(select(Role).where(Role.name == "Accountant"))).scalar_one_or_none()
        if role is not None:
            role.permissions = [*role.permissions, existing["gst:import_2b"]]
            await session.flush()
    return existing


async def _seed_roles(session) -> dict[str, Role]:
    roles = {r.name: r for r in (await session.execute(select(Role))).scalars()}
    if "Admin" not in roles:
        roles["Admin"] = Role(
            name="Admin", description="Full access", is_superuser=True, is_system=True
        )
        session.add(roles["Admin"])
    if "Employee" not in roles:
        roles["Employee"] = Role(
            name="Employee",
            description="Shop worker; access granted per user by the Admin",
            is_system=True,
        )
        session.add(roles["Employee"])
    if "Accountant" not in roles:             # GST Phase 1B: reads and exports the GST menu, changes nothing
        roles["Accountant"] = Role(
            name="Accountant",
            description="Reads and exports the GST registers and returns, uploads the GSTR-2B file; changes nothing else",
            is_system=True,
            permissions=list((await session.execute(
                select(Permission).where(Permission.code.in_(("gst:read", "gst:export", "gst:import_2b"))))).scalars()),
        )
        session.add(roles["Accountant"])
    await session.flush()
    return roles


async def _seed_branch(session) -> Branch:
    branch = (
        await session.execute(
            select(Branch).where(Branch.code == settings.default_branch_code)
        )
    ).scalar_one_or_none()
    if branch is None:
        branch = Branch(
            code=settings.default_branch_code,
            name=settings.default_branch_name,
            number_code=numbers.FIRST_BRANCH,
            opened_on=business_today(),
            sort_order=0,
        )
        session.add(branch)
        await session.flush()
        await metal_stock.stock(session, branch.id)        # its metal is counted from now on
    return branch


async def _seed_admin_user(session, admin_role: Role) -> str:
    """Returns the password when the login was made. On a server it is random, shown once and changed at the first login."""
    exists = (
        await session.execute(
            select(User).where(User.username == settings.seed_admin_username)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return ""
    password = random_password() if settings.is_production else settings.seed_admin_password
    session.add(
        User(
            username=settings.seed_admin_username,
            password_hash=hash_password(password),
            must_change_password=settings.is_production,
            full_name="Administrator",
            is_active=True,
            role_id=admin_role.id,
        )
    )
    await session.flush()
    return password


async def _seed_product_types(session) -> dict[str, ProductType]:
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


async def _seed_purities(session, types: dict[str, ProductType]) -> None:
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


async def _seed_metal_standards(session, types: dict[str, ProductType]) -> None:
    if (await session.execute(select(MetalStandard.id).limit(1))).first():
        return
    for name, type_name in METAL_STANDARDS:
        pt = types.get(type_name)
        session.add(MetalStandard(name=name, product_type_id=pt.id if pt else None))
    await session.flush()


async def _seed_categories(session, types: dict[str, ProductType]) -> None:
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


async def _seed_subcategories(session, types: dict[str, ProductType]) -> None:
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


async def _seed_taxes(session) -> None:
    existing = {
        t.label for t in (await session.execute(select(Tax))).scalars()
    }
    for tax_type, rate, purpose in TAXES:
        label = f"{tax_type} - {rate} ({purpose})"
        if label not in existing:
            session.add(
                Tax(label=label, tax_type=tax_type, rate=Decimal(rate), purpose=purpose)
            )
    await session.flush()


async def _seed_tag_number_counter(session) -> None:
    """The single Tag Number counter row, with the range of this instance. Never resets an existing counter."""
    if await session.get(TagNumberCounter, 1) is None:
        own = await identity.current(session)
        session.add(TagNumberCounter(id=1, next_value=own.tag_first, first_value=own.tag_first, last_value=own.tag_last))
        await session.flush()


async def _seed_sections(session) -> None:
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


async def _seed_gst_rates(session) -> None:
    if (await session.execute(select(GstRate.id).limit(1))).first():
        return
    for code, kind, description, unit, rate, since, ref in GST_RATES:
        session.add(GstRate(code=code, kind=kind, description=description, unit_code=unit, rate=Decimal(rate),
                            valid_from=VALID_FROM, statutory_from=since, reference=ref))
    await session.flush()


async def _seed_hsn_codes(session) -> None:
    """The goods codes a category can point to: the same list as the GST rates."""
    if (await session.execute(select(HsnCode.id).limit(1))).first():
        return
    session.add_all([HsnCode(hsn_name=description, hsn_code=code) for code, kind, description, *_ in GST_RATES if kind == "HSN"])
    await session.flush()


async def _seed_product_labels(session) -> None:
    if (await session.execute(select(ProductLabel.id).limit(1))).first():
        return
    for name in PRODUCT_LABELS:
        session.add(ProductLabel(name=name, display_name=name))
    await session.flush()


async def _seed_lookups(session) -> None:
    for category, labels in LOOKUPS.items():
        existing = {
            i.label
            for i in (
                await session.execute(
                    select(LookupItem).where(LookupItem.category == category)
                )
            ).scalars()
        }
        for idx, label in enumerate(labels):
            if label not in existing:
                session.add(
                    LookupItem(
                        category=category, label=label, value=label, sort_order=idx
                    )
                )
    await session.flush()


async def _seed_expense_categories(session) -> None:
    cats = {c.name.casefold(): c for c in (await session.execute(select(ExpenseCategory))).scalars()}
    subs = {(s.category_id, s.name.casefold())
            for s in (await session.execute(select(ExpenseSubcategory))).scalars()}
    for name, sub_names in EXPENSE_CATEGORIES:
        cat = cats.get(name.casefold())
        if cat is None:
            cat = ExpenseCategory(name=name)
            session.add(cat)
            await session.flush()
        elif cat.is_deleted or not cat.is_active:
            continue
        for sub in sub_names:
            if (cat.id, sub.casefold()) not in subs:
                session.add(ExpenseSubcategory(category_id=cat.id, name=sub))
    await session.flush()


async def seed() -> None:
    async with AsyncSessionLocal() as session:
        await identity.ensure(session)
        await _seed_permissions(session)
        roles = await _seed_roles(session)
        await _seed_branch(session)
        password = await _seed_admin_user(session, roles["Admin"])
        types = await _seed_product_types(session)
        await _seed_purities(session, types)
        await _seed_metal_standards(session, types)
        await _seed_gst_rates(session)
        await _seed_hsn_codes(session)
        await _seed_categories(session, types)
        await _seed_subcategories(session, types)
        await _seed_product_labels(session)
        await _seed_lookups(session)
        await _seed_taxes(session)
        await _seed_sections(session)
        await _seed_tag_number_counter(session)
        await _seed_expense_categories(session)
        await session.commit()
    print("Seed complete.")
    if password:
        print(f"  Admin login -> username: {settings.seed_admin_username} password: {password}")
        if settings.is_production:
            print("  This password is shown only now. It must be changed at the first login.")


if __name__ == "__main__":
    asyncio.run(seed())
