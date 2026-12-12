"""Secure storage and serving of user-uploaded files.

Uploads are untrusted. Rules enforced here:

* Files are stored under ``settings.storage_dir`` — a private directory that is
  never mounted as static files. They are served only through authenticated,
  permission-checked API endpoints (see ``file_response``).
* The type is decided from the file's actual bytes, never from its name or the
  client's Content-Type. The declared Content-Type must still be allow-listed and
  agree with the detected type.
* Images (JPEG / PNG / WebP) are fully decoded and re-encoded (JPEG, or PNG when
  the image has transparency). Anything hidden in the original bytes — HTML,
  scripts, polyglot payloads, EXIF metadata — is discarded. SVG, HTML, JS and every
  other type are rejected.
* PDFs are checked structurally and always served as a download (attachment).
* Names are generated server-side (``<category>/<owner id>/<uuid>.<ext>``); a stored
  key must match that exact pattern and resolve inside the storage root before any
  file is read, so a key can never point elsewhere (no path traversal).
"""
from __future__ import annotations

import io
import re
import uuid
import warnings
from pathlib import Path

from fastapi import UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from app.core.config import settings
from app.core.exceptions import AppError, NotFoundError

JPEG, PNG, WEBP, PDF = "image/jpeg", "image/png", "image/webp", "application/pdf"
IMAGE_TYPES = frozenset({JPEG, PNG, WEBP})
DOC_TYPES = IMAGE_TYPES | {PDF}

# Browsers sometimes send these aliases for the same formats.
_MIME_ALIASES = {"image/jpg": JPEG, "image/pjpeg": JPEG, "image/x-png": PNG}

MAX_IMAGE_PIXELS = 40_000_000  # decompression-bomb guard (~40 MP)
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
_CHUNK = 64 * 1024

_EXT_MEDIA = {".jpg": JPEG, ".png": PNG, ".pdf": PDF}
_KEY_RE = re.compile(r"^[a-z_]+/\d+/[0-9a-f]{32}\.(jpg|png|pdf)$")


class FileTooLargeError(AppError):
    status_code = 413
    code = "file_too_large"


class UnsupportedFileError(AppError):
    status_code = 415
    code = "unsupported_file"


def storage_root() -> Path:
    return Path(settings.storage_dir).resolve()


# ---------------------------------------------------------------- validation
async def _read_limited(file: UploadFile) -> bytes:
    limit = settings.max_upload_mb * 1024 * 1024
    buf = bytearray()
    while chunk := await file.read(_CHUNK):
        buf += chunk
        if len(buf) > limit:
            raise FileTooLargeError(f"File too large (max {settings.max_upload_mb} MB).")
    if not buf:
        raise UnsupportedFileError("The file is empty.")
    return bytes(buf)


def sniff(data: bytes) -> str | None:
    """Detect the real type from magic bytes (None = not an accepted type)."""
    if data.startswith(b"\xff\xd8\xff"):
        return JPEG
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return PNG
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return WEBP
    if data.startswith(b"%PDF-"):
        return PDF
    return None


def _detect(data: bytes, declared: str | None, allowed: frozenset[str]) -> str:
    declared = (declared or "").split(";")[0].strip().lower()
    declared = _MIME_ALIASES.get(declared, declared)
    if declared not in allowed:
        raise UnsupportedFileError(
            f"Unsupported file type '{declared or 'unknown'}'. Allowed: {_describe(allowed)}."
        )
    actual = sniff(data)
    if actual not in allowed:
        raise UnsupportedFileError(
            f"The file's content is not a valid {_describe(allowed)} file."
        )
    if actual != declared:
        raise UnsupportedFileError(
            f"The file's content ({actual}) does not match its declared type ({declared})."
        )
    return actual


def _describe(allowed: frozenset[str]) -> str:
    names = {JPEG: "JPEG", PNG: "PNG", WEBP: "WebP", PDF: "PDF"}
    return ", ".join(names[t] for t in (JPEG, PNG, WEBP, PDF) if t in allowed)


