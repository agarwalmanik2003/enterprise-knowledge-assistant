"""Offline ranking tests and opt-in isolated PostgreSQL and model checks."""

import os
import unittest
from dataclasses import replace
from unittest.mock import patch

import numpy as np
from pgvector.psycopg import register_vector

from app.database.connection import get_connection
from app.database.init_db import MIGRATION
from app.database.repository import upsert_chunks, upsert_documents
from app.retrieval.fusion import fuse
from app.retrieval.keyword_search import keyword_search
from app.retrieval.models import SearchResult
from app.retrieval.reranker import Reranker
from app.retrieval.retriever import retrieve
from app.retrieval.vector_search import vector_search
from evaluation.retrieval import metrics
from tests.test_store import fixture


def hit(key: str) -> SearchResult:
    return SearchResult(key, key, "Guide", "hr", "Example", ["Start"], "url",
                        2, 5, {"category": "test"}, vector_similarity=0.8)


class RankingTests(unittest.TestCase):
    def test_rrf(self):
        a, b = hit("a"), hit("b")
        lexical = replace(b, vector_similarity=None, keyword_score=0.2)
        first, second = fuse([a, a, b], [lexical, lexical])
        self.assertAlmostEqual(first.fusion_score, 1/62 + 1/61)
        self.assertEqual((first.vector_similarity, first.keyword_score), (0.8, 0.2))
        self.assertEqual(second.fusion_score, 1/61)
        self.assertIsNone(b.fusion_score)
        self.assertEqual(fuse([a], [], 1)[0].fusion_score, 0.5)

    def test_rerank_and_citation(self):
        ranker = Reranker()
        with patch.object(ranker, "scores", return_value=[-2, 3]) as scores:
            first, second = ranker.rerank("test", [hit("a"), hit("b")])
        self.assertEqual(first, replace(hit("b"), reranker_score=3))
        self.assertIn("Guide\nStart\nExample", scores.call_args.args[1])
        self.assertEqual(second.chunk_id, "a")

    def test_no_access_or_invalid_input(self):
        with patch("app.retrieval.retriever.get_connection") as db:
            for groups in (None, [], [" "]):
                self.assertEqual(retrieve("query", groups), [])
            for query in (" ", None, 3):
                with self.assertRaises(ValueError):
                    retrieve(query, ["staff"])
            with self.assertRaises(ValueError):
                retrieve("query", ["staff"], vector_k=0)
            db.assert_not_called()

    def test_limits_and_seen(self):
        with (patch("app.retrieval.retriever.get_connection"),
              patch("app.retrieval.retriever.vector_search", return_value=[hit(x) for x in "abc"]) as vec,
              patch("app.retrieval.retriever.keyword_search", return_value=[]) as kw,
              patch.object(Reranker, "scores", return_value=[1, 0]) as scores):
            results = retrieve("q", ["hr"], "hr", top_k=1, vector_k=3, keyword_k=4,
                               rerank_k=2, seen_chunk_ids={"a"})
            self.assertEqual(results[0].chunk_id, "b")
            self.assertEqual(len(scores.call_args.args[1]), 2)
            self.assertEqual(vec.call_args.args[-2:], ("hr", 3))
            self.assertEqual(kw.call_args.args[-2:], ("hr", 4))
            self.assertEqual(len(retrieve("q", ["hr"], seen_chunk_ids={"a"}, use_reranker=False)), 3)

    def test_evaluation(self):
        case = {"expected_document_ids": ["b"], "expected_sources":
                [{"document_id": "b", "anchor_line": 5}]}
        self.assertEqual(metrics(case, [hit("a"), hit("b")]), (1, 1, 0.5, 1))
        self.assertEqual(metrics(case, []), (0, 0, 0, 0))


class FakeEncoder:
    class settings:
        model = "fixture"

    def embed_query(self, query):
        return np.eye(1, 384, dtype=np.float32)[0]


@unittest.skipUnless(os.getenv("RUN_DB_INTEGRATION") == "1", "Opt-in PostgreSQL")
class SearchSqlTests(unittest.TestCase):
    def setUp(self):
        self.conn = self.enterContext(get_connection())
        self.enterContext(self.conn.transaction(force_rollback=True))
        self.conn.execute("SET LOCAL search_path = pg_temp, public")
        self.conn.execute(MIGRATION.read_text().replace("CREATE TABLE IF NOT EXISTS",
                                                       "CREATE TEMP TABLE"))
        register_vector(self.conn)
        doc, record = fixture()
        private = replace(doc, document_id="A", department="finance",
                          metadata={**doc.metadata, "access_groups": ["admin"]})
        # Misleading copied chunk permissions must never override parent permissions.
        restricted = replace(record, chunk=replace(record.chunk, document_id="A", chunk_id="A"))
        upsert_documents(self.conn, [doc, private])
        upsert_chunks(self.conn, [record, restricted])

    def test_permissions_and_department_before_limit(self):
        for search in (lambda **kw: vector_search(self.conn, FakeEncoder(), "Example", **kw),
                       lambda **kw: keyword_search(self.conn, "Example", **kw)):
            self.assertEqual(search(groups=[]), [])
            self.assertEqual(search(groups=["unknown"]), [])
            self.assertEqual(search(groups=["staff"], department="finance"), [])
            self.assertEqual(search(groups=["staff"], limit=1)[0].document_id, "test")
            self.assertEqual(search(groups=["admin"])[0].document_id, "A")
            self.assertEqual(len(search(groups=["admin", "staff"])), 2)

    def test_keyword_empty(self):
        for text in ["", "a the and", "unmatchedword"]:
            self.assertEqual(keyword_search(self.conn, text, ["staff"]), [])

    def test_wrong_model(self):
        self.conn.execute("UPDATE pg_temp.chunks SET embedding_model='other'")
        with self.assertRaises(ValueError):
            vector_search(self.conn, FakeEncoder(), "Example", ["staff"])


@unittest.skipUnless(os.getenv("RUN_RETRIEVAL_INTEGRATION") == "1", "Opt-in BGE and PostgreSQL")
class LiveTests(unittest.TestCase):
    def test_live_search(self):
        results = retrieve("Who can propose reverting a merge request at GitLab?", ["employee"])
        self.assertEqual(len(results), 5)
        for row in results:
            self.assertIn("employee", row.metadata["access_groups"])
            self.assertIsNotNone(row.reranker_score)

    def test_overflow(self):
        row = replace(hit("long"), content="example " * 600)
        scored, = Reranker().rerank("example", [row])
        self.assertEqual(row.content, scored.content)
        self.assertIsNotNone(scored.reranker_score)
