"""Use real SQL with temporary session, ledger, ticket and checkpoint tables."""

import os
import unittest
from contextlib import nullcontext
from datetime import datetime
from uuid import uuid4

from fastapi.testclient import TestClient

from app.agent.service import postgres_workflow
from app.api.dependencies import Store
from app.api.main import create_app
from app.database.connection import get_connection
from app.agent.checkpoints import configure
from app.llm.answer_generator import AnswerGenerator
from app.llm.groq_client import GroqRateLimit
from tests.test_agent import FakeClient, source
from tests.test_grounded import response


class TemporaryStore(Store):
    def __init__(self, conn):
        super().__init__(conn)
        self.agent = postgres_workflow(conn, generator=AnswerGenerator(FakeClient()),
                                       search=lambda *args, **kwargs: [])

    @property
    def workflow(self):
        return self.agent

    def acquire(self):
        return nullcontext(self)

    def open(self):
        pass

    def close(self):
        pass


@unittest.skipUnless(os.getenv("RUN_API_DB") == "1", "Opt-in PostgreSQL API tests")
class ApiDatabaseTests(unittest.TestCase):
    def test_third_mfa_feedback_restored_and_escalated_once(self):
        with get_connection() as conn:
            configure(conn)
            for name in ("api_sessions", "api_requests", "support_tickets",
                         "checkpoints", "checkpoint_writes", "checkpoint_blobs"):
                conn.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE documents(document_id text, access_groups text[], department text)")
            conn.execute("CREATE TEMP TABLE chunks(chunk_id text, document_id text)")
            conn.execute("INSERT INTO pg_temp.documents VALUES ('DOC', ARRAY['employee'], 'hr')")
            conn.execute("INSERT INTO pg_temp.chunks VALUES ('a','DOC')")
            store = TemporaryStore(conn)
            fake = FakeClient()
            fake.ask = "What happens during MFA?"
            fake.answers = [response(), response(), response(
                answer="No verified fix.", status="insufficient_evidence", citations=[])]
            store.agent = postgres_workflow(conn, generator=AnswerGenerator(fake),
                                            search=lambda *args, **kwargs: [source()])
            with TestClient(create_app(store)) as api:
                token = api.post("/api/v1/sessions", json={"profile":"employee"}).json()["session_token"]
                headers = {"Authorization": "Bearer " + token}
                view = api.post("/api/v1/chat", headers=headers, json={
                    "question":"MFA authentication failed.", "request_id":str(uuid4())}).json()
                path = "/api/v1/chat/" + view["workflow_id"]
                for _ in range(2):
                    view = api.post(path+"/feedback", headers=headers, json=dict(
                        request_id=str(uuid4()), feedback_action_id=view["feedback_action_id"],
                        satisfied=False)).json()
                self.assertEqual(view["pending_action"], "clarification")
                self.assertEqual(view["rag_attempt_count"], 2)
                third = api.post(path+"/clarification", headers=headers, json=dict(
                    request_id=str(uuid4()), feedback_action_id=view["feedback_action_id"],
                    clarification="I need an MFA reset and backup codes.")).json()
                self.assertEqual(third["answer_status"], "insufficient_evidence")
                self.assertEqual(third["rag_attempt_count"], 3)
                self.assertNotEqual(third["feedback_action_id"], view["feedback_action_id"])
            with TestClient(create_app(TemporaryStore(conn))) as fresh:
                restored = fresh.get(path, headers=headers).json()
                self.assertEqual(restored["pending_action"], "feedback")
                self.assertEqual(restored["feedback_action_id"], third["feedback_action_id"])
                body = dict(request_id=str(uuid4()), feedback_action_id=third["feedback_action_id"],
                            satisfied=False)
                for _ in range(2):
                    reply = fresh.post(path+"/feedback", headers=headers, json=body)
                    self.assertEqual(reply.status_code, 200)
                    self.assertEqual(reply.json()["workflow_status"], "escalated")
                    self.assertEqual(reply.json()["rag_attempt_count"], 3)
                self.assertEqual(fresh.get(path, headers=headers).status_code, 200)
                self.assertEqual(len(fresh.get("/api/v1/tickets", headers=headers).json()), 1)

    def test_resume_rate_limited_feedback_after_restore(self):
        with get_connection() as conn:
            configure(conn)
            for name in ("api_sessions", "api_requests", "support_tickets",
                         "checkpoints", "checkpoint_writes", "checkpoint_blobs"):
                conn.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)")
            conn.execute("CREATE TEMP TABLE documents(document_id text, access_groups text[], department text)")
            conn.execute("CREATE TEMP TABLE chunks(chunk_id text, document_id text)")
            conn.execute("INSERT INTO documents VALUES ('DOC', ARRAY['employee'], 'hr')")
            conn.execute("INSERT INTO chunks VALUES ('a','DOC')")
            store = TemporaryStore(conn)
            fake = FakeClient()
            store.agent = postgres_workflow(conn, generator=AnswerGenerator(fake),
                                            search=lambda *args, **kwargs: [source()])
            with TestClient(create_app(store)) as api:
                token = api.post("/api/v1/sessions", json={"profile":"employee"}).json()["session_token"]
                headers = {"Authorization": "Bearer " + token}
                view = api.post("/api/v1/chat", headers=headers, json={
                    "question":"What is Okta?", "request_id":str(uuid4())}).json()
                url = "/api/v1/chat/" + view["workflow_id"] + "/feedback"
                body = dict(request_id=str(uuid4()), feedback_action_id=view["feedback_action_id"],
                            satisfied=False)
                fake.answers = [GroqRateLimit("limited")]
                self.assertEqual(api.post(url, headers=headers, json=body).status_code, 429)
            with TestClient(create_app(TemporaryStore(conn))) as fresh:
                for _ in range(2):
                    reply = fresh.post(url, headers=headers, json=body)
                    self.assertEqual(reply.status_code, 200)
                    self.assertEqual(reply.json()["rag_attempt_count"], 2)
                self.assertEqual(fresh.get("/api/v1/tickets", headers=headers).json(), [])

    def test_session_and_workflow_restore(self):
        with get_connection() as conn:
            configure(conn)
            for name in ("api_sessions", "api_requests", "support_tickets",
                         "checkpoints", "checkpoint_writes", "checkpoint_blobs"):
                conn.execute(f"CREATE TEMP TABLE {name} (LIKE public.{name} INCLUDING ALL)")
            with TestClient(create_app(TemporaryStore(conn))) as first:
                session = first.post("/api/v1/sessions", json={"profile":"finance"}).json()
                token = session["session_token"]
                stored = conn.execute("SELECT token_hash FROM pg_temp.api_sessions").fetchone()
                self.assertNotEqual(token, stored["token_hash"])
                headers = {"Authorization":"Bearer " + token}
                body = {"question":"Test expense", "request_id":str(uuid4())}
                result = first.post("/api/v1/chat", headers=headers, json=body)
                self.assertEqual(result.status_code, 200, result.text)
                view = result.json()

            # Discard the first app, workflow and saver. Only SQL state survives.
            with TestClient(create_app(TemporaryStore(conn))) as fresh:
                repeat = fresh.post("/api/v1/chat", headers=headers, json=body).json()
                self.assertEqual(repeat["workflow_id"], view["workflow_id"])
                path = "/api/v1/chat/" + view["workflow_id"]
                restored = fresh.get(path, headers=headers).json()
                self.assertEqual(restored["feedback_action_id"], view["feedback_action_id"])
                action = dict(request_id=str(uuid4()), feedback_action_id=view["feedback_action_id"])
                ticket = fresh.post(path+"/escalate", headers=headers, json=action)
                self.assertEqual(ticket.status_code, 200, ticket.text)
                listed = fresh.get("/api/v1/tickets", headers=headers).json()
                self.assertEqual(len(listed), 1)
                detail = fresh.get("/api/v1/tickets/" + ticket.json()["ticket_id"], headers=headers)
                self.assertEqual(detail.json(), listed[0])
                created = datetime.fromisoformat(listed[0].pop("created_at"))
                self.assertIsNotNone(created.utcoffset())
                self.assertEqual(listed, [ticket.json()])
                conn.execute("UPDATE pg_temp.api_sessions SET expires_at=now()")
                self.assertEqual(fresh.get(path, headers=headers).status_code, 401)
