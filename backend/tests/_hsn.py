"""The HSN code a new category needs (owner 2026-12-27)."""
_ids: dict[str, int] = {}                      # the seeded codes keep their ids for the whole test run


async def code_id(client, h, code: str = "7113") -> int:
    if code not in _ids:
        _ids.update({r["hsn_code"]: r["id"] for r in (await client.get("/api/hsn-codes", headers=h)).json() if r["is_active"]})
    return _ids[code]
