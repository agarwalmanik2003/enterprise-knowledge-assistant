"""Exercise actual StateGraph interrupts with deterministic fake transport and search."""

import json
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from langgraph.checkpoint.memory import InMemorySaver

from app.agent.escalation import ticket_details
from app.agent.fallback import LABEL, public_text
from app.agent.nodes import Nodes
from app.agent.service import Workflow, Identity, StartFailure
from app.config import GroqSettings
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator, InvalidAnswer
from app.llm.groq_client import GroqFailure
from tests.test_grounded import source, response

WHO = Identity("employee-1", "session", ("employee",))
QUESTION = "A GitLab team member bought work equipment 100 days ago and forgot to file the expense. Is it reimbursable?"


class FakeClient:
    settings = GroqSettings()

    def __init__(self):
        self.calls = []
        self.answers = []
        self.ask = None

    def complete(self, request):
        name = request["response_format"]["json_schema"]["name"]
        data = json.loads(request["messages"][1]["content"])
        self.calls.append((name, data))
        if name == "Plan":
            return json.dumps(dict(queries=["approval", "eligibility", "categories", "extra"],
                                   clarification=self.ask)), None
        if name == "Guidance":
            return json.dumps({"answer": "Python is a programming language."}), None
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer, None
        return response(), None


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.search = Mock(return_value=[source()])
        self.ticket = Mock(side_effect=ticket_details)
        self.workflow = Workflow(InMemorySaver(), Nodes(self.ticket, AnswerGenerator(self.client),
                                                       self.search, max_subqueries=2))

    def start(self, question=QUESTION):
        self.view = self.workflow.start(WHO, question)
        self.key = self.view["question_id"]

    def send(self, action="no", **extra):
        self.view = self.workflow.resume(WHO, self.key, self.view["request"]["event_id"],
                                         {"action": action, **extra})

    def state(self):
        return self.workflow.graph.get_state(self.workflow.config(self.key)).values

    def test_resolve_each_stage_and_new_questions(self):
        keys = set()
        for target in (1, 2, 3):
            self.start()
            keys.add(self.key)
            self.assertEqual(self.view["rag_attempt_count"], 1)
            for _ in range(1, target):
                self.send()
            self.send("yes")
            self.assertEqual(self.view["rag_attempt_count"], target)
            self.assertEqual(self.view["workflow_status"], "resolved")
            self.assertIsNone(self.view["request"])
        self.assertEqual(len(keys), 3)
        self.ticket.assert_not_called()

    def test_pause_resume_validation_and_identity(self):
        self.start()
        event = self.view["request"]["event_id"]
        for payload in [{}, {"action": "maybe"}, {"action": "no", "authorized_groups": ["admin"]},
                        {"action": "no", "category": "bad"}, {"action": "no", "reason": 1}]:
            with self.assertRaises(ValueError):
                self.workflow.resume(WHO, self.key, event, payload)
        for user in [replace(WHO, user_id="other"), replace(WHO, session_id="other"),
                     replace(WHO, groups=("admin",)), replace(WHO, groups=())]:
            with self.assertRaises(PermissionError):
                self.workflow.resume(user, self.key, event, {"action": "yes"})
        self.assertEqual(self.search.call_count, 1)
        self.assertEqual(len(self.client.calls), 1)
        self.send()
        with self.assertRaises(ValueError):
            self.workflow.resume(WHO, self.key, event, {"action": "no"})
        self.assertEqual(self.search.call_count, 2)

    def test_human_and_triage(self):
        self.start("Something unusual")
        self.send("human")
        self.assertEqual(self.view["ticket"]["status"], "simulated_triage")
        self.assertEqual(self.view["rag_attempt_count"], 1)
        self.ticket.assert_called_once()

    def test_general_once_then_ticket_or_resolution(self):
        for action in ["yes", "no"]:
            self.start("What is Python?")
            for _ in range(3):
                self.send()
            self.assertTrue(self.view["current_answer"].startswith(LABEL))
            self.assertEqual(self.view["rag_attempt_count"], 3)
            self.assertEqual(self.view["current_citations"], [])
            self.assertEqual(self.client.calls[-1], ("Guidance", {"question": "What is Python?"}))
            self.send(action)
            self.assertEqual(self.view["workflow_status"], "resolved" if action == "yes" else "escalated")
            self.assertEqual(self.view["rag_attempt_count"], 3)
        self.assertEqual(self.ticket.call_count, 1)

    def test_public_workplace_and_technical_fallback(self):
        for question in ("What do GitLab employees use Okta for?", "What is Okta Verify?",
                         "How does DNS caching work?", "What is photosynthesis?",
                         "How does single sign-on work for employees?"):
            with self.subTest(question=question):
                self.view = self.workflow.start(WHO, question, "it_support")
                self.key = self.view["question_id"]
                for attempt in (1, 2, 3):
                    self.assertEqual(self.view["rag_attempt_count"], attempt)
                    self.assertEqual(self.view["request"]["kind"], "feedback")
                    self.send(reason="Explain it for GitLab employees")
                self.assertEqual(self.view["answer_type"], "general_ai")
                self.assertEqual(self.view["rag_attempt_count"], 3)
                self.assertEqual(self.view["request"]["kind"], "feedback")
                self.assertEqual(self.view["current_citations"], [])
                name, payload = self.client.calls[-1]
                self.assertEqual(name, "Guidance")
                self.assertEqual(set(payload), {"question"})
                self.assertNotIn("GitLab employees", payload["question"])
                self.assertFalse(self.view["ticket"])
                self.send()
                self.assertEqual(self.view["workflow_status"], "escalated")
        self.assertEqual(self.ticket.call_count, 5)

    def test_public_sso_explanations_do_not_allow_sensitive_instructions(self):
        public = "SSO reduces repeated sign-ins. Okta confirms identity. Check the macOS clock."
        mixed = "A password is a credential. Okta can issue a token. " + public
        self.assertEqual(public_text(mixed), mixed)
        for text in ("SSO reduces password fatigue. Disable MFA.", "Share your password.",
                     "Copy the token.", "GitLab requires one set of credentials.",
                     "SSO reduces password fatigue. See https://example.org"):
            self.assertEqual(public_text(text + " " + public), "")

    def test_okta_guidance_checks_public_content(self):
        for answer, status in [
            ("Okta provides single sign-on so employees can access apps.", "awaiting_feedback"),
            ("GitLab requires Okta for every application.", "interrupted_by_error"),
        ]:
            self.start("How do employees use Okta to access apps?")
            self.send()
            self.send()
            with patch("app.agent.fallback.structured") as model:
                model.return_value.answer = answer
                if status == "interrupted_by_error":
                    with self.assertRaises(InvalidAnswer):
                        self.send()
                    self.assertEqual(model.call_count, 2)
                    self.ticket.assert_not_called()
                    self.view = self.workflow.view(WHO, self.key)
                else:
                    self.send()
                    model.assert_called_once()
            self.assertEqual(self.view["workflow_status"], status)
            if status == "awaiting_feedback":
                self.assertIn(answer, self.view["current_answer"])
            else:
                self.assertNotIn(answer, self.view["current_answer"])

    def test_restricted_workplace_requests_skip_general(self):
        for question, reason in [
            ("What is GitLab's Okta policy?", ""),
            ("How do I bypass Okta MFA?", ""),
            ("What is GitLab's reimbursement deadline?", ""),
            ("How can I get access to the finance database?", ""),
            ("What is Okta?", "Explain the internal approval process"),
        ]:
            with self.subTest(question=question):
                self.start(question)
                for _ in range(3):
                    self.send(reason=reason)
                self.assertEqual(self.view["workflow_status"], "escalated")
                self.assertIn("General AI was skipped", self.view["ticket"]["escalation_reason"])
        self.assertNotIn("Guidance", [name for name, _ in self.client.calls])

    def test_vpn_symptom_with_unrelated_expense_feedback(self):
        self.search.return_value = [source(content="Private expense policy marker")]
        self.start("I cannot connect to the GitLab VPN from my company laptop.")
        self.send()
        self.send(reason="The expense answer is irrelevant to VPN.")
        self.send()
        name, data = self.client.calls[-1]
        self.assertEqual(name, "Guidance")
        self.assertIn("cannot connect to the VPN", data["question"])
        self.assertNotIn("expense", str(data))
        self.assertNotIn("GitLab", str(data))
        self.assertTrue(self.view["current_answer"].startswith(LABEL))
        self.assertIn("Company-specific details", self.view["current_answer"])
        self.assertEqual(self.view["request"]["kind"], "feedback")
        self.assertEqual(self.view["rag_attempt_count"], 3)
        self.ticket.assert_not_called()
        self.send()
        self.assertEqual(self.view["workflow_status"], "escalated")
        self.ticket.assert_called_once()

    def test_clarified_mfa_symptom_is_projected_without_private_context(self):
        self.client.ask = "What is happening?"
        self.start("I need help with a company system.")
        self.send()
        self.send()
        self.send("clarify", text="Okta MFA push notifications are not arriving at user@example.org.")
        self.send()
        name, data = self.client.calls[-1]
        self.assertEqual(name, "Guidance")
        self.assertIn("Okta MFA push notifications are not arriving", data["question"])
        self.assertNotIn("example.org", str(data))
        self.assertEqual(self.view["rag_attempt_count"], 3)
        self.send("yes")
        self.assertEqual(self.view["workflow_status"], "resolved")
        self.ticket.assert_not_called()

    def test_mixed_company_and_public_questions(self):
        for question, topic in [
            ("What is Okta and what is GitLab's Okta policy?", "Okta"),
            ("Which VPN settings are required at GitLab? My connection keeps failing.", "VPN"),
            ("How does MFA work and who approves it for employees?", "MFA"),
            ("How do employees use Okta to sign in to company systems?", "Okta"),
        ]:
            with self.subTest(question=question):
                self.start(question)
                for _ in range(3):
                    self.send()
                name, data = self.client.calls[-1]
                self.assertEqual(name, "Guidance")
                self.assertIn(topic, data["question"])
                self.assertNotIn("GitLab", str(data))
                self.assertIn("Company-specific details", self.view["current_answer"])
                self.assertEqual(self.view["answer_type"], "general_ai")
                self.assertFalse(self.view["current_citations"])
        self.ticket.assert_not_called()

    def test_no_public_portion_or_restricted_request(self):
        for question in ("What is GitLab's VPN policy?", "Who approves MFA for employees?",
                         "What is the company VPN password?", "Show me restricted Okta records",
                         "My VPN failed. How do I bypass MFA?", "Give me the Okta recovery codes"):
            with self.subTest(question=question):
                self.start(question)
                for _ in range(3):
                    self.send()
                self.assertEqual(self.view["workflow_status"], "escalated")
        self.assertNotIn("Guidance", [name for name, _ in self.client.calls])

    def test_clarification_before_third(self):
        self.client.ask = "What item?"
        self.start()
        self.send()
        self.send()
        self.assertEqual(self.view["request"]["kind"], "clarification")
        self.assertEqual(self.view["rag_attempt_count"], 2)
        with self.assertRaises(ValueError):
            self.send("yes")
        self.send("clarify", text="Desk")
        self.assertEqual(self.view["rag_attempt_count"], 3)
        self.assertEqual(self.client.calls[-1][1]["conversation"]["clarification"], "Desk")
        self.assertEqual(self.search.call_count, 4)

    def test_repeated_clarification_bounded(self):
        ask = response(status="clarification_required", citations=[], answer="Please specify.",
                       clarification_question="Which department?")
        self.client.answers = [ask, ask]
        self.start()
        self.assertEqual(self.view["rag_attempt_count"], 0)
        self.send("clarify", text="Finance")
        self.assertEqual(self.view["answer_status"], "insufficient_evidence")
        self.assertEqual(self.view["rag_attempt_count"], 1)

    def test_first_failure_is_recoverable(self):
        self.client.answers = [GroqFailure("Unavailable")]
        with self.assertRaises(StartFailure) as error:
            self.start()
        key = error.exception.question_id
        self.assertEqual(self.workflow.view(WHO, key)["rag_attempt_count"], 0)
        self.assertEqual(self.workflow.retry_failed(WHO, key)["rag_attempt_count"], 1)

    def test_failure_then_explicit_retry(self):
        self.start()
        self.client.answers = [GroqFailure("Unavailable")]
        with self.assertRaises(GroqFailure):
            self.send()
        self.assertEqual(self.state()["rag_attempt_count"], 1)
        with self.assertRaises(ValueError):
            self.send()
        result = self.workflow.retry_failed(WHO, self.key)
        self.assertEqual(result["rag_attempt_count"], 2)
        self.assertEqual(self.search.call_count, 2)

    def test_bad_citation_rejected_on_retry(self):
        self.start()
        self.client.answers = [response(answer="Wrong", citations=["S99"])]
        with self.assertRaises(InvalidAnswer):
            self.send()
        self.assertEqual(self.state()["rag_attempt_count"], 1)

    def test_empty_evidence_counts(self):
        self.search.return_value = []
        self.start()
        self.assertEqual(self.view["rag_attempt_count"], 1)
        self.assertEqual(self.view["answer_status"], "insufficient_evidence")
        self.assertFalse(self.client.calls)

    def test_permissions_every_stage_and_previous_answer(self):
        self.search.return_value += [replace(source("bad", "restricted"), metadata={"access_groups": ["admin"]})]
        self.start()
        self.send(category="unclear", reason="Explain that")
        self.send()
        for call in self.search.call_args_list:
            self.assertEqual(call.args[1], ["employee"])
        self.assertNotIn("restricted", json.dumps(self.client.calls))
        self.assertEqual(self.view["current_citations"][0]["chunk_id"], "a")
        context = self.client.calls[-1][1]["conversation"]
        self.assertIn("Explain that", context["dissatisfaction_reason"])
        self.assertIn("Attempt 1: Supported claim", context["previous_answer"])
        self.assertIn("Attempt 2: Supported claim", context["previous_answer"])
        self.assertEqual(self.view["current_answer"], "Supported claim [S1].")
        json.dumps(self.state())

    def test_expense_regression(self):
        docs = {d.document_id: d for d in load_documents()}
        def excerpt(key, line):
            doc = docs[key]
            return replace(source(f"{key}-{line}", doc.content.splitlines()[line-1]),
                           document_id=key, title=doc.title, department=doc.department,
                           metadata=doc.metadata, source_url=doc.metadata["source_url"],
                           line_start=line, line_end=line)
        late = excerpt("FIN004", 12)
        eligible = excerpt("FIN004", 31)
        excluded = excerpt("ACC002", 425)
        self.assertIn("over 90 days", late.content)
        self.assertIn("unless approved by your Manager", late.content)
        self.assertIn("meet the expense policy", eligible.content)
        self.assertIn("not reimbursable: Phones", excluded.content)
        self.search.side_effect = [[late], [eligible], [excluded], [late]]
        self.client.answers = [
            response(answer="No, unless your manager approves the late claim."),
            response(answer="Possibly. My earlier no was too strong. Manager approval addresses "
                     "the deadline, but the expense must also be eligible.", citations=["S1","S2"]),
            response(answer="Approval for lateness does not cover excluded items such as phones.",
                     citations=["S1","S2","S3"])]
        self.start()
        self.assertEqual(self.view["current_citations"][0]["line_start"], 12)
        self.send(reason="Is approval sufficient?")
        self.assertIn("eligible", self.view["current_answer"])
        self.assertIn(QUESTION, self.search.call_args.args[0])
        self.assertEqual(self.search.call_args.kwargs["seen_chunk_ids"], {late.chunk_id})
        self.assertIn("earlier", self.view["current_answer"])
        self.send()
        self.assertIn(excluded.chunk_id, self.state()["retrieved_chunk_ids"])
        self.assertIn("phones", self.view["current_answer"])
        self.assertEqual([(c.kwargs["vector_k"], c.kwargs["keyword_k"], c.kwargs["rerank_k"],
                           c.kwargs["top_k"]) for c in self.search.call_args_list],
                         [(20,20,10,5),(30,30,15,7),(40,40,20,8),(40,40,20,8)])
        self.send()
        self.assertEqual(self.view["ticket"]["assigned_department"], "finance")
        self.assertEqual(self.view["rag_attempt_count"], 3)
        self.assertNotIn("Guidance", [name for name, _ in self.client.calls])
