"""Consistent JSON envelope and database-error categorisation.

Every response body has the shape:

    {
      "success": bool,
      "message": str,
      "data": object | null,
      "error": null | {"category": str, "message": str, "rolled_back": bool | null}
    }

Error categories used by the frontend:
  - insufficient_stock   (HTTP 409)  procedure/function raised 'Insufficient ...'
  - invalid_input        (HTTP 422, or 409 for a conflicting current state)
  - serialization_failure(HTTP 409)  SQLSTATE 40001 / 40P01 - safe to retry
  - not_found            (HTTP 404)
  - db_error             (HTTP 500/503) generic, no internals leaked
"""
from __future__ import annotations

import datetime
import decimal
from typing import Any, Optional

import psycopg2
from fastapi.responses import JSONResponse

CATEGORY_INSUFFICIENT = "insufficient_stock"
CATEGORY_INVALID = "invalid_input"
CATEGORY_SERIALIZATION = "serialization_failure"
CATEGORY_NOT_FOUND = "not_found"
CATEGORY_DB_ERROR = "db_error"


class ApiError(Exception):
    def __init__(
        self,
        category: str,
        message: str,
        status_code: int = 409,
        data: Optional[dict] = None,
        rolled_back: Optional[bool] = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.message = message
        self.status_code = status_code
        self.data = data
        self.rolled_back = rolled_back


def to_jsonable(value: Any) -> Any:
    """Recursively convert psycopg2 values (Decimal, dates) to JSON types."""
    if isinstance(value, decimal.Decimal):
        if value == value.to_integral_value():
            return int(value)
        return float(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v) for v in value]
    return value


def ok(message: str, data: Any = None, status_code: int = 200) -> JSONResponse:
    body = {
        "success": True,
        "message": message,
        "data": to_jsonable(data),
        "error": None,
    }
    return JSONResponse(status_code=status_code, content=body)


def error_response(
    category: str,
    message: str,
    status_code: int,
    data: Any = None,
    rolled_back: Optional[bool] = None,
    detail: Any = None,
) -> JSONResponse:
    error: dict[str, Any] = {
        "category": category,
        "message": message,
        "rolled_back": rolled_back,
    }
    if detail is not None:
        error["detail"] = to_jsonable(detail)
    body = {
        "success": False,
        "message": message,
        "data": to_jsonable(data) if data is not None else None,
        "error": error,
    }
    return JSONResponse(status_code=status_code, content=body)


def _primary_message(exc: Exception) -> str:
    text = str(exc).strip()
    return text.splitlines()[0].strip() if text else exc.__class__.__name__


def categorize_db_error(exc: Exception) -> tuple[str, str, int]:
    """Map a psycopg2 error to (category, safe message, HTTP status).

    The existing procedures raise generic RAISE EXCEPTION (SQLSTATE P0001)
    with human-readable messages such as 'Insufficient raw material ...',
    while adjust_inventory raises check_violation (23514) with an
    'Insufficient stock ...' message. Message checks therefore come first.
    Connection failures are genericised so hosts/credentials never leak.
    """
    if isinstance(exc, psycopg2.OperationalError):
        return CATEGORY_DB_ERROR, "Database unavailable. Check DATABASE_URL and that PostgreSQL is running.", 503

    pgcode = getattr(exc, "pgcode", None)
    message = _primary_message(exc)
    lowered = message.lower()

    if "insufficient" in lowered:
        return CATEGORY_INSUFFICIENT, message, 409
    if pgcode in ("40001", "40P01"):
        return (
            CATEGORY_SERIALIZATION,
            "Serialization failure (concurrent transaction conflict). The transaction was rolled back; retrying the whole operation is safe.",
            409,
        )
    if pgcode == "P0001" and "does not exist" in lowered:
        return CATEGORY_NOT_FOUND, message, 404
    if pgcode in ("23505", "23503", "23514", "23502", "22P02", "22003") or any(
        word in lowered
        for word in ("exceeds", "invalid", "must be positive", "closed", "cancelled", "already")
    ):
        return CATEGORY_INVALID, message, 422
    if pgcode and pgcode.startswith("23"):
        return CATEGORY_INVALID, message, 422
    return CATEGORY_DB_ERROR, message or "Unexpected database error.", 500


def api_error_from_db(exc: Exception, data: Optional[dict] = None) -> ApiError:
    category, message, status = categorize_db_error(exc)
    return ApiError(
        category=category,
        message=message,
        status_code=status,
        data=data,
        rolled_back=True if category != CATEGORY_DB_ERROR or status != 503 else True,
    )
