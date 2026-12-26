"""Opt-in only. Two public questions, one request each, no retries."""

import os
import unittest

from app.config import load_groq_settings
from app.ingestion.chunker import chunk_documents
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator
from app.llm.groq_client import GroqClient
from app.rag.service import answer_question, display


@unittest.skipUnless(os.environ.get("RUN_GROQ_INTEGRATION") == "1", "Opt-in Groq")
class LiveGroqTests(unittest.TestCase):
    def test_public_samples(self):
        settings = load_groq_settings()
        if not settings.api_key:
            self.skipTest("Groq key unavailable")
        originals = {c.chunk_id: c for c in chunk_documents(load_documents())
                     if c.metadata.get("public_source") is True
                     and c.metadata["source_url"].startswith("https://handbook.gitlab.com/")}

        class PublicOnly(AnswerGenerator):
            def generate_answer(self, question, retrieved_chunks):
                for hit in retrieved_chunks:
                    original = originals[hit.chunk_id]
                    for key in ("title", "heading_path", "content", "department", "line_start", "line_end"):
                        if getattr(hit, key) != getattr(original, key):
                            raise ValueError("Public source mismatch")
                    if hit.source_url != original.metadata["source_url"]:
                        raise ValueError("Public URL mismatch")
                return super().generate_answer(question, retrieved_chunks)

        generator = PublicOnly(GroqClient(settings, retries=0))
        for question, department in [
            ("Who can propose reverting a merge request at GitLab?", "engineering"),
            ("What should I have ready before importing Okta Verify on a Mac?", "it_support"),
        ]:
            with self.subTest(department=department):
                result = answer_question(question, ["employee"], department, 3, generator=generator)
                display(question, result)
                self.assertTrue(result.citations)
                self.assertEqual(result.status, "answered")
