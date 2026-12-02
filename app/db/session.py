"""PostgreSQL connection pool helpers using psycopg3."""

from contextlib import contextmanager
from typing import Iterator, Optional

from psycopg_pool import ConnectionPool

from app.config import get_settings


_pool: Optional[ConnectionPool] = None


def get_pool() -> ConnectionPool:
    """Lazily initialize and return the PostgreSQL connection pool."""
    global _pool
    if _pool is None:
        settings = get_settings()
        if not settings.database_url:
            raise RuntimeError(
                "DATABASE_URL is not configured. Copy .env.example to .env and set DATABASE_URL."
            )
        _pool = ConnectionPool(
            conninfo=settings.database_url,
            min_size=1,
            max_size=10,
            open=True,
        )
    return _pool


@contextmanager
def get_connection() -> Iterator:
    """Yield a pooled PostgreSQL connection inside an explicit transaction boundary."""
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


def close_pool() -> None:
    """Close the global connection pool cleanly."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None

