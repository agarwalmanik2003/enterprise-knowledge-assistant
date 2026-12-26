import unittest
from unittest.mock import Mock, patch

import requests
from streamlit.testing.v1 import AppTest

from frontend.api_client import ApiError, Client, Operation


@patch("frontend.api_client.requests.request")
class ClientTests(unittest.TestCase):
    def test_routes(self, http):
        client = Client("private")
        http.return_value = Mock(status_code=200)
        http.return_value.json.return_value = {"session_token": "demo"}
        client.health()
        self.assertEqual(http.call_args.args[1], "http://127.0.0.1:8000/health")
        self.assertEqual(client.create_session("hr"), "demo")
        self.assertFalse(http.call_args.kwargs["headers"])
        for call, suffix in [(lambda: client.workflow("w"), "chat/w"),
                             (client.tickets, "tickets"), (lambda: client.ticket("t"), "tickets/t")]:
            call()
            self.assertTrue(http.call_args.args[1].endswith("/api/v1/" + suffix))
            self.assertEqual(http.call_args.kwargs["headers"]["Authorization"], "Bearer private")

    def test_safe_retry(self, http):
        view = {"workflow_id": "w", "feedback_action_id": "action"}
        client = Client("private")
        op = Operation.action(view, "feedback", satisfied=False, reason="More")
        http.side_effect = [requests.Timeout("private"), Mock(status_code=200)]
        with self.assertRaises(ApiError) as error:
            client.submit(op)
        self.assertNotIn("private", str(error.exception))
        client.submit(op)
        self.assertEqual(http.call_args_list[0], http.call_args_list[1])
        self.assertEqual(op.body["feedback_action_id"], "action")
        self.assertEqual(op.path, "chat/w/feedback")
        self.assertEqual(Operation.action(view, "clarification", clarification="desk").path,
                         "chat/w/clarification")
        self.assertEqual(Operation.action(view, "escalate").path, "chat/w/escalate")
        self.assertIn("request_id", Operation.question("test", None).body)

    def test_errors_are_safe(self, http):
        for code in [400, 401, 404, 409, 422, 429, 503]:
            http.return_value = Mock(status_code=code, text="private")
            with self.assertRaises(ApiError) as error:
                Client().health()
            self.assertEqual(error.exception.status, code)
            self.assertNotIn("private", str(error.exception))

    def test_streamlit_rerun(self, http):
        view = dict(workflow_id="flow", workflow_status="awaiting_feedback",
                    feedback_action_id="event", pending_action="feedback", rag_attempt_count=1,
                    max_rag_attempts=3, answer="**Evidence**", answer_type="knowledge_base",
                    ticket=None, citations=[], history=[dict(role="user", text="Hello"),
                                                       dict(role="assistant", text="**Evidence**")])

        def respond(method, url, **kwargs):
            result = Mock(status_code=200)
            if url.endswith("health"):
                data = {"workflow_ready": True}
            elif url.endswith("sessions"):
                data = {"session_token": "secret-marker"}
            elif url.endswith("feedback"):
                data = {**view, "workflow_status": "resolved", "pending_action": None}
            else:
                data = view
            result.json.return_value = data
            return result

        http.side_effect = respond
        app = AppTest.from_file("../frontend/app.py").run()
        app.chat_input[0].set_value("Hello").run()
        app.run()
        self.assertFalse(app.exception)
        next(b for b in app.button if b.label == "Yes").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(app.success)
        self.assertEqual(sum(c.args[0] == "POST" for c in http.call_args_list), 3)
