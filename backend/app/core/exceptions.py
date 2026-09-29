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


async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"code": exc.code, "message": exc.message, "details": exc.details},
    )
