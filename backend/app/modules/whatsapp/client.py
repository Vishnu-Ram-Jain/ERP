"""Meta's WhatsApp Cloud API (Graph API), called with ``httpx`` (already a dependency).

The connection test (sends nothing), the PDF upload and the template send. Every failure is classified, because only
a request Meta certainly did not accept may be repeated (plan §11.1):

- ``not_sent``: the connection failed before the request was sent. Safe to repeat.
- ``refused``: Meta answered with an error. ``retryable`` only for an explicit throttling refusal.
- ``unknown``: a timeout after sending, a dropped connection, HTTP 5xx or an unreadable answer. A send in this state is
  **Not confirmed** and is never repeated automatically.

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


NOT_SENT, REFUSED, UNKNOWN = "not_sent", "refused", "unknown"
# Meta's explicit throttling refusals: the request was not accepted, so it may be repeated later.
THROTTLED = frozenset({"4", "80007", "130429", "131056"})


class GraphError(Exception):
    """Meta refused or could not be reached. ``code`` is Meta's error code when it gave one."""

    def __init__(self, message: str, *, code: str = "", status: int | None = None, kind: str = REFUSED,
                 title: str = ""):
        super().__init__(message)
        self.code = code
        self.status = status
        self.kind = kind
        self.title = title[:200]

    @property
    def retryable(self) -> bool:
        """May the same request be repeated automatically?"""
        return self.kind == NOT_SENT or (self.kind == REFUSED and self.code in THROTTLED)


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


# ------------------------------------------------------------------ sending (phase 4)
SEND_MESSAGES = {
    "131026": "This number cannot receive WhatsApp messages.",
    "131021": "The number is the shop's own WhatsApp number.",
    "131030": "This number is not on the test number's allowed list in Meta.",
    "133010": "The shop's WhatsApp number is not registered with WhatsApp.",
    "190": "WhatsApp connection needs the Admin (the access token is invalid or has expired).",
    "368": "Meta has temporarily blocked the shop's WhatsApp account. The Admin must check WhatsApp Manager.",
    "131031": "Meta has locked the shop's WhatsApp account. The Admin must check WhatsApp Manager.",
    "131042": "Meta could not charge the shop's payment method. The Admin must check Billing.",
}
TEMPLATE_CODES = frozenset({"132000", "132001", "132005", "132007", "132012", "132015", "132016", "132068"})


def _send_explain(code: str, title: str) -> str:
    if code in SEND_MESSAGES:
        return SEND_MESSAGES[code]
    if code in TEMPLATE_CODES:
        return "Invoice message template is not approved (or does not match the settings)."
    if code in THROTTLED:
        return "WhatsApp asked the shop to slow down."
    if code in ("10", "200"):
        return "The access token has no permission for this WhatsApp account. The Admin must check it."
    return f"WhatsApp refused the message: {title[:150]}" if title else "WhatsApp refused the message."


async def _post(path: str, *, json: dict | None = None, data: dict | None = None,
                files: dict | None = None) -> dict:
    """POST with every failure classified (see the module notes)."""
    try:
        async with http_client() as http:
            res = await http.post(f"/{_version()}/{path}", json=json, data=data, files=files, headers=_headers())
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise GraphError("WhatsApp could not be reached. Check the internet connection.", kind=NOT_SENT) from exc
    except httpx.TimeoutException as exc:
        raise GraphError("WhatsApp did not answer in time.", kind=UNKNOWN) from exc
    except httpx.HTTPError as exc:
        raise GraphError("The connection to WhatsApp was lost.", kind=UNKNOWN) from exc
    try:
        body = res.json()
    except ValueError:
        body = None
    if res.status_code >= 500 or not isinstance(body, dict):
        raise GraphError(f"WhatsApp answered with an error (HTTP {res.status_code}).", status=res.status_code,
                         kind=UNKNOWN)
    if res.status_code >= 400 or "error" in body:
        err = body.get("error") if isinstance(body.get("error"), dict) else {}
        code = str(err.get("code", ""))
        details = (err.get("error_data") or {}).get("details", "") if isinstance(err.get("error_data"), dict) else ""
        title = str(err.get("message") or details or f"HTTP {res.status_code}")
        raise GraphError(_send_explain(code, title), code=code, status=res.status_code, kind=REFUSED, title=title)
    return body


async def upload_media(data: bytes, filename: str) -> str:
    """Upload the PDF; returns Meta's media id (valid 30 days). Uploading messages nobody."""
    body = await _post(f"{settings.whatsapp_phone_number_id.strip()}/media",
                       data={"messaging_product": "whatsapp", "type": "application/pdf"},
                       files={"file": (filename, data, "application/pdf")})
    media_id = body.get("id")
    if not isinstance(media_id, str) or not media_id:
        raise GraphError("WhatsApp did not return a media id.", kind=UNKNOWN)
    return media_id


def template_body(to_e164: str, *, template: str, language: str, media_id: str, filename: str,
                  values: list[str]) -> dict:
    """The send request: the approved template, the PDF as its Document header, and the four body values."""
    return {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to_e164.lstrip("+"),
        "type": "template",
        "template": {"name": template, "language": {"code": language}, "components": [
            {"type": "header", "parameters": [{"type": "document",
                                               "document": {"id": media_id, "filename": filename}}]},
            {"type": "body", "parameters": [{"type": "text", "text": v} for v in values]},
        ]},
    }


async def send_template(body: dict) -> str:
    """Send; returns the ``wamid``. Accepted by WhatsApp is not delivered (webhook statuses say that)."""
    answer = await _post(f"{settings.whatsapp_phone_number_id.strip()}/messages", json=body)
    messages = answer.get("messages")
    wamid = messages[0].get("id") if isinstance(messages, list) and messages and isinstance(messages[0], dict) \
        else None
    if not isinstance(wamid, str) or not wamid:
        raise GraphError("WhatsApp's answer had no message id.", kind=UNKNOWN)
    return wamid
