"""Database connection pool and configuration.

Credentials come only from environment variables (DATABASE_URL, or the
discrete PG* variables). A local .env file next to this package is loaded
when python-dotenv is installed. No credentials are embedded in code.
"""
from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

import psycopg2
import psycopg2.extras
from psycopg2 import pool as psycopg2_pool
from psycopg2.extensions import TRANSACTION_STATUS_IDLE

try:  # Optional convenience for local development only.
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
except Exception:  # pragma: no cover - dotenv is optional at runtime
    pass

_pool: Optional[psycopg2_pool.ThreadedConnectionPool] = None


def get_database_url() -> str:
    url = os.environ.get("DATABASE_URL", "").strip()
    if url:
        return url
    host = os.environ.get("PGHOST", "localhost")
    port = os.environ.get("PGPORT", "5432")
    dbname = os.environ.get("PGDATABASE", "furniture_erp")
    user = os.environ.get("PGUSER", "postgres")
    password = os.environ.get("PGPASSWORD", "")
    auth = user if not password else f"{user}:{password}"
    return f"postgresql://{auth}@{host}:{port}/{dbname}"


def _configure_connection(conn) -> None:
    """Make the unqualified names inside the existing procedures resolve
    to the erp schema, exactly as the demo scripts assume."""
    with conn.cursor() as cur:
        cur.execute("SET search_path TO erp, public")
    conn.commit()


def get_pool() -> psycopg2_pool.ThreadedConnectionPool:
    global _pool
    if _pool is None:
        _pool = psycopg2_pool.ThreadedConnectionPool(
            minconn=1,
            maxconn=20,
            dsn=get_database_url(),
            cursor_factory=psycopg2.extras.RealDictCursor,
        )
        # Pooled connections start fresh; configure each new one lazily on
        # first checkout is unnecessary because search_path is also set
        # explicitly in every transaction helper below (SET LOCAL).
    return _pool


@contextmanager
def get_connection() -> Iterator:
    """Yield a pooled connection.

    On exit, any transaction that was not committed is rolled back, so a
    failed request can never leak a partial transaction back into the pool.
    Callers that succeed must call conn.commit() explicitly.
    """
    conn = None
    try:
        conn = get_pool().getconn()
        _configure_connection(conn)  # cheap session SET; safe on every checkout
        yield conn
    finally:
        if conn is not None:
            try:
                if conn.get_transaction_status() != TRANSACTION_STATUS_IDLE:
                    conn.rollback()
            except Exception:
                try:
                    get_pool().putconn(conn, close=True)
                    conn = None
                except Exception:
                    pass
            if conn is not None:
                get_pool().putconn(conn)


def ping_database() -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            row = cur.fetchone()
        conn.rollback()
    return bool(row and list(row.values())[0] == 1)
