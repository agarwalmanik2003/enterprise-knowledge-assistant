"""Drive the Streamlit app through FastAPI and the real graph, with no external services."""

import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import requests
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from app.api.main import create_app
from app.llm.groq_client import GroqOutputRejected, GroqRateLimit
from tests.test_api import Memory
from tests.test_grounded import response


class FrontendFlow(unittest.TestCase):
    def setUp(self):
        self.store = Memory()
        self.http = self.enterContext(TestClient(create_app(self.store)))

        def bridge(method, url, **kwargs):
            return self.http.request(method, urlsplit(url).path, headers=kwargs["headers"],
                                     json=kwargs["json"])

        self.transport = self.enterContext(patch("frontend.api_client.requests.request", side_effect=bridge))
        self.app = AppTest.from_file("../frontend/app.py")

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.assertFalse(self.app.exception)

    def test_chat_to_ticket(self):
        self.store.client.answers = [response(answer="**Evidence**")]
        app = self.app.run()
        self.assertEqual(len(self.store.sessions), 1)
        app.chat_input[0].set_value("What do employees use Okta for?").run()
        self.assertTrue(any(m.value == "**Evidence**" for m in app.markdown))
        self.assertTrue(any("Lines 10–12" in t.value for t in app.text))
        self.assertTrue(app.expander)
        for n in (1, 2, 3):
            self.assertTrue(any(f"{n}/3" in c.value for c in app.caption))
            self.click("No")
        self.assertIn("General AI guidance", app.warning[0].value)
        explanation = ("The knowledge base attempts did not resolve your question. "
                       "Here is general AI guidance that is not verified against company documentation.")
        self.assertTrue(any(explanation in m.value for m in app.markdown))
        self.assertFalse(self.store.saved)
        self.click("No")
        self.assertIn("Simulated support", app.subheader[0].value)
        self.assertEqual(len(self.store.saved), 1)
        self.click("New conversation")
        self.assertFalse(app.chat_message)
        self.assertEqual(len(self.store.sessions), 1)
        app.radio[0].set_value("My Tickets").run()
        self.assertEqual(app.code[0].value, next(iter(self.store.saved.values()))["ticket_id"])

    def test_vpn_mixed_request_waits_for_general_feedback(self):
        app = self.app.run()
        app.chat_input[0].set_value("GitLab VPN keeps disconnecting. Which settings are required?").run()
        self.click("No")
        self.click("No")
        with patch("app.agent.fallback.structured") as model:
            model.return_value.answer = "Check whether the network is stable."
            self.click("No")
        self.assertTrue(any("General AI guidance" in w.value for w in app.warning))
        self.assertTrue(any("network is stable" in m.value and "Company-specific details" in m.value
                            for m in app.markdown))
        self.assertTrue(any("3/3" in c.value for c in app.caption))
        self.assertFalse(self.store.saved)
        self.click("Yes")
        self.assertTrue(app.success)
        self.assertFalse(self.store.saved)

    def test_policy_skip_explained(self):
        app = self.app.run()
        app.chat_input[0].set_value("What is GitLab's Okta policy?").run()
        for _ in range(3):
            self.click("No")
        self.assertTrue(any("General AI was skipped" in msg.value for msg in app.info))
        self.assertEqual(len(self.store.saved), 1)

    def test_clarify_and_accept(self):
        self.store.client.answers = [response(answer="More detail needed.", citations=[],
              status="clarification_required", clarification_question="Which item?")]
        app = self.app.run()
        app.chat_input[0].set_value("Expense?").run()
        self.assertTrue(any(x.value == "Which item?" for x in app.markdown))
        app.text_input[0].set_value("desk")
        self.click("Send clarification")
        self.assertTrue(any("1/3" in c.value for c in app.caption))
        self.click("Yes")
        self.assertTrue(app.success)

    def test_third_insufficient_answer_after_mfa_clarification(self):
        self.store.client.ask = "Which MFA symptom do you see?"
        self.store.client.answers = [response(), response(), response(
            status="insufficient_evidence", answer="Insufficient evidence.", citations=[])]
        app = self.app.run()
        app.chat_input[0].set_value("My MFA authentication is failing.").run()
        self.click("No")
        self.click("No")
        before = app.session_state["view"]
        self.assertEqual(before["pending_action"], "clarification")
        self.assertEqual(before["rag_attempt_count"], 2)
        app.text_input[0].set_value("Okta push notifications are not arriving.")
        self.click("Send clarification")
        third = app.session_state["view"]
        self.assertEqual(third["answer_status"], "insufficient_evidence")
        self.assertEqual(third["rag_attempt_count"], 3)
        self.assertEqual(third["pending_action"], "feedback")
        self.assertTrue(third["feedback_action_id"])
        self.assertNotEqual(before["feedback_action_id"], third["feedback_action_id"])
        self.assertIsNone(app.session_state["pending"])
        self.click("Refresh")
        self.assertEqual(app.session_state["view"]["feedback_action_id"], third["feedback_action_id"])
        self.click("No")
        self.click("Refresh")
        general = app.session_state["view"]
        self.assertEqual(general["answer_type"], "general_ai")
        self.assertEqual(general["rag_attempt_count"], 3)
        self.assertNotEqual(general["feedback_action_id"], third["feedback_action_id"])
        self.assertEqual(general["pending_action"], "feedback")
        self.assertFalse(self.store.saved)
        self.click("No")
        self.assertEqual(len(self.store.saved), 1)

    def test_retry_after_limited_feedback(self):
        app = self.app.run()
        app.chat_input[0].set_value("What is Okta?").run()
        self.store.client.answers = [GroqRateLimit("limited"), response(answer="Second answer")]
        self.click("No")
        self.assertTrue(any("feedback was saved" in w.value for w in app.warning))
        self.click("Retry same request")
        self.assertTrue(any("2/3" in c.value for c in app.caption))
        self.assertEqual(self.store.search.call_count, 2)

    def test_first_answer_retry_keeps_workflow_and_request(self):
        for error in (GroqOutputRejected("invalid"), GroqRateLimit("limited")):
            self.store.client.answers = [error, response(answer="**Recovered**")]
            app = self.app.run()
            app.chat_input[0].set_value("What is Okta?").run()
            op = app.session_state["retry_answer"]
            key = next(row[1] for (_, request), row in self.store.requests.items()
                       if request == op.body["request_id"])
            self.assertTrue(key)
            before = self.store.search.call_count
            self.click("Retry answer")
            view = app.session_state["view"]
            self.assertEqual(view["workflow_id"], key)
            self.assertEqual(view["rag_attempt_count"], 1)
            self.assertEqual(self.store.search.call_count, before)
            self.assertTrue(any(m.value == "**Recovered**" for m in app.markdown))
            self.click("Yes")
            self.click("New conversation")

    def test_recover_invalid_clarification_generation(self):
        self.store.client.answers = [response(), response(), GroqOutputRejected("invalid"),
                                     response(answer="After clarification.")]
        self.store.client.ask = "Which issue?"
        app = self.app.run()
        app.chat_input[0].set_value("Okta MFA is failing.").run()
        self.click("No")
        self.click("No")
        app.text_input[0].set_value("Push notification missing")
        self.click("Send clarification")
        self.assertEqual(app.session_state["view"]["rag_attempt_count"], 2)
        self.click("Retry answer")
        self.assertEqual(app.session_state["view"]["rag_attempt_count"], 3)
        self.assertEqual(app.session_state["view"]["pending_action"], "feedback")
        self.click("No")
        self.assertEqual(app.session_state["view"]["answer_type"], "general_ai")
        self.click("No")
        self.assertEqual(len(self.store.saved), 1)

    def test_invalid_answer_allows_new_submission(self):
        self.store.client.retries = 2
        self.store.client.answers = [response(answer="See https://private.example")] * 2
        app = self.app.run()
        app.chat_input[0].set_value("What is Okta?").run()
        self.assertTrue(any("failed validation" in w.value for w in app.warning))
        self.assertFalse(any(b.label == "Retry same request" for b in app.button))
        app.chat_input[0].set_value("What is Okta?").run()
        self.assertTrue(any("1/3" in c.value for c in app.caption))

    def test_unavailable_and_timeout(self):
        self.transport.side_effect = requests.ConnectionError("secret-marker")
        self.app.run()
        self.assertIn("Cannot reach", self.app.error[0].value)
        self.assertNotIn("secret-marker", self.app.error[0].value)
        self.transport.side_effect = requests.Timeout()
        self.app.run()
        self.assertIn("timed out", self.app.error[0].value)
