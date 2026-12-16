"""Database connection helpers for the FURNI-BASE API.

The connection string is read from the DATABASE_URL environment variable.
All queries use parameterized SQL. The erp schema is selected per connection.
"""

import os

import psycopg2
from psycopg2.extras import RealDictCursor


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    host = os.getenv("PGHOST", "127.0.0.1")
    port = os.getenv("PGPORT", "5432")
    user = os.getenv("PGUSER", "postgres")
    password = os.getenv("PGPASSWORD", "")
    name = os.getenv("PGDATABASE", "furniture_erp")
    auth = f"{user}:{password}@" if password else f"{user}@"
    return f"postgresql://{auth}{host}:{port}/{name}"


def connect():
    conn = psycopg2.connect(database_url(), cursor_factory=RealDictCursor)
    with conn.cursor() as cur:
        cur.execute("SET search_path TO erp, public")
    conn.commit()
    return conn
