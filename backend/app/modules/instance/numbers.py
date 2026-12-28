"""Every number the ERP gives to a record comes from here: one row per kind, branch and financial year.

``issue`` adds 1 to the row of the series, or makes the row, in one statement of the caller's save. The row stays locked
until that save ends, so two saves never take the same number, and a save that fails gives its number back (no gap).
It is the last lock of a save (docs/ARCHITECTURE.md): take the number after every other lock.

Formats (owner 2026-12-28; the shop's present numbers are unchanged):

* Main prints no letter. Another instance puts its letter in front: ``BS2627-00001``.
* The first branch (number code 01) prints none; another adds its two digits after the year: ``S2627-02-00001``.
* The M of customers, dealers, employees and schemes is Main's letter; another instance has its own there.
"""
import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.dates import fy_code
from app.core.config import settings
from app.core.exceptions import AppError
from app.modules.branches.models import Branch
from app.modules.instance import identity
from app.modules.instance.models import (
    ALL_YEARS,
    CASH_TRANSFER,
    COUPON_LOT,
    CREDIT_NOTE,
    CUSTOMER,
    DEALER,
    DEALER_TXN,
    DEBIT_NOTE,
    EMPLOYEE,
    EXPENSE,
    MELTING,
    METAL_INVOICE,
    OLD_SILVER,
    ORDER,
    PAYMENT_VOUCHER,
    PURCHASE,
    PURCHASE_RETURN,
    SALE,
    SCHEME_PAYOUT,
    SCHEME_RECEIPT,
    SELF_INVOICE,
    STOCK_TRANSFER,
    NumberSeries,
)

FIRST_BRANCH = "01"
DEALER_LETTERS = 3
TAX_NUMBER_LENGTH = 16                     # the legal limit of an invoice number and of a delivery challan


@dataclass(frozen=True)
class Format:
    prefix: str = ""
    digits: int = 5                        # at least; the number grows unless ``tax``
    dash: bool = True                      # S2627-00001, but Y2627AMA0001
    tag: str = ""                          # between the year and the counter: M2627CPY0001
    party: bool = False                    # the dealer's three letters between the year and the counter
    own_letter: bool = False               # begins with the instance's letter, M for Main
    tax: bool = False                      # an invoice or challan: never longer than the law allows


_TAX = {SALE: "S", CREDIT_NOTE: "CN", DEBIT_NOTE: "DN", METAL_INVOICE: "MI", PAYMENT_VOUCHER: "PV", SELF_INVOICE: "SI",
        STOCK_TRANSFER: "ST", CASH_TRANSFER: "CT"}
FORMATS: dict[str, Format] = {
    **{kind: Format(prefix, tax=True) for kind, prefix in _TAX.items()},
    ORDER: Format("O"), EXPENSE: Format("EXP"),
    MELTING: Format("ML", digits=4), OLD_SILVER: Format("OS", digits=4),
    PURCHASE: Format("Y", digits=4, dash=False, party=True),
    DEALER_TXN: Format("DT", digits=4, dash=False, party=True),
    PURCHASE_RETURN: Format("PR", digits=4, dash=False, party=True),
    SCHEME_RECEIPT: Format(digits=4, dash=False, tag="CPY", own_letter=True),
    SCHEME_PAYOUT: Format(digits=4, dash=False, tag="DISB", own_letter=True),
}
# One series for all branches and years.
CODES: dict[str, Format] = {
    CUSTOMER: Format("CUST", digits=6, own_letter=True),     # MCUST000001
    DEALER: Format("DLR", digits=6, own_letter=True),        # MDLR000001
    EMPLOYEE: Format("emp", digits=3, own_letter=True),      # M0926emp001: with the month and year of joining
    COUPON_LOT: Format("CL", digits=3),                      # CL001
}


class NumbersUsedUp(AppError):
    status_code = 409
    code = "numbers_used_up"


def dealer_code(short_code: str | None) -> str:
    """The first three LETTERS (A-Z) of the dealer's Short Code, in capitals and filled up with X: "Ab 1" -> ABX."""
    letters = "".join(ch for ch in (short_code or "").upper() if "A" <= ch <= "Z")
    return letters[:DEALER_LETTERS].ljust(DEALER_LETTERS, "X")


