"""The first login of a new instance through the screens' own addresses, as the owner does it. Prints the login for the load test."""
import re
import sys
import time

import httpx
from load import browser  # noqa: F401  (the same certificate)

from app.auth.second_step import STEP, code_at


def ok(r: httpx.Response) -> dict:
    assert r.status_code < 300, f"{r.request.url}: {r.status_code} {r.text[:300]}"
    return r.json() if r.content else {}


async def main(address: str, setup: str, other: str = "") -> None:
    name, password = re.search(r"username: (\S+) password: (\S+)", open(setup).read()).groups()
    async with browser(address) as c:
        login = {"username": name, "password": password}
        first = ok(await c.post("/api/auth/login", data=login))
        assert first["user"]["setup"] == "password", "The first password must be changed"
        h = {"Authorization": f"Bearer {first['access_token']}"}
        assert (await c.get("/api/customers", headers=h)).status_code == 403
        new = "a sentence for this test only"
        r = ok(await c.post("/api/auth/my/password", headers=h, json={"password": password, "new_password": new}))
        assert r["user"]["setup"] == "second_step", "The second step is compulsory for an Admin"
        h = {"Authorization": f"Bearer {r['access_token']}"}
        s = ok(await c.post("/api/auth/my/second-step/start", headers=h, json={"password": new}))
        code = code_at(s["secret"], int(time.time()) // STEP)
        assert len(ok(await c.post("/api/auth/my/second-step/confirm", headers=h, json={"setup": s["setup"], "code": code}))["codes"]) == 10
        assert all(x.name.startswith("__Host-") and x.secure for x in c.cookies.jar)
        assert (await c.post("/api/auth/refresh", headers={"origin": "https://evil.test"})).status_code == 403
        if other:                                              # a token of one instance is nothing at the other
            async with browser(other) as o:
                assert (await o.get("/api/auth/me", headers=h)).status_code == 401
        # The counter's login: every permission except "all branches", which would need a second step
        codes = [p["code"] for p in ok(await c.get("/api/rbac/permissions", headers=h)) if p["code"] not in ("branch:all", "report:all_branches")]
        role = next(r["id"] for r in ok(await c.get("/api/rbac/roles", headers=h)) if r["name"] == "Employee")
        ok(await c.post("/api/rbac/users", headers=h, json={"username": "counter", "password": new, "role_id": role, "permission_codes": codes}))
    print(f'LOAD_USER=counter\nLOAD_PASSWORD="{new}"')


if __name__ == "__main__":
    import asyncio
    asyncio.run(main(*sys.argv[1:]))