def _reencode_image(data: bytes) -> tuple[bytes, str]:
    """Decode fully and re-encode to a clean raster; returns (bytes, extension)."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                probe.verify()  # structural check
            with Image.open(io.BytesIO(data)) as img:
                if img.format not in ("JPEG", "PNG", "WEBP"):
                    raise UnsupportedFileError("Unsupported image format.")
                img.load()
                img = ImageOps.exif_transpose(img)
                has_alpha = img.mode in ("RGBA", "LA") or (
                    img.mode == "P" and "transparency" in img.info
                )
                clean = img.convert("RGBA" if has_alpha else "RGB")
                # Pillow re-emits some metadata from .info on save (e.g. the JPEG
                # COM comment, the ICC profile) — drop all of it: pixels only.
                clean.info.clear()
                out = io.BytesIO()
                if has_alpha:
                    clean.save(out, format="PNG", optimize=True)
                    return out.getvalue(), ".png"
                clean.save(out, format="JPEG", quality=88, optimize=True)
                return out.getvalue(), ".jpg"
    except UnsupportedFileError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise UnsupportedFileError("Image dimensions are too large.")
    except Exception:
        raise UnsupportedFileError("The image could not be read; it may be corrupt.")


def _check_pdf(data: bytes) -> None:
    if b"%%EOF" not in data[-2048:]:
        raise UnsupportedFileError("The PDF is incomplete or corrupt.")


# ---------------------------------------------------------------- storing
def _write(category: str, owner_id: int, payload: bytes, ext: str) -> str:
    key = f"{category}/{int(owner_id)}/{uuid.uuid4().hex}{ext}"
    if not _KEY_RE.match(key):  # category names are code constants; guard anyway
        raise ValueError(f"Invalid storage key {key!r}")
    path = storage_root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return key


async def store_image(file: UploadFile, category: str, owner_id: int) -> str:
    """Validate + re-encode an image upload; returns its private storage key."""
    data = await _read_limited(file)
    _detect(data, file.content_type, IMAGE_TYPES)
    payload, ext = _reencode_image(data)
    return _write(category, owner_id, payload, ext)


async def store_document(file: UploadFile, category: str, owner_id: int) -> str:
    """Validate a document upload (image or PDF); returns its private storage key."""
    data = await _read_limited(file)
    kind = _detect(data, file.content_type, DOC_TYPES)
    if kind == PDF:
        _check_pdf(data)
        return _write(category, owner_id, data, ".pdf")
    payload, ext = _reencode_image(data)
    return _write(category, owner_id, payload, ext)


def discard(key: str) -> None:
    """Remove a file this request just stored (used when the DB update is refused)."""
    path = _resolve(key)
    if path is not None:
        path.unlink(missing_ok=True)


# ---------------------------------------------------------------- request size guard
_FORM_OVERHEAD = 64 * 1024  # multipart boundaries, part headers, small text fields


class _BodyTooLarge(BaseException):
    """BaseException so FastAPI's body-parsing ``except Exception`` can't turn it into a 400."""


class UploadSizeLimitMiddleware:
    """Rejects oversized multipart bodies BEFORE they are parsed.

    FastAPI reads (and spools to a temp file) the whole form before any dependency —
    including authentication — runs, and Starlette sets no size limit on file parts.
    Without this guard anyone, even anonymous, could make the server buffer an
    arbitrarily large upload. The per-file limit in ``_read_limited`` still applies.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers") or [])
        if not headers.get(b"content-type", b"").lower().startswith(b"multipart/form-data"):
            return await self.app(scope, receive, send)

        limit = settings.max_upload_mb * 1024 * 1024 + _FORM_OVERHEAD
        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            return await _reject_too_large(send)

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await _reject_too_large(send)


async def _reject_too_large(send) -> None:
    body = (
        b'{"code":"file_too_large","message":"Upload too large (max '
        + str(settings.max_upload_mb).encode()
        + b' MB).","details":{}}'
    )
    await send({
        "type": "http.response.start", "status": 413,
        "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close")],
    })
    await send({"type": "http.response.body", "body": body})


# ---------------------------------------------------------------- serving
def _resolve(key: str | None) -> Path | None:
    """The on-disk path for a stored key, or None. Rejects anything that is not a
    server-generated key (e.g. legacy '/uploads/..' values or traversal attempts)."""
    if not key or not _KEY_RE.match(key):
        return None
    root = storage_root()
    path = (root / key).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    return path


def has_file(key: str | None) -> bool:
    return _resolve(key) is not None


def _safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._") or "file"
    return base[:80]


def file_response(key: str | None, *, download_name: str, attachment: bool) -> FileResponse:
    """Serve a stored file with headers that stop the browser treating it as
    active content. PDFs are always downloads."""
    path = _resolve(key)
    if path is None:
        raise NotFoundError("File not found")
    media_type = _EXT_MEDIA[path.suffix]
    if media_type == PDF:
        attachment = True
    filename = f"{_safe_name(Path(download_name).stem)}{path.suffix}"
    disposition = "attachment" if attachment else "inline"
    return FileResponse(
        path,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "private, no-store",
        },
    )
