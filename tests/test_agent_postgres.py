"""Real PostgreSQL saver and ticket SQL on isolated temporary tables only."""

import os
import unittest

from app.agent.checkpoints import configure, setup
from app.agent.escalation import save_ticket
from app.agent.service import postgres_workflow
from app.database.connection import get_connection
from app.llm.answer_generator import AnswerGenerator
from tests.test_agent import WHO, FakeClient, source


@unittest.skipUnless(os.environ.get("RUN_AGENT_DB") == "1", "Opt-in agent PostgreSQL tests")
class PostgresWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.conn = self.enterContext(get_connection())
        configure(self.conn)
        for table in ("checkpoint_migrations", "checkpoints", "checkpoint_blobs",
                      "checkpoint_writes", "support_tickets"):
            self.conn.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)")
        self.conn.execute("INSERT INTO pg_temp.checkpoint_migrations SELECT * FROM public.checkpoint_migrations")
        setup(self.conn)
        self.client = FakeClient()

    def workflow(self):
        return postgres_workflow(self.conn, generator=AnswerGenerator(self.client),
                                 search=lambda *args, **kwargs: [])

    def test_reopen_and_deduplicate_ticket(self):
        view = self.workflow().start(WHO, "Payroll question")
        key = view["question_id"]
        event = view["request"]["event_id"]
        fresh = self.workflow()
        self.assertEqual(fresh.view(WHO, key), view)
        final = fresh.resume(WHO, key, event, {"action": "human"})
        self.assertEqual(final["ticket"]["assigned_department"], "accounts")
        with self.assertRaises(ValueError):
            self.workflow().resume(WHO, key, event, {"action": "no"})
        state = fresh.graph.get_state(fresh.config(key)).values
        self.assertEqual(save_ticket(self.conn, state)["ticket_id"], final["ticket_id"])
        count = self.conn.execute("SELECT count(*) AS n FROM pg_temp.support_tickets").fetchone()
        self.assertEqual(count["n"], 1)
        self.assertEqual(self.workflow().view(WHO, key), final)
        self.assertFalse(self.client.calls)


    def test_parent_permission_revoked_before_resume(self):
        self.conn.execute("CREATE TEMP TABLE documents(document_id text, access_groups text[], department text)")
        self.conn.execute("CREATE TEMP TABLE chunks(chunk_id text, document_id text)")
        self.conn.execute("INSERT INTO pg_temp.documents VALUES ('DOC', ARRAY['employee'], 'hr')")
        self.conn.execute("INSERT INTO pg_temp.chunks VALUES ('a', 'DOC')")
        service = postgres_workflow(self.conn, generator=AnswerGenerator(self.client),
                                    search=lambda *a, **kw: [source()])
        view = service.start(WHO, "Policy question")
        self.conn.execute("UPDATE pg_temp.documents SET access_groups=ARRAY['admin']")
        with self.assertRaises(PermissionError):
            service.resume(WHO, view["question_id"], view["request"]["event_id"], {"action":"no"})
        self.assertEqual(len(self.client.calls), 1)
