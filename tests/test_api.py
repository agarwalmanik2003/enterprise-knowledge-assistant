"""Offline HTTP tests with the real graph and fake storage, retrieval and Groq."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from threading import Lock
from unittest.mock import Mock, patch
from uuid import uuid4

import groq
import httpx
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.escalation import ticket_details
from app.agent.nodes import Nodes
from app.agent.service import Workflow
from app.api.dependencies import PendingRequest
from app.api.main import create_app
from app.config import ApiSettings, GroqSettings
from app.llm.answer_generator import AnswerGenerator
from app.llm.groq_client import GroqClient, GroqFailure, GroqRateLimit
from tests.test_agent import FakeClient, source
from tests.test_grounded import response

BASE = "/api/v1"


class Memory:
    def __init__(self):
        self.sessions = {}
        self.requests = {}
        self.saved = {}
        self.lock = Lock()
        self.client = FakeClient()
        self.search = Mock(return_value=[source()])
        self.workflow = Workflow(InMemorySaver(), Nodes(self.save, AnswerGenerator(self.client),
                                                       self.search))

    def open(self):
        pass

    def close(self):
        pass

    def acquire(self):
        return nullcontext(self)

    def health(self):
        return True, True

    def create(self, session_id, digest, profile):
        self.sessions[digest] = dict(session_id=session_id, profile=profile)

    def lookup(self, digest):
        return self.sessions.get(digest)

    def claim(self, session, key, fingerprint):
        with self.lock:
            if (session, key) not in self.requests:
                self.requests[session, key] = [fingerprint, None]
                return None
            saved, workflow = self.requests[session, key]
            if saved != fingerprint:
                raise HTTPException(409, "Conflict")
            if not workflow:
                raise PendingRequest()
            return workflow

    def finish(self, session, key, workflow):
        with self.lock:
            self.requests[session, key][1] = workflow

    def save(self, state):
        return self.saved.setdefault(state["question_id"], ticket_details(state))

    def tickets(self, who, ticket_id=None):
        return [dict(t, created_at=datetime(2026, 1, 5, 12, 30, tzinfo=timezone.utc))
                for t in self.saved.values() if t["session_id"] == who.session_id
                and t["user_id"] == who.user_id
                and (not ticket_id or t["ticket_id"] == ticket_id)]


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.store = Memory()
        self.client = self.enterContext(TestClient(create_app(self.store)))
        self.headers = self.login()

    def login(self, profile="employee"):
        result = self.client.post(BASE + "/sessions", json={"profile": profile})
        self.assertEqual(result.status_code, 201)
        self.assertTrue(result.json()["demo"])
        token = result.json()["session_token"]
        self.assertNotIn(token, self.store.sessions)
        return {"Authorization": "Bearer " + token}

    def start(self, question="What is Python?"):
        self.body = {"question": question, "request_id": str(uuid4())}
        result = self.client.post(BASE + "/chat", headers=self.headers, json=self.body)
        self.assertEqual(result.status_code, 200, result.text)
        self.view = result.json()
        self.url = BASE + "/chat/" + self.view["workflow_id"]

    def action(self, name="feedback", **values):
        body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                    **values)
        result = self.client.post(self.url + "/" + name, headers=self.headers, json=body)
        self.assertEqual(result.status_code, 200, result.text)
        self.view = result.json()

    def test_health_docs_and_cors(self):
        with patch("app.api.routes.health.load_groq_settings", return_value=GroqSettings(api_key="marker")):
            result = self.client.get("/health")
            self.assertEqual(result.json()["status"], "ok")
            self.assertNotIn("marker", result.text)
        self.assertEqual(self.client.get("/docs").status_code, 200)
        self.assertEqual(len(self.client.get("/openapi.json").json()["paths"]), 9)
        for origin, allowed in [("http://localhost:8501", True), ("https://example.org", False)]:
            res = self.client.get("/health", headers={"Origin": origin})
            self.assertEqual("access-control-allow-origin" in res.headers, allowed)
        self.assertFalse(self.store.client.calls)

    def test_profiles_and_validation(self):
        for profile in ["engineering", "finance", "hr", "it_support", "accounts"]:
            self.login(profile)
        for body in [{"profile":"admin"}, {"profile":"employee", "groups":["admin"]}]:
            self.assertEqual(self.client.post(BASE+"/sessions", json=body).status_code, 422)
        for body in [{"question":"  "}, {"question":"x"*2001},
                     {"question":"valid", "authorized_groups":["admin"]}]:
            result = self.client.post(BASE+"/chat", headers=self.headers,
                                      json={**body, "request_id":str(uuid4())})
            self.assertEqual(result.status_code, 422)
        self.assertFalse(self.store.client.calls)

    def test_authentication(self):
        for headers in [{}, {"Authorization":"Bearer unknown"}]:
            self.assertEqual(self.client.get(BASE+"/tickets", headers=headers).status_code, 401)

    def test_chat_restore_accept(self):
        self.start()
        self.assertEqual(self.view["pending_action"], "feedback")
        self.assertEqual(self.view["citations"][0]["line_start"], 10)
        self.assertEqual(self.view["citations"][0]["source_id"], "S1")
        self.assertEqual(self.view["rag_attempt_count"], 1)
        self.assertEqual(self.store.search.call_args.args[1], ["employee"])
        self.action(satisfied=True)
        restored = self.client.get(self.url, headers=self.headers).json()
        self.assertEqual(restored["workflow_status"], "resolved")
        self.assertEqual(restored["history"][0]["text"], self.body["question"])
        self.assertIsNone(restored["pending_action"])
        self.assertNotIn("evidence", restored)
        self.assertNotIn("authorized_groups", restored)

    def test_negative_feedback_and_fallback(self):
        self.start()
        for number in (2, 3, 3):
            self.action(satisfied=False, reason="more detail")
            self.assertEqual(self.view["rag_attempt_count"], number)
        self.assertEqual(self.view["answer_type"], "general_ai")
        self.action(satisfied=False)
        self.assertEqual(self.view["workflow_status"], "escalated")
        self.assertTrue(self.view["ticket"]["simulated"])

    def test_clarification(self):
        self.store.client.answers = [response(answer="Which?", status="clarification_required",
                                              clarification_question="Which item?", citations=[])]
        self.start()
        self.assertEqual(self.view["rag_attempt_count"], 0)
        self.assertEqual(self.view["pending_action"], "clarification")
        self.assertEqual(self.view["clarification_question"], "Which item?")
        bad = self.client.post(self.url+"/feedback", headers=self.headers,
            json=dict(satisfied=True, feedback_action_id=self.view["feedback_action_id"],
                      request_id=str(uuid4())))
        self.assertEqual(bad.status_code, 400)
        self.action("clarification", clarification="a chair")
        self.assertEqual(self.view["rag_attempt_count"], 1)
        self.assertEqual(self.view["history"][2]["text"], "a chair")

    def test_isolation_and_ticket_retry(self):
        other = self.login()
        self.start("Expense question")
        self.assertEqual(self.client.get(self.url, headers=other).status_code, 404)
        body = dict(feedback_action_id=self.view["feedback_action_id"], request_id=str(uuid4()))
        url = self.url + "/escalate"
        self.assertEqual(self.client.post(url, headers=other, json=body).status_code, 404)
        ticket = self.client.post(url, headers=self.headers, json=body).json()
        self.assertEqual(ticket["assigned_department"], "finance")
        self.assertEqual(self.client.post(url, headers=self.headers, json=body).json(), ticket)
        tickets = BASE+"/tickets"
        self.assertNotIn("created_at", ticket)
        listed = self.client.get(tickets, headers=self.headers).json()
        self.assertEqual(listed, [dict(ticket, created_at="2026-01-05T12:30:00Z")])
        self.assertEqual(self.client.get(tickets, headers=other).json(), [])
        detail = tickets + "/" + ticket["ticket_id"]
        self.assertEqual(self.client.get(detail, headers=self.headers).json(), listed[0])
        self.assertEqual(self.client.get(detail, headers=other).status_code, 404)

    def test_duplicate_concurrent_and_stale(self):
        self.start()
        replay = self.client.post(BASE+"/chat", headers=self.headers, json=self.body)
        self.assertEqual(replay.json()["workflow_id"], self.view["workflow_id"])
        changed = {**self.body, "question":"other"}
        self.assertEqual(self.client.post(BASE+"/chat", headers=self.headers, json=changed).status_code, 409)
        body = dict(feedback_action_id=self.view["feedback_action_id"], request_id=str(uuid4()),
                    satisfied=False)
        def submit(payload):
            return self.client.post(self.url+"/feedback", headers=self.headers, json=payload)
        for invalid in [{"satisfied":"no"}, {"groups":["admin"]}]:
            self.assertEqual(submit({**body, **invalid}).status_code, 422)
        with ThreadPoolExecutor(2) as pool:
            codes = [r.status_code for r in pool.map(submit, [body, body])]
        self.assertIn(200, codes)
        self.assertTrue(set(codes) <= {200,409})
        self.assertEqual(submit(body).json()["rag_attempt_count"], 2)
        self.assertEqual(submit({**body, "request_id":str(uuid4())}).status_code, 409)
        self.assertEqual(self.store.search.call_count, 2)

    def test_rejected_rewrite_still_runs_corrective_search_once(self):
        self.start("Which expenses qualify?")
        self.store.search.return_value = [source("new", "Policy evidence")]
        planner = GroqClient(GroqSettings())
        planner.sdk = Mock()
        request = httpx.Request("POST", "https://example.org")
        create = planner.sdk.chat.completions.create
        create.side_effect = groq.APIStatusError(
            "private-marker", response=httpx.Response(400, request=request), body=None)
        body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                    satisfied=False)
        original_complete = self.store.client.complete

        def complete(request):
            if request["response_format"]["json_schema"]["name"] == "Plan":
                return planner.complete(request)
            return original_complete(request)

        with patch.object(self.store.client, "complete", side_effect=complete), self.assertLogs(
                "app.agent.query_rewriter", level="WARNING") as logs:
            url = self.url + "/feedback"
            result = self.client.post(url, headers=self.headers, json=body)
            self.assertEqual(result.status_code, 200)
            replay = self.client.post(url, headers=self.headers, json=body)
        create.assert_called_once()
        self.assertNotIn("private-marker", str(logs.output))
        self.assertEqual(self.store.search.call_args.args[0], self.body["question"])
        self.assertEqual(self.store.search.call_args.kwargs["top_k"], 7)
        self.assertNotIn("private-marker", result.text)
        for reply in (result, replay):
            view = reply.json()
            self.assertEqual(view["rag_attempt_count"], 2)
            self.assertEqual(view["answer_type"], "knowledge_base")
            self.assertEqual(view["citations"][0]["chunk_id"], "new")
            self.assertEqual(view["workflow_status"], "awaiting_feedback")
        self.assertEqual(self.store.search.call_count, 2)
        self.assertEqual(self.store.search.call_args.kwargs["seen_chunk_ids"], {"a"})
        data = self.store.client.calls[-1][1]
        self.assertIn(self.view["answer"], data["conversation"]["previous_answer"])
        self.assertEqual(data["sources"][0]["content"], "Policy evidence")
        self.assertFalse(self.store.saved)

    def test_sso_fallback_rejects_bad_candidate_before_feedback_and_ticket(self):
        self.start("What are the benefits of single sign-on (SSO), how does it work with Okta, "
                   "and how can I troubleshoot repeated authentication failures on macOS?")
        for n in (1, 2):
            self.assertEqual(self.view["rag_attempt_count"], n)
            self.action(satisfied=False)
        self.assertEqual(self.view["rag_attempt_count"], 3)
        previous = self.view["feedback_action_id"]
        with patch.object(self.store.client, "complete", side_effect=[
            ('{"answer":"GitLab requires Okta."}', None),
            ('{"answer":"SSO reduces sign-ins. Okta verifies identity. Check the macOS clock."}', None)
        ]) as complete:
            self.action(satisfied=False)
            self.assertEqual(complete.call_count, 2)
            for call in complete.call_args_list:
                prompt = call.args[0]["messages"][1]["content"]
                for term in ("benefits", "SSO", "Okta", "macOS", "repeated authentication failures"):
                    self.assertIn(term, prompt)
                self.assertNotIn("GitLab", prompt)
        self.assertIn("General AI guidance", self.view["answer"])
        self.assertIn("macOS clock", self.view["answer"])
        self.assertEqual(self.view["answer_type"], "general_ai")
        self.assertEqual(self.view["rag_attempt_count"], 3)
        self.assertTrue(self.view["feedback_action_id"])
        self.assertNotEqual(previous, self.view["feedback_action_id"])
        self.assertFalse(self.store.saved)
        self.action(satisfied=False)
        self.assertEqual(self.view["workflow_status"], "escalated")
        self.assertEqual(len(self.store.saved), 1)

    def test_fallback_errors_do_not_escalate(self):
        for replies, code in [([GroqRateLimit("limited")], 429), ([GroqFailure("down")], 503),
                              ([("{}", None)], 502), ([('{"answer":""}', None)] * 2, 502)]:
            with self.subTest(code=code):
                self.start("What are the benefits of SSO?")
                self.action(satisfied=False)
                self.action(satisfied=False)
                body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                            satisfied=False)
                with patch.object(self.store.client, "complete", side_effect=replies) as complete:
                    result = self.client.post(self.url + "/feedback", headers=self.headers, json=body)
                    self.assertEqual(result.status_code, code)
                    self.assertEqual(complete.call_count, len(replies))
                self.assertFalse(self.store.saved)
                retry = self.client.post(self.url + "/feedback", headers=self.headers, json=body)
                self.assertEqual(retry.json()["answer_type"], "general_ai")
                self.assertEqual(retry.json()["rag_attempt_count"], 3)

    def test_restore_pending_third_feedback_after_checkpoint_interruption(self):
        self.store.client.ask = "What happens during MFA?"
        self.store.client.answers = [response(), response(), response(
            status="insufficient_evidence", answer="No verified fix.", citations=[])]
        self.start("MFA is failing.")
        self.action(satisfied=False)
        self.action(satisfied=False)
        self.action("clarification", clarification="No push notifications.")
        self.assertEqual(self.view["rag_attempt_count"], 3)
        body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                    satisfied=False)
        url = self.url + "/feedback"
        saver = self.store.workflow.graph.checkpointer
        # Persist the feedback task writes but lose the following full checkpoint.
        with patch.object(saver, "put", side_effect=RuntimeError("checkpoint interrupted")):
            failed = self.client.post(url, headers=self.headers, json=body)
        self.assertEqual(failed.status_code, 503)
        restored = self.client.get(self.url, headers=self.headers)
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(restored.json()["workflow_status"], "failed")
        self.assertIsNone(restored.json()["feedback_action_id"])
        stale = self.client.post(url, headers=self.headers, json={**body, "request_id":str(uuid4())})
        self.assertEqual(stale.status_code, 409)
        for _ in range(2):
            result = self.client.post(url, headers=self.headers, json=body)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["answer_type"], "general_ai")
            self.assertEqual(result.json()["rag_attempt_count"], 3)
        self.assertEqual(sum(n == "Guidance" for n, _ in self.store.client.calls), 1)

    def test_rate_limited_feedback_resumes_only_failed_generation(self):
        self.start()
        self.store.client.answers = [GroqRateLimit("private-marker"), response(answer="Second answer")]
        body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                    satisfied=False, reason="More detail")
        url = self.url + "/feedback"
        failed = self.client.post(url, headers=self.headers, json=body)
        self.assertEqual(failed.status_code, 429)
        self.assertNotIn("private-marker", failed.text)
        status = self.client.get(self.url, headers=self.headers).json()
        self.assertEqual(status["rag_attempt_count"], 1)
        for changed in (dict(reason="Changed"), dict(request_id=str(uuid4()))):
            self.assertEqual(self.client.post(url, headers=self.headers,
                                              json={**body, **changed}).status_code, 409)
        for _ in range(2):
            result = self.client.post(url, headers=self.headers, json=body)
            self.assertEqual(result.status_code, 200)
            view = result.json()
            self.assertEqual(view["rag_attempt_count"], 2)
            self.assertEqual(view["answer"], "Second answer")
            self.assertEqual(sum(m["role"] == "user" for m in view["history"]), 2)
        self.assertEqual(self.store.search.call_count, 2)
        self.assertEqual([name for name, _ in self.store.client.calls].count("Plan"), 1)
        self.assertFalse(self.store.saved)

    def test_failed_corrective_generation_cannot_replay_feedback(self):
        self.start()
        self.store.client.answers = [GroqFailure("private-marker")]
        body = dict(request_id=str(uuid4()), feedback_action_id=self.view["feedback_action_id"],
                    satisfied=False, reason="Explain eligibility")
        for status in (503, 409):
            result = self.client.post(self.url + "/feedback", headers=self.headers, json=body)
            self.assertEqual(result.status_code, status)
            self.assertNotIn("private-marker", result.text)
        view = self.client.get(self.url, headers=self.headers).json()
        self.assertEqual(view["workflow_status"], "failed")
        self.assertEqual(view["rag_attempt_count"], 1)
        self.assertEqual(self.store.search.call_count, 2)
        self.assertFalse(self.store.saved)

    def test_groq_json_rejection_recovery(self):
        def rejection(code, candidate=True):
            payload = {"code": code, "message": "private-marker"}
            if candidate:
                payload["failed_generation"] = "private-marker"
            return groq.BadRequestError("private-marker", body=payload,
                response=httpx.Response(400, request=httpx.Request("POST", "https://example.org")))

        def completion(labels):
            return Mock(usage=None, choices=[Mock(finish_reason="stop", message=Mock(
                content=response(answer="Supported.", citations=labels)))])

        cases = [(True, completion(["S1"]), 200), (True, completion(["S99"]), 502),
                 (True, rejection("json_validate_failed"), 502),
                 (False, completion(["S1"]), 200), (False, completion(["S99"]), 502),
                 (False, rejection("json_validate_failed", False), 502)]
        for candidate, second, status in cases:
            client = GroqClient(GroqSettings())
            client.sdk = Mock()
            create = client.sdk.chat.completions.create
            create.side_effect = [rejection("json_validate_failed", candidate), second]
            self.store.workflow = Workflow(InMemorySaver(), Nodes(
                self.store.save, AnswerGenerator(client), self.store.search))
            body = dict(request_id=str(uuid4()), question="What is Okta?")
            with self.assertLogs("app.llm", level="WARNING") as logs:
                result = self.client.post(BASE+"/chat", headers=self.headers, json=body)
            self.assertEqual(result.status_code, status)
            self.assertIn(f"candidate_present={candidate}", logs.output[0])
            self.assertEqual(create.call_count, 2)
            first, retry = [call.kwargs for call in create.call_args_list]
            self.assertTrue(first["response_format"]["json_schema"]["strict"])
            self.assertEqual(retry["response_format"], {"type":"json_object"})
            self.assertEqual(first["messages"][1], retry["messages"][1])
            self.assertNotEqual(first["messages"][0], retry["messages"][0])
            self.assertNotIn("private-marker", str(logs.output) + result.text + str(retry))
            view = self.client.get(BASE+"/chat/"+result.json()["workflow_id"], headers=self.headers)
            self.assertEqual(view.json()["rag_attempt_count"], 1 if status == 200 else 0)
        self.assertEqual(self.store.search.call_count, len(cases))

    def test_explicit_retry_checks_identity_fingerprint_and_completed_action(self):
        self.store.client.answers = [GroqRateLimit("limited"), response()]
        body = dict(request_id=str(uuid4()), question="What is Okta?")
        url = BASE + "/chat"
        failed = self.client.post(url, json=body, headers=self.headers)
        self.assertEqual(failed.status_code, 429)
        key = failed.json()["workflow_id"]
        headers = {**self.headers, "X-Retry-Failed":"1"}
        self.assertEqual(self.client.get(url+"/"+key, headers=self.login()).status_code, 404)
        changed = {**body, "question":"Changed"}
        self.assertEqual(self.client.post(url, json=changed, headers=headers).status_code, 409)
        for _ in range(2):
            replay = self.client.post(url, json=body, headers=headers)
            self.assertEqual(replay.status_code, 200)
            self.assertEqual(replay.json()["workflow_id"], key)
            self.assertEqual(replay.json()["rag_attempt_count"], 1)
        self.assertEqual(len(self.store.client.calls), 2)
        self.store.search.assert_called_once()

    def test_reference_format_retry_stays_on_first_attempt(self):
        self.store.client.retries = 2
        self.store.client.answers = [response(answer="See https://private.example"),
                                     response(answer="Verified answer.")]
        self.start()
        self.assertEqual(self.view["rag_attempt_count"], 1)
        self.assertEqual(self.view["answer"], "Verified answer.")
        self.assertEqual(self.view["citations"][0]["chunk_id"], "a")
        self.assertEqual(self.store.search.call_count, 1)
        self.assertEqual(len(self.store.client.calls), 2)
        self.assertEqual(*self.store.client.calls)

    def test_repeated_invalid_references_fail_closed(self):
        self.store.client.retries = 2
        self.store.client.answers = [response(answer="private-marker [S1, S2]")] * 2
        result = self.client.post(BASE+"/chat", headers=self.headers,
                                  json=dict(request_id=str(uuid4()), question="hello"))
        self.assertEqual(result.status_code, 502)
        self.assertNotIn("private-marker", result.text)
        self.assertEqual(len(self.store.client.calls), 2)
        view = self.client.get(BASE+"/chat/"+result.json()["workflow_id"], headers=self.headers).json()
        self.assertEqual(view["rag_attempt_count"], 0)
        self.assertIsNone(view["answer"])

    def test_failure_sanitized_and_no_retry(self):
        for exc, status in [(GroqFailure("secret-marker"),503),(GroqRateLimit("secret-marker"),429)]:
            self.store.client.answers = [exc]
            body = dict(request_id=str(uuid4()), question="hello")
            result = self.client.post(BASE+"/chat", headers=self.headers, json=body)
            self.assertEqual(result.status_code, status)
            self.assertNotIn("secret-marker", result.text)
            url = BASE+"/chat/"+result.json()["workflow_id"]
            failed = self.client.get(url, headers=self.headers).json()
            self.assertEqual(failed["workflow_status"], "failed")
            self.assertEqual(failed["rag_attempt_count"], 0)
            self.assertEqual(self.client.post(BASE+"/chat", headers=self.headers, json=body).status_code,409)

    def test_local_limits(self):
        with TestClient(create_app(self.store, ApiSettings(question_limit=3))) as client:
            result = client.post(BASE+"/chat", headers=self.headers,
                                 json=dict(question="long", request_id=str(uuid4())))
            self.assertEqual(result.status_code, 422)
