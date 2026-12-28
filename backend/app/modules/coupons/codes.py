"""The coupon code format, and drawing the codes (docs/COUPON_MODULE.md)."""
import re
import secrets

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import record_audit
from app.common.references import raise_field_errors
from app.core.exceptions import ConflictError, ValidationError
from app.modules.coupons.models import DIGITS, MIXED, Coupon, CouponFormatVersion
from app.modules.coupons.schemas import CodeFormat, CodeFormatOut, CodeFormatSave
from app.modules.instance import numbers

# Letters and digits without 0 O 1 I L, which are misread on paper. Digits only have no such pairs.
ALPHABETS = {MIXED: "23456789ABCDEFGHJKMNPQRSTUVWXYZ", DIGITS: "0123456789"}
# A format is refused when it leaves fewer combinations than this for each code ever issued.
COMBINATIONS_PER_CODE = 1_000_000
MAX_DRAWS = 20
_IN_CHUNK = 500
STALE = ("The code format was changed by someone else since you opened it. Reload the page and make your change again. "
         "Nothing was saved.")


def key_of(code: str) -> str:
    """What makes two codes the same: capitals, without dashes and spaces."""
    return re.sub(r"[^0-9A-Z]", "", code.upper())


def random_part(fmt: CodeFormat) -> str:
    return "".join(secrets.choice(ALPHABETS[fmt.charset]) for _ in range(fmt.random_length))


def build(fmt: CodeFormat, drawn: str, letter: str = "") -> str:
    groups = [drawn[i:i + fmt.group_size] for i in range(0, len(drawn), fmt.group_size)]
    return letter + fmt.separator.join(([fmt.prefix] if fmt.prefix else []) + groups)


def masked(code: str) -> str:
    """The code with only its last two characters readable (lists without the print permission, and the audit log)."""
    return re.sub(r"[0-9A-Z]", "•", code[:-2]) + code[-2:]


def combinations(fmt: CodeFormat) -> int:
    return len(ALPHABETS[fmt.charset]) ** fmt.random_length


async def _issued(session: AsyncSession) -> int:
    return (await session.execute(select(func.count(Coupon.id)))).scalar_one()


async def check_room(session: AsyncSession, fmt: CodeFormat, more: int = 0) -> None:
    issued = await _issued(session) + more
    if combinations(fmt) < COMBINATIONS_PER_CODE * max(issued, 1):
        msg = (f"This code format has {combinations(fmt):,} combinations, too few for {issued:,} codes. "
               "Use more characters, or letters and digits.")
        raise ValidationError(msg, details={"field_errors": {"random_length": msg}})


async def latest(session: AsyncSession) -> CouponFormatVersion | None:
    return (await session.execute(select(CouponFormatVersion).order_by(CouponFormatVersion.version.desc()).limit(1))
            ).scalar_one_or_none()


async def current(session: AsyncSession) -> CodeFormatOut:
    row = await latest(session)
    fmt = CodeFormat.model_validate(row, from_attributes=True) if row else CodeFormat()
    return CodeFormatOut(**fmt.model_dump(), version=row.version if row else 0, combinations=combinations(fmt),
                         issued=await _issued(session), letter=await numbers.letter(session))


def _row(fmt: CodeFormat, version: int, actor: int) -> CouponFormatVersion:
    return CouponFormatVersion(version=version, saved_by=actor, **fmt.model_dump())


async def in_use(session: AsyncSession, actor: int) -> CouponFormatVersion:
    """The format of a new lot. The defaults become version 1 with the first lot, if nobody saved a format before."""
    row = await latest(session)
    if row is None:
        row = _row(CodeFormat(), 1, actor)
        session.add(row)
        await session.flush()
    return row


async def save(session: AsyncSession, body: CodeFormatSave, actor: int) -> CodeFormatOut:
    fmt = CodeFormat(**body.model_dump(exclude={"base_version"}))
    row = await latest(session)
    version = row.version if row else 0
    if body.base_version != version:
        raise ConflictError(STALE)
    before = CodeFormat.model_validate(row, from_attributes=True) if row else CodeFormat()
    if row is not None and before == fmt:
        raise_field_errors({"prefix": "Nothing was changed."})
    await check_room(session, fmt)
    new = _row(fmt, version + 1, actor)
    session.add(new)
    try:
        await session.flush()
        await record_audit(session, actor_user_id=actor, action="coupon_format.update", entity_type="coupon_format",
                           entity_id=new.id, before={**before.model_dump(), "version": version},
                           after={**fmt.model_dump(), "version": new.version})
        await session.commit()
    except IntegrityError:                      # two people saved the same next version
        await session.rollback()
        raise ConflictError(STALE) from None
    return await current(session)


async def draw(session: AsyncSession, fmt: CodeFormat, count: int) -> list[str]:
    """``count`` new codes, each different from every code ever issued. A clash is drawn again."""
    chosen: dict[str, str] = {}
    letter = await numbers.letter(session)
    for _ in range(MAX_DRAWS):
        fresh: dict[str, str] = {}
        while len(chosen) + len(fresh) < count:
            code = build(fmt, random_part(fmt), letter)
            if key_of(code) in chosen or key_of(code) in fresh:
                break                           # drawn twice: count it as one of the tries
            fresh[key_of(code)] = code
        keys = list(fresh)
        for i in range(0, len(keys), _IN_CHUNK):
            for taken in (await session.execute(select(Coupon.code_key).where(
                    Coupon.code_key.in_(keys[i:i + _IN_CHUNK])))).scalars():
                del fresh[taken]
        chosen.update(fresh)
        if len(chosen) == count:
            return list(chosen.values())
    raise ConflictError("Could not draw enough new codes. Nothing was saved. Please try again.")
