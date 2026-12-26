"""Install and check the Phase 6 schema without replacing existing tables."""

import sys
from pathlib import Path

import psycopg

from app.config import load_settings
from app.database.connection import get_connection

MIGRATION = Path(__file__).parent / "migrations/001_knowledge_base.sql"


def check_schema(conn: psycopg.Connection) -> None:
    """Compare actual columns and constraints with the versioned SQL."""
    for table in ("documents", "chunks"):
        columns = conn.execute("""
            SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
                   pg_get_expr(d.adbin, d.adrelid)
            FROM pg_attribute a
            LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
            WHERE a.attrelid=to_regclass(%s) AND a.attnum>0 AND NOT a.attisdropped
        """, (table,)).fetchall()
        expected = {
            "created_at": "timestamp with time zone",
            "updated_at": "timestamp with time zone",
            "document_id": "text", "metadata": "jsonb",
        }
        if table == "documents":
            expected.update(title="text", department="text", category="text",
                            source_url="text", access_groups="text[]", sha256="text")
        else:
            expected.update(chunk_id="text", chunk_index="integer", content="text",
                            heading_path="text[]", token_count="integer", line_start="integer",
                            line_end="integer", embedding="vector(384)", embedding_model="text",
                            embedding_input_hash="text")
        for name, kind in expected.items():
            required = name not in {"category", "heading_path"}
            default = "now()" if name in {"created_at", "updated_at"} else None
            if (name, kind, required, default) not in columns:
                raise ValueError(f"Incompatible or missing schema: check {table}.{name} ({kind}).")
        if len(columns) != len(expected):
            raise ValueError(f"Incompatible schema: unexpected columns in {table}.")

        constraints = {row[0] for row in conn.execute("""
            SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conrelid=to_regclass(%s) AND convalidated AND conenforced
        """, (table,))}
        required_keys = {"PRIMARY KEY (document_id)"} if table == "documents" else {
            "PRIMARY KEY (chunk_id)", "UNIQUE (document_id, chunk_index)",
            "FOREIGN KEY (document_id) REFERENCES documents(document_id)",
            "CHECK ((chunk_index >= 0))", "CHECK ((line_start >= 1))",
            "CHECK ((line_end >= line_start))",
            "CHECK (((token_count >= 1) AND (token_count <= 512)))",
        }
        missing = required_keys - constraints
        if missing:
            raise ValueError(f"Incompatible schema: {table} missing {sorted(missing)}")


def initialize(conn: psycopg.Connection) -> None:
    settings = load_settings()
    database, user, extension = conn.execute("""
        SELECT current_database(), current_user,
               (SELECT extversion FROM pg_extension WHERE extname=%s)
    """, ("vector",)).fetchone()
    if database != settings.name or user != settings.user or not extension:
        raise ValueError("Check the configured database, user and installed vector extension.")
    conn.execute(MIGRATION.read_text(encoding="utf-8"))
    check_schema(conn)
    conn.execute(MIGRATION.with_name("002_full_text.sql").read_text(encoding="utf-8"))


def main() -> int:
    try:
        with get_connection() as conn:
            initialize(conn)
    except psycopg.errors.InsufficientPrivilege as exc:
        print(f"{exc.diag.message_primary}. No grants changed. Review privileges before retrying.",
              file=sys.stderr)
    except psycopg.OperationalError:
        print("Connection failed. Check local PostgreSQL and database settings.", file=sys.stderr)
    except psycopg.Error as exc:
        print(f"Schema initialization failed: {exc.diag.message_primary}", file=sys.stderr)
    except ValueError as exc:
        print(exc, file=sys.stderr)
    else:
        print("Database identity, pgvector, documents and chunks schema verified.")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
