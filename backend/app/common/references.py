"""Server-side validation of master-data references (ids sent by a client).

A reference that does not exist (or was deleted) is refused with a field-specific 422
before anything is written, instead of surfacing later as a generic database
foreign-key conflict. The answer only says that the id is not available; it never
returns any data of the referenced record.
"""
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ValidationError


@dataclass(frozen=True)
class Ref:
    field: str          # request path, e.g. "dealer_id" or "items.0.category_id"
    label: str          # human label used in the message, e.g. "Dealer" or "Row 1: Category"
    model: type
    value: int | None
    lookup_category: str | None = None  # for lookup_items: the category the id must belong to


async def reference_errors(session: AsyncSession, refs: list[Ref]) -> dict[str, str]:
    """{field: message} for every given (non-null) reference that is not available."""
    errors: dict[str, str] = {}
    for r in refs:
        if r.value is None:
            continue
        obj = await session.get(r.model, r.value)
        ok = obj is not None and not getattr(obj, "is_deleted", False)
        if ok and r.lookup_category is not None and getattr(obj, "category", None) != r.lookup_category:
            ok = False
        if not ok:
            errors[r.field] = f"{r.label} #{r.value} was not found."
    return errors


def raise_field_errors(errors: dict[str, str], prefix: str = "") -> None:
    if errors:
        raise ValidationError(prefix + " ".join(errors.values()), details={"field_errors": errors})


async def validate_references(session: AsyncSession, refs: list[Ref]) -> None:
    raise_field_errors(await reference_errors(session, refs))
