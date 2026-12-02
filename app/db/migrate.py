"""Idempotent SQL migration runner for MemoraX."""

from pathlib import Path

from app.db.session import get_connection


MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def run_migrations() -> list[str]:
    """Apply all unapplied .sql files in alphabetical order inside transactions."""
    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    applied: list[str] = []

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    filename   TEXT PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        conn.commit()

        for sql_file in sql_files:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM schema_migrations WHERE filename = %s;",
                    (sql_file.name,),
                )
                if cur.fetchone() is not None:
                    continue

                sql_text = sql_file.read_text(encoding="utf-8")
                cur.execute(sql_text)
                cur.execute(
                    "INSERT INTO schema_migrations (filename) VALUES (%s);",
                    (sql_file.name,),
                )
            conn.commit()
            applied.append(sql_file.name)

    return applied


if __name__ == "__main__":
    newly_applied = run_migrations()
    print(f"Applied migrations: {newly_applied}")

