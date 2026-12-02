"""Idempotent SQL migration runner with SHA-256 checksum and lock protection."""

import hashlib
from pathlib import Path
from typing import Optional

from app.db.session import get_connection


MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_ADVISORY_LOCK_ID = 77420911


class MigrationError(Exception):
    """Raised when a migration fails or an applied migration checksum mismatches."""


def compute_migration_checksum(sql_text: str) -> str:
    """Compute a deterministic SHA-256 digest for a migration file."""
    normalized = sql_text.replace("\r\n", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def run_migrations(database_url: Optional[str] = None) -> list[str]:
    """Apply unapplied .sql migrations safely in order with checksum verification."""
    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    applied: list[str] = []

    with get_connection(database_url=database_url) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s);", (MIGRATION_ADVISORY_LOCK_ID,))
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        filename        TEXT PRIMARY KEY,
                        checksum_sha256 TEXT NOT NULL,
                        applied_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    );
                    """
                )

                for sql_file in sql_files:
                    sql_text = sql_file.read_text(encoding="utf-8")
                    checksum = compute_migration_checksum(sql_text)

                    cur.execute(
                        "SELECT checksum_sha256 FROM schema_migrations WHERE filename = %s;",
                        (sql_file.name,),
                    )
                    row = cur.fetchone()
                    if row is not None:
                        recorded_checksum = row[0]
                        if recorded_checksum != checksum:
                            raise MigrationError(
                                f"Checksum mismatch for already-applied migration '{sql_file.name}': "
                                f"expected {recorded_checksum}, got {checksum}."
                            )
                        continue

                    cur.execute(sql_text)
                    cur.execute(
                        """
                        INSERT INTO schema_migrations (filename, checksum_sha256)
                        VALUES (%s, %s);
                        """,
                        (sql_file.name, checksum),
                    )
                    applied.append(sql_file.name)

    return applied


if __name__ == "__main__":
    newly_applied = run_migrations()
    print(f"Applied migrations: {newly_applied}")
