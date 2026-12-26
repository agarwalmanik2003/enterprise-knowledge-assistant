"""Phase 8.1 prompt contracts and optional semantic checks, independent of golden data."""

import json
import os
import unittest
from unittest.mock import Mock

from app.config import GroqSettings
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator, InvalidAnswer
from app.llm.groq_client import GroqClient
from app.retrieval.models import SearchResult
from tests.test_grounded import response, source

QUESTION = ("Riya, a GitLab team member, bought work equipment with her personal credit card "
            "100 days ago and forgot to file the expense. Can she still be reimbursed? Explain why.")
HISTORY = dict(original_question=QUESTION, previous_answer="No. The deadline has passed.",
               dissatisfaction_reason="You did not explain whether approval changes eligibility.",
               clarification="It was a phone purchased for her home office.")


class PromptContracts(unittest.TestCase):
    def setUp(self):
        self.client = Mock(settings=GroqSettings())
        self.client.complete.return_value = response(), None
        self.generator = AnswerGenerator(self.client)

    def request(self, question, **context):
        self.generator.generate_answer(question, [source(content="An exception requires approval.")],
                                       **context)
        system, user = self.client.complete.call_args.args[0]["messages"]
        return " ".join(system["content"].split()), json.loads(user["content"])

    def test_conditional_scenario(self):
        policy, payload = self.request(QUESTION)
        self.assertEqual(payload["question"], QUESTION)
        self.assertNotIn("conversation", payload)
        self.assertIn("direct answer qualified", policy)
        self.assertIn("Apply the rule to the user's scenario", policy)
        self.assertNotIn("Riya", policy)
        schema = self.client.complete.call_args.args[0]["response_format"]["json_schema"]
        self.assertTrue(schema["strict"])
        self.assertIn("independent eligibility", schema["schema"]["properties"]["answer"]["description"])

    def test_exceptions_and_multiple_requirements(self):
        policy, _ = self.request("Does a waiver of the deadline also waive training requirements?")
        for rule in ("which requirement an exception relaxes", "necessary from sufficient",
                     "each applicable condition separately", "what remains unknown"):
            self.assertIn(rule, policy)

    def test_correction_context_is_untrusted_and_scoped(self):
        policy, payload = self.request("What changes?", **HISTORY)
        self.assertEqual(payload["conversation"], HISTORY)
        self.assertNotIn(HISTORY["previous_answer"], policy)
        self.assertIn("Prior answers are not evidence", policy)
        self.assertIn("explain what changed and why", policy)
        self.assertIn("Dissatisfaction alone does not mean", policy)
        _, fresh = self.request("New question")
        self.assertNotIn("conversation", fresh)

    def test_prior_answer_does_not_supply_evidence_or_bypass_budget(self):
        for hits, previous in [([], "Old answer [S1]"), ([source()], "x" * 25000)]:
            result = self.generator.generate_answer("why?", hits, previous_answer=previous)
            self.assertEqual(result.status, "insufficient_evidence")
        self.client.complete.assert_not_called()

    def test_markdown_and_citation_preservation(self):
        answer = "**Possibly.** Approval is required.\n\n### Conditions\n- Check eligibility."
        self.client.complete.return_value = response(answer=answer), None
        result = self.generator.generate_answer("why?", [source()])
        self.assertEqual(result.answer, answer)
        self.assertEqual(result.citations[0].chunk_id, "a")
        self.client.complete.return_value = response(answer=answer, citations=["S9"]), None
        with self.assertRaises(InvalidAnswer):
            self.generator.generate_answer("why?", [source()], previous_answer="Earlier [S9]")


@unittest.skipUnless(os.getenv("RUN_GROQ_QUALITY") == "1", "Two opt-in Groq calls")
class PolicyQuality(unittest.TestCase):
    def setUp(self):
        documents = {doc.document_id: doc for doc in load_documents()}
        self.hits = []
        for key, start, end in [("FIN004", 7, 13), ("FIN004", 29, 31), ("ACC002", 416, 427)]:
            doc = documents[key]
            self.assertIs(doc.metadata["public_source"], True)
            self.assertIn("employee", doc.metadata["access_groups"])
            lines = doc.content.splitlines(keepends=True)
            self.hits.append(SearchResult(
                f"{key}:fixture:{start}", key, doc.title, doc.department,
                "".join(lines[start-1:end]), [lines[start-1].lstrip("# ").strip()],
                doc.metadata["source_url"], start, end, doc.metadata))
        self.generator = AnswerGenerator(GroqClient(retries=0))

    def test_late_claim(self):
        result = self.generator.generate_answer(QUESTION, self.hits)
        print(result.answer, result.clarification_question, [c.source_id for c in result.citations])
        text = result.answer.lower()
        self.assertNotRegex(text, r"^\W*(yes|no)\b")
        self.assertIn("90", text)
        self.assertIn("manager", text)
        self.assertRegex(text, "eligib|qualif|covered|allowable|coverage|reimbursable")
        self.assertEqual({c.document_id for c in result.citations}, {"FIN004", "ACC002"})

    def test_correction_with_excluded_item(self):
        result = self.generator.generate_answer("Does that change your answer?", self.hits, **HISTORY)
        print(result.answer, result.clarification_question, [c.source_id for c in result.citations])
        text = result.answer.lower()
        self.assertIn("phone", text)
        self.assertRegex(text, "not reimburs|cannot|ineligible|exclude|not eligible|non.reimburs")
        self.assertRegex(text, "manager|approval")
        self.assertIn("ACC002", {c.document_id for c in result.citations})
