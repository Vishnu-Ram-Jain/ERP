"""Meta's WhatsApp Cloud API (Graph API), called with ``httpx`` (already a dependency).

Phase 1 has only the connection test, which sends no message: it reads the business number and the template.
The token goes in the Authorization header only; it is never logged, put in a URL or in an error text.
Tests replace ``http_client`` with an ``httpx.MockTransport``; nothing here ever reaches Meta in tests.
"""
from dataclasses import dataclass, field

import httpx

from app.core.config import settings

TIMEOUT = httpx.Timeout(20.0, connect=10.0)


def http_client() -> httpx.AsyncClient:
    """The HTTP client for Meta. Tests monkeypatch this function."""
    return httpx.AsyncClient(base_url=settings.whatsapp_graph_base_url.rstrip("/"), timeout=TIMEOUT)


class GraphError(Exception):
    """Meta refused or could not be reached. ``code`` is Meta's error code when it gave one."""

    def __init__(self, message: str, *, code: str = "", status: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.whatsapp_access_token.get_secret_value()}"}


def _version() -> str:
    return settings.whatsapp_graph_api_version.strip().strip("/")


async def _get(path: str, params: dict | None = None) -> dict:
    try:
        async with http_client() as http:
            res = await http.get(f"/{_version()}/{path}", params=params, headers=_headers())
    except httpx.TimeoutException:
        raise GraphError("WhatsApp did not answer in time.") from None
    except httpx.HTTPError:
        raise GraphError("WhatsApp could not be reached. Check the internet connection.") from None
    try:
        body = res.json()
    except ValueError:
        body = {}
    if res.status_code >= 400 or "error" in body:
        err = body.get("error") or {}
        code = str(err.get("code", "")) if isinstance(err, dict) else ""
        message = (err.get("message") if isinstance(err, dict) else "") or f"HTTP {res.status_code}"
        raise GraphError(_explain(code, message), code=code, status=res.status_code)
    return body


def _explain(code: str, message: str) -> str:
    if code == "190":
        return "The WhatsApp access token is invalid or has expired. A new token is needed in the backend .env."
    if code in ("10", "200"):
        return "The access token has no permission for this WhatsApp account. Check the System User's assets."
    if code == "100":
        return "Meta did not recognise an id (phone number id or WhatsApp Business Account id). Check the .env values."
    return f"WhatsApp refused the request: {message[:200]}"


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class ConnectionResult:
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.checks) and all(c.ok for c in self.checks)

    def summary(self) -> str:
        return "; ".join(f"{c.name}: {c.detail}" for c in self.checks)[:500]


def _placeholders(text: str) -> int:
    return sum(1 for n in range(1, 10) if f"{{{{{n}}}}}" in text)


async def check_connection() -> ConnectionResult:
    """Read the business number and the template. Sends nothing."""
    result = ConnectionResult()
    try:
        phone = await _get(settings.whatsapp_phone_number_id.strip(),
                           {"fields": "display_phone_number,verified_name,quality_rating"})
        result.checks.append(Check("Business number", True, f"{phone.get('display_phone_number', '?')} "
                                   f"({phone.get('verified_name', 'no name')}, quality "
                                   f"{phone.get('quality_rating', 'unknown')})"))
    except GraphError as exc:
        result.checks.append(Check("Business number", False, str(exc)))
        return result
    name, language = settings.whatsapp_template_name.strip(), settings.whatsapp_template_language.strip()
    try:
        found = await _get(f"{settings.whatsapp_business_account_id.strip()}/message_templates",
                           {"name": name, "fields": "name,status,category,language,components", "limit": "50"})
    except GraphError as exc:
        result.checks.append(Check("Template", False, str(exc)))
        return result
    template = next((t for t in found.get("data") or [] if t.get("name") == name and t.get("language") == language),
                    None)
    if template is None:
        result.checks.append(Check("Template", False, f"No template '{name}' in language '{language}'."))
        return result
    components = template.get("components") or []
    header = next((c for c in components if c.get("type") == "HEADER"), {})
    body = next((c for c in components if c.get("type") == "BODY"), {})
    problems = []
    if template.get("status") != "APPROVED":
        problems.append(f"status is {template.get('status', 'unknown')}, not APPROVED")
    if template.get("category") != "UTILITY":
        problems.append(f"category is {template.get('category', 'unknown')}, not UTILITY")
    if header.get("format") != "DOCUMENT":
        problems.append("the header is not a Document")
    if _placeholders(body.get("text", "")) != 4:
        problems.append("the body needs exactly the 4 values {{1}} to {{4}} (customer, shop, invoice no, date)")
    result.checks.append(Check("Template", not problems,
                               f"'{name}' ({language}) " + ("approved" if not problems else "; ".join(problems))))
    return result
