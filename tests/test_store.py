"""Offline artifact tests and opt-in rollback-only PostgreSQL tests."""

import json
import os
import unittest
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from pgvector.psycopg import register_vector

from app.database import repository as repo
from app.database.connection import get_connection
from app.database.init_db import MIGRATION, initialize
from app.embeddings.embedder import EmbeddedChunk, embedding_text
from app.ingestion.chunker import Chunk
from app.ingestion.loader import Document
from app.ingestion.store import persist, read_embeddings


def fixture() -> tuple[Document, EmbeddedChunk]:
    meta = {"category": "test", "access_groups": ["staff"], "sha256": "a" * 64,
            "source_url": "https://example.org"}
    doc = Document("test", "Guide", "hr", "Example", meta)
    chunk = Chunk("test-1", "test", "Guide", "hr", "Example", 0, ["Start"],
                  3, 1, 1, meta, 0, 7)
    digest = sha256(embedding_text(chunk).encode()).hexdigest()
    return doc, EmbeddedChunk(chunk, [1.0] + [0.0] * 383, "fixture", 384, digest)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "input.json"
        _, self.record = fixture()

    def read(self, row):
        self.path.write_text(json.dumps([row]))
        return read_embeddings([self.record.chunk], "fixture", self.path)

    def test_valid(self):
        self.assertEqual(self.read(asdict(self.record)), [self.record])

    def test_invalid_vectors_and_identity(self):
        for key, value in [("model", "other"), ("input_sha256", "bad"), ("dimension", 2),
                           ("embedding", [1]), ("embedding", [0] * 384),
                           ("embedding", [float("nan")] * 384)]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.read({**asdict(self.record), key: value})

    def test_changed_access_groups(self):
        row = asdict(self.record)
        row["chunk"]["metadata"]["access_groups"] = ["other"]
        with self.assertRaisesRegex(ValueError, "Stale"):
            self.read(row)

    def test_missing_record(self):
        self.path.write_text("[]")
        with self.assertRaises(ValueError):
            read_embeddings([self.record.chunk], "fixture", self.path)


@unittest.skipUnless(os.getenv("RUN_DB_INTEGRATION") == "1", "Opt-in PostgreSQL")
class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.doc, self.record = fixture()
        self.conn = self.enterContext(get_connection())
        self.enterContext(self.conn.transaction(force_rollback=True))
        # Create session-local tables to shadow both public tables.
        self.conn.execute("SET LOCAL search_path = pg_temp, public")
        self.conn.execute(MIGRATION.read_text().replace("CREATE TABLE IF NOT EXISTS",
                                                        "CREATE TEMP TABLE"))
        self.assertEqual(self.conn.execute("""
            SELECT count(*) FROM pg_class WHERE relnamespace=pg_my_temp_schema()
            AND relname IN ('documents','chunks')
        """).fetchone()[0], 2)
        register_vector(self.conn)

    def test_schema_rerun_and_round_trip(self):
        initialize(self.conn)
        initialize(self.conn)
        for _ in range(2):
            self.assertAlmostEqual(persist(self.conn, [self.doc], [self.record]), 1)
        self.assertEqual(repo.get_department_statistics(self.conn), [("hr", 1, 1)])
        self.assertEqual(self.conn.execute("SELECT metadata FROM documents").fetchone()[0],
                         self.doc.metadata)
        self.assertEqual(self.conn.execute("SELECT embedding FROM chunks").fetchone()[0].to_list(),
                         self.record.embedding)

    def test_incompatible_schema(self):
        self.conn.execute("ALTER TABLE pg_temp.chunks ALTER COLUMN line_end DROP NOT NULL")
        with self.assertRaisesRegex(ValueError, "line_end"):
            initialize(self.conn)

    def test_foreign_key(self):
        with self.assertRaises(psycopg.errors.ForeignKeyViolation), self.conn.transaction():
            repo.upsert_chunks(self.conn, [self.record])

    def test_bad_dimension_rolls_back_document(self):
        with self.assertRaises(psycopg.DataError):
            persist(self.conn, [self.doc], [replace(self.record, embedding=[1.0])])
        self.assertEqual(repo.get_document_count(self.conn), 0)
        self.assertEqual(repo.get_chunk_count(self.conn), 0)

    def test_stale_and_duplicate_positions(self):
        persist(self.conn, [self.doc], [self.record])
        other = replace(self.record, chunk=replace(self.record.chunk, chunk_id="another"))
        with self.assertRaisesRegex(ValueError, "unexpected chunks"):
            persist(self.conn, [self.doc], [other])
        with self.assertRaises(psycopg.errors.UniqueViolation), self.conn.transaction():
            repo.upsert_chunks(self.conn, [other])
        self.assertEqual(repo.get_chunk_count(self.conn), 1)
