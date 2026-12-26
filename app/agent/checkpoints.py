"""Explicit PostgreSQL setup and per-thread serialization across processes."""

from contextlib import contextmanager
from pathlib import Path

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg import Connection
from psycopg.rows import dict_row

from app.database.connection import get_connection

MIGRATION = Path(__file__).parents[1] / "database/migrations/003_support_tickets.sql"


def configure(conn: Connection) -> PostgresSaver:
    conn.autocommit = True
    conn.prepare_threshold = 0
    conn.row_factory = dict_row
    return PostgresSaver(conn)


def setup(conn: Connection) -> None:
    saver = configure(conn)
    saver.setup()
    conn.execute(MIGRATION.read_text(encoding="utf-8"))


@contextmanager
def thread_lock(conn: Connection, thread_id: str):
    conn.execute("SELECT pg_advisory_lock(hashtextextended(%s, 0))", (thread_id,))
    try:
        yield
    finally:
        conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (thread_id,))


if __name__ == "__main__":
    with get_connection() as connection:
        setup(connection)
    print("LangGraph checkpoints and simulated support tickets initialized.")
