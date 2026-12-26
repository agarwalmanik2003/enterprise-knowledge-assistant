"""Offline wire-format, citation and context checks. No model calls."""

import json
import unittest
from dataclasses import replace
from unittest.mock import Mock

import groq
import httpx
from jsonschema import Draft202012Validator

from app.agent.query_rewriter import Guidance, Plan, structured
from app.config import GroqSettings
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator, InvalidAnswer, validate_answer
from app.llm.groq_client import GroqBadRequest, GroqClient
from app.llm.prompts import budget_used, build_context, request_for
from tests.test_answer_quality import HISTORY, QUESTION
from tests.test_grounded import response, source


class RequestTests(unittest.TestCase):
    def test_markdown_and_local_metadata(self):
        text = "### Steps\n- [x] **Choose [Settings]**\n- Read `items[0]`\n\n> [Note] Save first."
        hit = source()
        answer, citations = validate_answer(response(answer=text), {"S1": hit})
        self.assertEqual(answer.answer, text)
        self.assertEqual(citations[0].source_url, hit.source_url)
        self.assertEqual(citations[0].line_start, hit.line_start)
        wire = request_for("question", {"S1": hit}, GroqSettings())
        self.assertNotIn(hit.source_url, json.dumps(wire))

    def test_normalize_harmless_formatting_only(self):
        raw = response(answer="1. **Check** (first) [Settings] [S1, S2]",
                       citations=[" S1 ", "S2"], clarification_question="")
        answer, refs = validate_answer("```json\n" + raw + "\n```",
                                       {"S1": source(), "S2": source("b")})
        self.assertIsNone(answer.clarification_question)
        self.assertEqual([c.chunk_id for c in refs], ["a", "b"])
        with self.assertRaises(InvalidAnswer):
            validate_answer(raw, {"S1": source()})
        for text in ("Claim (S1, S2)", "Claim. Sources: S1, S2"):
            validate_answer(response(answer=text, citations=["S1", "S2"]),
                            {"S1": source(), "S2": source("b")})
            with self.assertRaises(InvalidAnswer):
                validate_answer(response(answer=text), {"S1": source()})

    def test_reject_invalid_references(self):
        for text, ids in [("[S99]", ["S1"]), ("OK", ["S99"]), ("OK", ["S1", "S1"]),
                          ("See [details](/other)", ["S1"]), ("See [help](//example.org)", ["S1"]),
                          ("[image](https://example.org)", ["S1"]), ("[S1](relative)", ["S1"])]:
            with self.subTest(text=text), self.assertRaises(InvalidAnswer):
                validate_answer(response(answer=text, citations=ids), {"S1": source()})

    def test_overlap_and_ranges(self):
        first = replace(source("a", "First line\nShared line"), line_start=1, line_end=2)
        second = replace(source("b", "Shared line\nLast line"), line_start=2, line_end=3)
        selected = build_context("q", [first, second, first], GroqSettings())
        self.assertEqual(sum(h.content.count("Shared line") for h in selected.values()), 1)
        self.assertEqual([h.line_end for h in selected.values() if "Last line" in h.content], [3])
        self.assertEqual(second.content, "Shared line\nLast line")

    def test_troubleshooting_keeps_support_evidence_and_repair_constraints(self):
        docs = {d.document_id: d.content.splitlines() for d in load_documents()}
        hits = [replace(source(key, "\n".join(docs[key][start-1:end])),
                        document_id=key, line_start=start, line_end=end)
                for key, start, end in [("IT004", 87, 110), ("IT002", 81, 81)]]
        client = Mock(settings=GroqSettings(), retries=1)
        client.complete.side_effect = [(response(citations=["S99"]), None),
            (response(answer="No cause documented.", status="insufficient_evidence",
                      citations=[]), None)]
        result = AnswerGenerator(client).generate_answer(
            "Some apps fail authentication through Okta on my MacBook. Troubleshoot.", hits)
        self.assertEqual(result.status, "insufficient_evidence")
        self.assertEqual(client.complete.call_count, 2)
        for call in client.complete.call_args_list:
            request = call.args[0]
            self.assertLessEqual(budget_used(request), 2000)
            self.assertIn("Setup instructions are not fixes", request["messages"][0]["content"])
            self.assertIn("Compass", request["messages"][1]["content"])
            self.assertNotIn("Import account buttons", request["messages"][1]["content"])

    def test_policy_conditions_fit_with_history(self):
        docs = {d.document_id: d for d in load_documents()}
        hits = []
        for key, start, end in [("FIN004", 7, 13), ("FIN004", 29, 31), ("ACC002", 416, 427)]:
            lines = docs[key].content.splitlines()
            hits.append(replace(source(f"{key}-{start}", "\n".join(lines[start-1:end])),
                                document_id=key, line_start=start, line_end=end))
        settings = GroqSettings()
        self.assertEqual((settings.context_tokens, settings.max_completion_tokens), (2000, 800))
        for question, history in [(QUESTION, None), ("Does that change your answer?", HISTORY)]:
            sources = build_context(question, hits, settings, history)
            request = request_for(question, sources, settings, history)
            self.assertLessEqual(budget_used(request), 2000)
            for key, line in [("FIN004", 12), ("FIN004", 31), ("ACC002", 424), ("ACC002", 425)]:
                self.assertTrue(any(h.document_id == key and h.line_start <= line <= h.line_end
                                    and docs[key].content.splitlines()[line-1] in h.content
                                    for h in sources.values()), (key, line))

    def test_oversized_agent_requests_stay_local(self):
        client = Mock(settings=GroqSettings())
        data = {"question": "large " * 2000}
        self.assertEqual(structured(client, "plan", data, Plan).queries, [])
        with self.assertRaises(InvalidAnswer):
            structured(client, "guide", data, Guidance)
        client.complete.assert_not_called()

    def test_sdk_serialization_and_strict_schemas(self):
        requests = []
        samples = {"grounded_answer": json.loads(response(answer="Supported.")),
                   "Plan": {"queries":["query"], "clarification":None},
                   "Guidance": {"answer":"General guidance."}}

        def handle(req):
            data = json.loads(req.content)
            requests.append(data)
            name = data["response_format"]["json_schema"]["name"]
            message = dict(role="assistant", content=json.dumps(samples[name]))
            return httpx.Response(200, json=dict(id="mock", created=0, model=data["model"],
                object="chat.completion", choices=[dict(index=0, message=message, finish_reason="stop")]))

        client = GroqClient(GroqSettings(), retries=0)
        with httpx.Client(transport=httpx.MockTransport(handle)) as http:
            client.sdk = groq.Groq(api_key="mock", http_client=http, max_retries=0)
            AnswerGenerator(client).generate_answer("question", [source()])
            for shape in (Plan, Guidance):
                structured(client, "instruction", {"question":"question"}, shape)
        self.assertEqual(len(requests), 3)
        for data in requests:
            self.assertLessEqual(budget_used(data), 2000)
            if data["response_format"]["json_schema"]["name"] in ("grounded_answer", "Guidance"):
                self.assertEqual(data.pop("reasoning_effort"), "low")
            self.assertEqual(set(data), {"model", "temperature", "messages", "response_format",
                                         "max_completion_tokens"})
            self.assertEqual(data["max_completion_tokens"], 800)
            self.assertEqual(data["response_format"]["type"], "json_schema")
            fmt = data["response_format"]["json_schema"]
            schema = fmt["schema"]
            self.assertTrue(fmt["strict"])
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(set(schema["required"]), set(schema["properties"]))
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema)
            validator.validate(samples[fmt["name"]])
            if fmt["name"] == "grounded_answer":
                self.assertFalse(validator.is_valid(json.loads(response(citations=["S99"]))))

    def test_no_correction_for_disabled_retries_or_permanent_error(self):
        for retries, code in [(0, "json_validate_failed"), (2, "invalid_json_schema"),
                              (2, "context_length_exceeded"), (2, "unknown")]:
            client = GroqClient(GroqSettings(), retries=retries)
            client.sdk = Mock()
            create = client.sdk.chat.completions.create
            create.side_effect = groq.BadRequestError("rejected", body={"error":{
                "code":code, "failed_generation":"private-marker"}},
                response=httpx.Response(400, request=httpx.Request("POST", "https://example.org")))
            with self.assertLogs("app.llm") as logs, self.assertRaises(GroqBadRequest):
                AnswerGenerator(client).generate_answer("question", [source()])
            create.assert_called_once()
            self.assertNotIn("private-marker", str(logs.output))

    def test_transport_does_not_replay_json_rejection_or_print_provider_content(self):
        client = GroqClient(GroqSettings())
        client.sdk = Mock()
        create = client.sdk.chat.completions.create
        create.side_effect = groq.BadRequestError("private-marker", body={
            "error":{"code":"json_validate_failed", "message":"private-marker"}},
            response=httpx.Response(400, request=httpx.Request("POST", "https://example.org")))
        with self.assertLogs("app.llm.groq_client") as logs, self.assertRaises(GroqBadRequest):
            client.complete(request_for("question", {"S1": source()}, client.settings))
        create.assert_called_once()
        self.assertIn("json_validate_failed", str(logs.output))
        self.assertNotIn("private-marker", str(logs.output))
