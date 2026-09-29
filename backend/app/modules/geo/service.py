"""Pincode lookup: cache-first, then a free external API (postalpincode.in)."""
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.modules.geo.models import PincodeCache

_API_URL = "https://api.postalpincode.in/pincode/{pincode}"


async def lookup_pincode(session: AsyncSession, pincode: str) -> PincodeCache:
    pincode = pincode.strip()
    if not (pincode.isdigit() and len(pincode) == 6):
        raise NotFoundError("Enter a valid 6-digit pincode")

    cached = (
        await session.execute(
            select(PincodeCache).where(PincodeCache.pincode == pincode)
        )
    ).scalar_one_or_none()
    if cached:
        return cached

    try:
        async with httpx.AsyncClient(timeout=8.0) as http:
            resp = await http.get(_API_URL.format(pincode=pincode))
            resp.raise_for_status()
            payload = resp.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise NotFoundError(
            "Could not look up this pincode right now. Please enter State/District manually."
        ) from exc

    record = payload[0] if isinstance(payload, list) and payload else {}
    if record.get("Status") != "Success" or not record.get("PostOffice"):
        raise NotFoundError("No records found for this pincode")

    offices = record["PostOffice"]
    first = offices[0]
    entry = PincodeCache(
        pincode=pincode,
        state=first.get("State", ""),
        district=first.get("District", ""),
        areas=[o.get("Name", "") for o in offices],
    )
    session.add(entry)
    await session.commit()
    await session.refresh(entry)
    return entry