def head(kind: str, fy: str, *, letter: str = "", branch_code: str = FIRST_BRANCH) -> str:
    """A number up to the dealer's letters or the counter: ``S2627-``, ``BS2627-02-``, ``Y2627``, ``M2627CPY``."""
    f = FORMATS[kind]
    first = own_letter(letter) if f.own_letter else letter
    branch = "" if branch_code == FIRST_BRANCH else f"{branch_code}-"
    return f"{first}{f.prefix}{fy}{'-' if f.dash or branch else ''}{branch}{f.tag}"


def own_letter(letter: str) -> str:
    return letter or settings.default_branch_code


def build(kind: str, fy: str, counter: int, *, letter: str = "", branch_code: str = FIRST_BRANCH,
          short_code: str | None = None) -> str:
    f = FORMATS[kind]
    if f.tax and counter >= 10 ** f.digits:
        raise NumbersUsedUp(f"This branch has used all {10 ** f.digits - 1:,} numbers of this kind for the financial year. "
                            f"A longer number would break the legal limit of {TAX_NUMBER_LENGTH} characters. Nothing was saved.")
    return (head(kind, fy, letter=letter, branch_code=branch_code) + (dealer_code(short_code) if f.party else "")
            + f"{counter:0{f.digits}d}")


async def take(session: AsyncSession, kind: str, *, branch_id: int | None = None, fy: str = ALL_YEARS) -> int:
    """The next counter of a series, locked until the save ends."""
    if (branch_id is None) != (kind in CODES):
        raise ValueError(f"{kind}: a branch is {'not ' if kind in CODES else ''}needed")
    dialect = postgresql if session.get_bind().dialect.name == "postgresql" else sqlite
    t = NumberSeries.__table__
    stmt = dialect.insert(t).values(kind=kind, branch_id=branch_id, scope=branch_id or 0, fy=fy, last_no=1, updated_at=func.now())
    stmt = stmt.on_conflict_do_update(index_elements=[t.c.kind, t.c.scope, t.c.fy],
                                      set_={"last_no": t.c.last_no + 1, "updated_at": func.now()}).returning(t.c.last_no)
    return (await session.execute(stmt)).scalar_one()


async def issue(session: AsyncSession, kind: str, day: dt.date, branch_id: int, *, short_code: str | None = None) -> str:
    """The next number of a yearly series, for a document dated ``day``."""
    fy = fy_code(day)
    counter = await take(session, kind, branch_id=branch_id, fy=fy)
    return build(kind, fy, counter, letter=await letter(session), branch_code=await _branch_code(session, branch_id),
                 short_code=short_code)


async def last_numbers(session: AsyncSession, kinds: Iterable[str], fy: str) -> dict[str, int]:
    """The last counter of each series of a year, by the beginning of its numbers without the last hyphen: CN2627."""
    first = await letter(session)
    rows = await session.execute(select(NumberSeries.kind, Branch.number_code, NumberSeries.last_no).join(
        Branch, Branch.id == NumberSeries.branch_id).where(NumberSeries.kind.in_(list(kinds)), NumberSeries.fy == fy))
    return {head(kind, fy, letter=first, branch_code=code).rstrip("-"): last for kind, code, last in rows}


async def _branch_code(session: AsyncSession, branch_id: int) -> str:
    return (await session.execute(select(Branch.number_code).where(Branch.id == branch_id))).scalar_one()


def build_code(kind: str, counter: int, *, letter: str = "", joined: dt.date | None = None) -> str:
    f = CODES[kind]
    first = own_letter(letter) if f.own_letter else letter
    return f"{first}{joined.strftime('%m%y') if joined else ''}{f.prefix}{counter:0{f.digits}d}"


async def issue_code(session: AsyncSession, kind: str, *, joined: dt.date | None = None) -> tuple[str, int]:
    """The next code of a series of the whole instance, and its counter."""
    counter = await take(session, kind)
    return build_code(kind, counter, letter=await letter(session), joined=joined), counter


async def letter(session: AsyncSession) -> str:
    """The letter this instance puts in front of a number; empty for Main."""
    return (await identity.current(session)).letter
