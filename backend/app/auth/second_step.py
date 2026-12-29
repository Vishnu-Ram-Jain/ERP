"""The code from a phone app (RFC 6238: 6 digits, 30 seconds) and the ten recovery codes (docs/LOGIN_SAFETY.md).

The secret is stored encrypted (AES-256-GCM). Its key is in the server settings, never in the database or a backup of it."""
import base64
import datetime as dt
import hashlib
import hmac
import json
import secrets
import struct
import time
from urllib.parse import quote, urlencode

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.attempts import fingerprint, now
from app.auth.models import UserSecondStep
from app.common.locking import lock_row
from app.core.config import settings
from app.core.exceptions import AppError, ValidationError

STEP, DIGITS, AROUND = 30, 6, 1                 # one code before and after: the clock of the phone may differ a little
CODES = 10
SETUP_MINUTES = 15
Z = UserSecondStep


class KeyMissing(AppError):
    status_code = 503
    code = "second_step_key"


def keys() -> dict[int, bytes]:
    """SECOND_STEP_KEYS = "1:<32 bytes, base64>[,2:<...>]". A development computer without it uses one made from its secret key."""
    text = settings.second_step_keys.get_secret_value().strip()
    if not text:
        if settings.is_production:
            raise KeyMissing("SECOND_STEP_KEYS is not set on the server.")
        return {0: hashlib.sha256(b"second step:" + settings.secret_key.encode()).digest()}
    out = {}
    for part in text.split(","):
        version, _, key = part.strip().partition(":")
        out[int(version)] = base64.b64decode(key, validate=True)
        if len(out[int(version)]) != 32:
            raise ValueError("Each key of SECOND_STEP_KEYS must have 32 bytes.")
    return out


def encrypt(text: str, about: str) -> tuple[str, int]:
    version = max(keys())
    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(keys()[version]).encrypt(nonce, text.encode(), about.encode())).decode(), version


def decrypt(data: str, version: int, about: str) -> str:
    try:
        raw = base64.b64decode(data)
        return AESGCM(keys()[version]).decrypt(raw[:12], raw[12:], about.encode()).decode()
    except (KeyError, InvalidTag, ValueError) as exc:
        raise KeyMissing("The second step cannot be read with the key of this server. An Admin must reset it.") from exc


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    at = digest[-1] & 15
    return str((struct.unpack(">I", digest[at:at + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def step_of(secret: str, code: str) -> int | None:
    """The 30 seconds this code belongs to, when it is right now."""
    code = "".join(code.split())
    this = int(time.time()) // STEP
    fits = [s for s in range(this - AROUND, this + AROUND + 1) if hmac.compare_digest(code_at(secret, s).encode(), code.encode())]
    return fits[-1] if fits else None


def address(secret: str, username: str) -> str:
    """What the QR code says. The name of the instance keeps the codes of two shops apart in the app."""
    issuer = settings.app_name + ("" if settings.instance_name in ("", "Main") else f" {settings.instance_name}")
    return f"otpauth://totp/{quote(issuer)}:{quote(username)}?" + urlencode({"secret": secret, "issuer": issuer, "digits": DIGITS, "period": STEP})


def _about(user_id: int) -> str:
    return f"user:{user_id}"


def _plain(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def new_codes() -> tuple[list[str], list[dict]]:
    """Ten codes to print, and what is stored of them."""
    codes = []
    for _ in range(CODES):
        text = base64.b32encode(secrets.token_bytes(8)).decode()[:12]
        codes.append("-".join(text[i:i + 4] for i in (0, 4, 8)))
    return codes, [{"hash": fingerprint("recovery", _plain(c)), "used_at": None} for c in codes]


def begin(user_id: int, username: str) -> dict:
    """Nothing is saved before the first right code: until then the old phone, if there is one, keeps working."""
    secret = new_secret()
    until = (now() + dt.timedelta(minutes=SETUP_MINUTES)).isoformat()
    data, version = encrypt(json.dumps({"secret": secret, "until": until}), f"setup:{user_id}")
    return {"secret": secret, "address": address(secret, username), "setup": f"{version}.{data}"}


async def confirm(session: AsyncSession, user_id: int, setup: str, code: str) -> list[str]:
    """Saves the second step after its first right code; the caller commits. Returns the recovery codes, shown once."""
    version, _, data = setup.partition(".")
    try:
        kept = json.loads(decrypt(data, int(version), f"setup:{user_id}"))
    except (KeyMissing, ValueError):
        kept = None
    if kept is None or dt.datetime.fromisoformat(kept["until"]) < now():
        raise ValidationError("The setup took too long. Start again.")
    step = step_of(kept["secret"], code)
    if step is None:
        message = "This code is not right. Check that the time of the phone is set automatically, and type the newest code."
        raise ValidationError(message, details={"field_errors": {"code": message}})
    codes, stored = new_codes()
    secret, key_version = encrypt(kept["secret"], _about(user_id))
    row = (await session.execute(select(Z).where(Z.user_id == user_id))).scalar_one_or_none()
    values = dict(secret_encrypted=secret, key_version=key_version, confirmed_at=now(), last_used_step=step, recovery_codes=stored)
    if row is None:
        session.add(UserSecondStep(user_id=user_id, **values))
    else:
        for k, v in values.items():
            setattr(row, k, v)
    await session.flush()
    return codes


async def check_code(session: AsyncSession, z: UserSecondStep, code: str) -> bool:
    """A code works once, also when it is sent twice at the same moment. The caller commits."""
    secret = decrypt(z.secret_encrypted, z.key_version, _about(z.user_id))
    step = step_of(secret, code)
    if step is None:
        return False
    used = await session.execute(update(Z).where(Z.id == z.id, Z.last_used_step < step).values(last_used_step=step)
                                 .execution_options(synchronize_session=False))
    if used.rowcount != 1:
        return False
    if z.key_version != max(keys()):                                      # a new key was set: encrypted again with it
        z.secret_encrypted, z.key_version = encrypt(secret, _about(z.user_id))
    return True


async def use_recovery_code(session: AsyncSession, z: UserSecondStep, code: str) -> bool:
    await lock_row(session, UserSecondStep, z.id, "key_version")
    await session.refresh(z)
    wanted = fingerprint("recovery", _plain(code))
    at = next((i for i, c in enumerate(z.recovery_codes) if c["used_at"] is None and hmac.compare_digest(c["hash"], wanted)), None)
    if at is None:
        return False
    z.recovery_codes = [{**c, "used_at": now().isoformat()} if i == at else c for i, c in enumerate(z.recovery_codes)]
    await session.flush()
    return True


def codes_left(z: UserSecondStep) -> int:
    return sum(c["used_at"] is None for c in z.recovery_codes)
