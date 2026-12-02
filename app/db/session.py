"""Lazy PostgreSQL connection pool helpers using psycopg3.

Never connects to PostgreSQL at import time and never leaks credentials in errors.
"""

from contextlib import contextmanager
from typing import Iterator, Optional
from urllib.parse import urlsplit

from psycopg_pool import ConnectionPool

from app.config import get_settings


class DatabaseConnectionError(RuntimeError):
    """Safe connection error raised without exposing database passwords or secrets."""


_pool: Optional[ConnectionPool] = None
_pool_conninfo_hash: Optional[int] = None


def redact_database_url(database_url: str) -> str:
    """Return a credential-free host/database description safe for error messages."""
    try:
        parsed = urlsplit(database_url)
        host = parsed.hostname or "unknown-host"
        port = f":{parsed.port}" if parsed.port else ""
        dbname = parsed.path or "/unknown-db"
        scheme = parsed.scheme or "postgresql"
        return f"{scheme}://{host}{port}{dbname}"
    except Exception:
        return "postgresql://<redacted>"


def get_pool(database_url: Optional[str] = None) -> ConnectionPool:
    """Lazily initialize and return the PostgreSQL connection pool without secret leaks."""
    global _pool, _pool_conninfo_hash
    settings = get_settings()
    conninfo = database_url if database_url is not None else settings.database_url

    if not conninfo or not conninfo.strip():
        raise DatabaseConnectionError(
            "PostgreSQL backend selected, but DATABASE_URL is not configured. "
            "Set DATABASE_URL in your local .env or switch REPOSITORY_BACKEND=in_memory."
        )

    target_hash = hash(conninfo)
    if _pool is not None and _pool_conninfo_hash != target_hash:
        close_pool()

    if _pool is None:
        safe_target = redact_database_url(conninfo)
        try:
            _pool = ConnectionPool(
                conninfo=conninfo,
                min_size=settings.db_pool_min_size,
                max_size=settings.db_pool_max_size,
                open=True,
                timeout=5.0,
            )
            _pool_conninfo_hash = target_hash
        except Exception as exc:
            _pool = None
            _pool_conninfo_hash = None
            raise DatabaseConnectionError(
                f"Unable to initialize PostgreSQL connection pool for {safe_target} ({type(exc).__name__})."
            ) from None

    return _pool


@contextmanager
def get_connection(database_url: Optional[str] = None) -> Iterator:
    """Check out a pooled PostgreSQL connection and always return it to the pool."""
    pool = get_pool(database_url=database_url)
    try:
        with pool.connection() as conn:
            yield conn
    except DatabaseConnectionError:
        raise
    except Exception as exc:
        settings = get_settings()
        safe_target = redact_database_url(database_url or settings.database_url or "")
        raise DatabaseConnectionError(
            f"PostgreSQL connection operation failed for {safe_target} ({type(exc).__name__})."
        ) from None


def close_pool() -> None:
    """Close the global connection pool cleanly."""
    global _pool, _pool_conninfo_hash
    if _pool is not None:
        _pool.close()
        _pool = None
        _pool_conninfo_hash = None
