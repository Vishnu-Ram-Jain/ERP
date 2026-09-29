"""Small helper for saving uploaded files to the local uploads directory."""
import os
import uuid
from pathlib import Path

from fastapi import UploadFile

from app.core.config import settings
from app.core.exceptions import ValidationError

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
DOC_TYPES = IMAGE_TYPES | {"application/pdf"}


async def save_upload(
    file: UploadFile, subdir: str, *, allowed: set[str] | None = None
) -> str:
    data = await file.read()
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise ValidationError(f"File too large (max {settings.max_upload_mb} MB)")
    if allowed and file.content_type not in allowed:
        raise ValidationError(f"Unsupported file type: {file.content_type}")

    ext = os.path.splitext(file.filename or "")[1].lower() or ".bin"
    name = f"{uuid.uuid4().hex}{ext}"
    base = Path(settings.uploads_dir) / subdir
    base.mkdir(parents=True, exist_ok=True)
    (base / name).write_bytes(data)

    # Public URL path (served by the /uploads static mount).
    return f"/{settings.uploads_dir}/{subdir}/{name}".replace("\\", "/")
