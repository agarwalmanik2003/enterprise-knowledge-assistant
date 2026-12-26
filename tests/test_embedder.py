"""Offline interface tests and an opt-in local model smoke test."""

import json
import os
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

from app.config import EmbeddingSettings, load_embedding_settings
from app.embeddings.embedder import (
    EmbeddingModel, demonstrate, embedding_text, export_embeddings, validate_vector,
)
from app.ingestion.chunker import Chunk


class FakeModel:
    max_seq_length = 512

    def __init__(self):
        self.calls = []

    def tokenizer(self, text, **kwargs):
        assert kwargs["truncation"] is False
        return {"input_ids": [1, *text.split(), 2]}

    def encode(self, texts, **kwargs):
        self.calls.append((texts, kwargs))
        return np.eye(len(texts), 384, dtype=np.float32)


def example() -> Chunk:
    return Chunk("A:1", "A", "Title", "hr", "Source text", 0, ["Leave", "PTO"],
                 4, 3, 3, {"access_groups": ["hr"], "source_url": "example"}, 12, 23)


class EmbeddingTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeModel()
        self.model = EmbeddingModel(EmbeddingSettings(batch_size=2), model=self.fake)

    def test_batch_and_order(self):
        texts = ["alpha", "beta", "gamma"]
        vectors = self.model.embed_documents(texts)
        self.assertEqual(vectors.shape, (3, 384))
        self.assertEqual(vectors.dtype, np.float32)
        np.testing.assert_array_equal(vectors.argmax(axis=1), [0, 1, 2])
        self.assertEqual(len(self.fake.calls), 1)
        sent, options = self.fake.calls[0]
        self.assertEqual(sent, texts)
        self.assertEqual(options["batch_size"], 2)
        self.assertTrue(options["normalize_embeddings"])

    def test_query_instruction(self):
        self.assertEqual(self.model.embed_query("Okta").shape, (384,))
        self.assertEqual(self.fake.calls[0][0],
                         ["Represent this sentence for searching relevant passages: Okta"])
        plain = EmbeddingModel(EmbeddingSettings(query_instruction=""), model=self.fake)
        plain.embed_query("Okta")
        self.assertEqual(self.fake.calls[-1][0], ["Okta"])

    def test_empty_inputs(self):
        self.assertEqual(self.model.embed_documents([]).shape, (0, 384))
        self.assertEqual(self.model.embed_chunks([]), [])
        with self.assertRaises(ValueError):
            self.model.embed_documents([" "])
        with self.assertRaises(ValueError):
            self.model.embed_query("")
        self.assertFalse(self.fake.calls)

    def test_vector_rejection(self):
        for vector in (np.ones(384), np.zeros(384), np.ones(383),
                       np.full(384, np.nan), np.full(384, np.inf)):
            with self.assertRaises(ValueError):
                validate_vector(vector)
        with patch.object(self.fake, "encode", return_value=np.eye(1, 384)):
            with self.assertRaises(ValueError):
                self.model.embed_documents(["first", "second"])

    def test_complete_input_limit(self):
        chunk = example()
        chunk.content = "word " * 508
        with self.assertRaisesRegex(ValueError, "A:1: 513"):
            self.model.embed_chunks([chunk])
        with self.assertRaisesRegex(ValueError, "Query"):
            self.model.embed_query("word " * 510)
        self.assertFalse(self.fake.calls)
        chunk.content = "word " * 507
        self.assertEqual(len(self.model.embed_chunks([chunk])), 1)

    def test_metadata_and_export(self):
        chunk = example()
        expected = "Title\nLeave\nPTO\nSource text"
        self.assertEqual(embedding_text(chunk), expected)
        record, = self.model.embed_chunks([chunk])
        self.assertIs(record.chunk, chunk)
        self.assertEqual(self.fake.calls[0][0], [expected])
        self.assertEqual(record.input_sha256, sha256(expected.encode()).hexdigest())
        directory = Path(self.enterContext(TemporaryDirectory()))
        path = directory / "sample.json"
        export_embeddings([record], path)
        original = path.read_bytes()
        row, = json.loads(original)
        self.assertEqual(row["chunk"]["metadata"], chunk.metadata)
        self.assertEqual(row["chunk"]["line_start"], 3)
        self.assertEqual(row["chunk"]["content"], "Source text")
        self.assertEqual(len(row["embedding"]), 384)
        record.embedding[0] = float("nan")
        with self.assertRaises(ValueError):
            export_embeddings([record], path)
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(list(directory.iterdir()), [path])

    def test_config(self):
        with patch.dict(os.environ, EMBEDDING_BATCH_SIZE="8", EMBEDDING_QUERY_INSTRUCTION=""):
            settings = load_embedding_settings()
            self.assertEqual(settings.batch_size, 8)
            self.assertEqual(settings.query_instruction, "")
        with self.assertRaises(ValueError):
            EmbeddingSettings(batch_size=0)


@unittest.skipUnless(os.getenv("RUN_EMBEDDING_INTEGRATION") == "1", "Opt-in local BGE")
class RealModelTests(unittest.TestCase):
    def test_real_model(self):
        model = EmbeddingModel(EmbeddingSettings())
        self.assertNotIn("model", vars(model))
        setup, leave = demonstrate(model)
        self.assertGreater(setup, leave)
        self.assertIs(model.model, model.model)
        record, = model.embed_chunks([example()])
        self.assertEqual(len(record.embedding), 384)
