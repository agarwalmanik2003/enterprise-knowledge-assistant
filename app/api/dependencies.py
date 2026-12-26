"""Pooled, autocommit database resources and durable request reservations."""

from contextlib import contextmanager
from functools import cached_property
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.agent.service import Identity, postgres_workflow
from app.config import load_settings


class ApiConnection(Connection):
    @cached_property
    def workflow(self):
        return postgres_workflow(self)


class PendingRequest(HTTPException):
    """Only an identical request from the owning session can reach this branch."""

    def __init__(self):
        super().__init__(409, "Operation still pending.")


class Store:
    def __init__(self, conn: ApiConnection):
        self.conn = conn

    @property
    def workflow(self):
        return self.conn.workflow

    def health(self) -> tuple[bool, bool]:
        row = self.conn.execute("""
            SELECT EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector') AS vector,
                   bool_and(to_regclass(name) IS NOT NULL) AS ready
            FROM unnest(ARRAY['api_sessions','api_requests','documents','chunks',
                'support_tickets','checkpoint_blobs','checkpoint_writes','checkpoints',
                'checkpoint_migrations']) AS tables(name)
        """).fetchone()
        return row["vector"], row["ready"]

    def create(self, session_id: str, digest: str, profile: str) -> None:
        self.conn.execute("INSERT INTO api_sessions(session_id, token_hash, profile) VALUES (%s,%s,%s)",
                          (session_id, digest, profile))

    def lookup(self, digest: str):
        return self.conn.execute("""
            SELECT session_id::text, profile FROM api_sessions
            WHERE token_hash=%s AND expires_at > now()
        """, (digest,)).fetchone()

    def claim(self, session: str, request_id: str, fingerprint: str) -> str | None:
        """Only the insert winner may invoke a graph operation."""
        key = (session, request_id)
        row = self.conn.execute("""
            INSERT INTO api_requests(session_id,request_id,fingerprint) VALUES (%s,%s,%s)
            ON CONFLICT DO NOTHING RETURNING request_id
        """, (*key, fingerprint)).fetchone()
        if row:
            return None
        existing = self.conn.execute("""
            SELECT fingerprint, workflow_id::text FROM api_requests
            WHERE session_id=%s AND request_id=%s
        """, key).fetchone()
        if existing["fingerprint"] != fingerprint:
            raise HTTPException(409, "Request ID already used.")
        if not existing["workflow_id"]:
            raise PendingRequest()
        return existing["workflow_id"]

    def finish(self, session: str, request_id: str, workflow: str) -> None:
        self.conn.execute("""
            UPDATE api_requests SET workflow_id=%s WHERE session_id=%s AND request_id=%s
        """, (workflow, session, request_id))

    def tickets(self, who: Identity, ticket_id: str | None = None) -> list[dict]:
        return self.conn.execute("""
            SELECT ticket_id,question_id,assigned_department,status,escalation_reason,rag_attempt_count,created_at
            FROM support_tickets WHERE session_id=%s AND user_id=%s
            AND (%s::uuid IS NULL OR ticket_id=%s) ORDER BY created_at DESC
        """, (who.session_id, who.user_id, ticket_id, ticket_id)).fetchall()


class Resources:
    def __init__(self):
        settings = load_settings()
        self.pool = ConnectionPool(
            connection_class=ApiConnection, min_size=0, max_size=4, open=False, timeout=4,
            kwargs=dict(host=settings.host, port=settings.port, dbname=settings.name,
                        user=settings.user, password=settings.password, connect_timeout=3,
                        autocommit=True, prepare_threshold=0, row_factory=dict_row),
        )

    def open(self):
        self.pool.open()

    def close(self):
        self.pool.close()

    @contextmanager
    def acquire(self):
        with self.pool.connection() as conn:
            yield Store(conn)


def get_store(request: Request):
    with request.app.state.resources.acquire() as store:
        yield store


Database = Annotated[Store, Depends(get_store)]
