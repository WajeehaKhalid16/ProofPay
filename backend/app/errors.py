"""Application errors and the uniform JSON error format.

Every error response has the shape:
    {"error": {"code": "SOME_CODE", "message": "Human-readable text", "fields": [...]}}

Unexpected exceptions return a generic 500 without stack traces or internals.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("proofpay")


class AppError(Exception):
    status_code = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, fields: list[dict] | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.fields = fields or []


class NotFoundError(AppError):
    status_code = 404
    code = "NOT_FOUND"


class ConflictError(AppError):
    status_code = 409
    code = "CONFLICT"


class InvalidInputError(AppError):
    status_code = 422
    code = "VALIDATION_ERROR"


class PreconditionRequiredError(AppError):
    status_code = 428
    code = "REVISION_REQUIRED"


class ServiceUnavailableError(AppError):
    status_code = 503
    code = "SERVICE_UNAVAILABLE"


class UpstreamError(AppError):
    status_code = 502
    code = "UPSTREAM_ERROR"


def _body(code: str, message: str, fields: list[dict] | None = None) -> dict:
    return {"error": {"code": code, "message": message, "fields": fields or []}}


def _field_path(loc: tuple) -> str:
    # Drop the leading "body"/"query"/"path" marker for readability.
    parts = [str(p) for p in loc[1:]] if loc and loc[0] in ("body", "query", "path") else [str(p) for p in loc]
    return ".".join(parts) or "request"


def _friendly(err: dict) -> str:
    kind = err.get("type", "")
    ctx = err.get("ctx") or {}
    if kind == "missing" or (kind == "string_too_short" and ctx.get("min_length") == 1):
        return "This field is required."
    if kind == "string_too_long":
        return f"Must be at most {ctx.get('max_length')} characters."
    if kind == "string_type":
        return "Must be text. Send amounts as strings, for example \"250.00\"."
    if kind == "extra_forbidden":
        return "This field is not allowed."
    if kind in ("int_type", "bool_type") or (kind == "int_parsing"):
        return "Must be a whole number (not text, a decimal or true/false)."
    if kind == "value_error":
        return str(err.get("msg", "Invalid value.")).removeprefix("Value error, ").capitalize() + "."
    return err.get("msg", "Invalid value.")


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=_body(exc.code, exc.message, exc.fields))

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [
            {"field": _field_path(tuple(err.get("loc", ()))), "message": _friendly(err)} for err in exc.errors()
        ]
        return JSONResponse(status_code=422, content=_body("VALIDATION_ERROR", "Some fields are invalid.", fields))

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR"
        message = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(status_code=exc.status_code, content=_body(code, message))

    @app.exception_handler(Exception)
    async def _unexpected(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error", exc_info=exc)
        return JSONResponse(status_code=500, content=_body("INTERNAL_ERROR", "An unexpected error occurred."))
