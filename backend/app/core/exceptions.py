"""Typed application errors and a consistent JSON error envelope."""
from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base class for expected, user-facing errors."""

    status_code = 400
    code = "error"

    def __init__(self, message: str, *, details: dict | None = None):
        self.message = message
        self.details = details or {}
        super().__init__(message)


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationError(AppError):
    status_code = 422
    code = "validation_error"


class PermissionDeniedError(AppError):
    status_code = 403
    code = "permission_denied"


async def integrity_error_handler(_request: Request, exc) -> JSONResponse:
    """Last line of defence for DB constraint violations (e.g. a unique value that
    a service pre-check missed, or a concurrent insert). The transaction has already
    been rolled back by the session; report a conflict instead of a 500."""
    detail = str(getattr(exc, "orig", exc))
    field = detail.split("failed:")[-1].strip() if "UNIQUE" in detail.upper() else ""
    return JSONResponse(
        status_code=409,
        content={
            "code": "conflict",
            "message": "This conflicts with an existing record"
            + (f" ({field})" if field else "")
            + ". Please refresh and try again.",
            "details": {},
        },
    )


# Lock waits that ran out: SQLite's busy timeout ("database is locked"/"busy") and
# PostgreSQL lock_not_available, deadlock_detected and serialization_failure.
_LOCK_SQLSTATES = {"55P03", "40P01", "40001"}


def is_lock_timeout(exc) -> bool:
    orig = getattr(exc, "orig", None)
    state = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if state in _LOCK_SQLSTATES:
        return True
    text = str(orig if orig is not None else exc).lower()
    return "database is locked" in text or "database table is locked" in text or "database is busy" in text


async def database_error_handler(_request: Request, exc) -> JSONResponse:
    """A write that could not get its lock in time (another save of the same records was
    still running). The transaction was rolled back, so nothing was saved; the caller
    may simply retry. Any other database error is re-raised unchanged (a real 500)."""
    if not is_lock_timeout(exc):
        raise exc
    return JSONResponse(
        status_code=503,
        headers={"Retry-After": "2"},
        content={
            "code": "database_busy",
            "message": "The system is busy with another save of the same records. Nothing was "
                       "saved. Please try again in a moment.",
            "details": {},
        },
    )


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, "details": exc.details},
    )
