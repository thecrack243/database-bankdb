"""FURNI-BASE ERP backend application entry point.

Run from app/backend:  uvicorn app.main:app --reload --port 8000
"""
from __future__ import annotations

import logging
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException

from .envelope import (
    CATEGORY_DB_ERROR,
    CATEGORY_INVALID,
    CATEGORY_NOT_FOUND,
    ApiError,
    error_response,
    ok,
)
from .routes import router

log = logging.getLogger("furni-base-backend")

DEFAULT_CORS_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:3000,http://127.0.0.1:3000"
)


def _cors_origins() -> list[str]:
    raw = os.environ.get("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
    return [o.strip() for o in raw.split(",") if o.strip()]


def create_app() -> FastAPI:
    app = FastAPI(
        title="FURNI-BASE ERP API",
        description=(
            "Simulation backend between the React frontend and PostgreSQL. "
            "All business operations call the existing erp procedures/functions."
        ),
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )
    app.include_router(router)

    @app.get("/", tags=["root"])
    def root():
        return ok(
            "FURNI-BASE ERP backend API. See /api/health, /docs and API_CONTRACT.md.",
            {"service": "FURNI-BASE ERP API", "health": "/api/health", "docs": "/docs"},
        )

    @app.exception_handler(ApiError)
    async def api_error_handler(_request: Request, exc: ApiError):
        return error_response(
            exc.category,
            exc.message,
            exc.status_code,
            data=exc.data,
            rolled_back=exc.rolled_back,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
            for e in exc.errors()
        ]
        first = details[0]["message"] if details else "Invalid request."
        return error_response(
            CATEGORY_INVALID,
            f"Invalid input: {first}",
            422,
            rolled_back=False,
            detail=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_handler(_request: Request, exc: StarletteHTTPException):
        category = CATEGORY_NOT_FOUND if exc.status_code == 404 else CATEGORY_INVALID
        message = "The requested route or record does not exist." if exc.status_code == 404 else str(exc.detail)
        return error_response(category, message, exc.status_code, rolled_back=False)

    @app.exception_handler(Exception)
    async def unhandled_handler(_request: Request, exc: Exception):
        log.exception("unhandled error: %s", exc.__class__.__name__)
        return error_response(
            CATEGORY_DB_ERROR, "Unexpected server error.", 500, rolled_back=True
        )

    return app


app = create_app()
