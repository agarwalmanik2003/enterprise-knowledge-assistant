"""Run a read-only PostgreSQL and pgvector check."""

import sys
from math import isclose

import psycopg

from app.config import DatabaseSettings, load_settings


def get_connection(settings: DatabaseSettings | None = None) -> psycopg.Connection:
    """Open a connection. The caller should use it in a with block."""
    if settings is None:
        settings = load_settings()
    return psycopg.connect(
        host=settings.host,
        port=settings.port,
        dbname=settings.name,
        user=settings.user,
        password=settings.password,
        connect_timeout=5,
    )


def test_connection() -> None:
    """Check the configured identity, server, extension and cosine operator."""
    settings = load_settings()
    with get_connection(settings) as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT current_database(), current_user, current_setting('server_version'),
                       (SELECT extversion FROM pg_extension WHERE extname = %s)
                """,
                ("vector",),
            )
            database, user, server, extension = cursor.fetchone()
            if database != settings.name or user != settings.user:
                raise RuntimeError("Connected database or user differs from configuration.")
            if not extension:
                raise RuntimeError("pgvector is missing in the configured database.")

            # <=> returns cosine distance. Subtract it from one for similarity.
            vector = "[1,2,3]"
            cursor.execute("SELECT 1 - (%s::vector <=> %s::vector)", (vector, vector))
            similarity = cursor.fetchone()[0]
            if similarity is None or not isclose(similarity, 1.0, abs_tol=1e-6):
                raise RuntimeError("Expected identical vectors to have similarity 1.")

    print("Connected. Database and user match the configuration.")
    print(f"PostgreSQL {server}, pgvector {extension}")
    print(f"Identical-vector cosine similarity: {similarity:.6f}")


def main() -> int:
    """Return a shell exit code without exposing driver error details."""
    try:
        test_connection()
    except psycopg.OperationalError:
        print("Connection failed. Check PostgreSQL, DB_HOST, DB_PORT, DB_NAME, "
              "DB_USER and DB_PASSWORD in .env or your environment.", file=sys.stderr)
    except psycopg.Error:
        print("Database check failed. Check permissions and pgvector availability.",
              file=sys.stderr)
    except (ValueError, RuntimeError) as error:
        print(f"Database check failed: {error}", file=sys.stderr)
    except OSError:
        print("Cannot read the local configuration. Check .env permissions.", file=sys.stderr)
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
