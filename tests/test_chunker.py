"""Offline unit tests plus an opt-in check of the real BGE export."""

import json
import os
import re
import unittest
from dataclasses import asdict, dataclass
from unittest.mock import patch

from app.ingestion.chunker import (
    OUTPUT, Chunk, chunk_document, chunk_documents, count_tokens, get_tokenizer,
)
from app.ingestion.loader import Document, load_documents


@dataclass
class TestEncoding:
    offsets: list[tuple[int, int]]


class WordTokenizer:
    """One token per non-space run, plus two optional special tokens."""

    def encode(self, text: str, *, add_special_tokens: bool) -> TestEncoding:
        spans = [m.span() for m in re.finditer(r"\S+", text)]
        if add_special_tokens:
            spans = [(0, 0), *spans, (0, 0)]
        return TestEncoding(spans)


def example(text: str, identifier: str = "D1") -> Document:
    return Document(identifier, "Example", "engineering", text,
                    {"source_url": "https://example.org", "access_groups": ["staff"]})


def check_coverage(case: unittest.TestCase, doc: Document, chunks: list[Chunk]) -> None:
    """Verify all non-whitespace source text and every citation independently."""
    covered = 0
    for index, chunk in enumerate(chunks):
        case.assertEqual(chunk.chunk_index, index)
        case.assertGreater(chunk.char_end, covered)
        case.assertFalse(doc.content[covered:chunk.char_start].strip())
        case.assertEqual(chunk.content, doc.content[chunk.char_start:chunk.char_end])
        case.assertEqual(chunk.line_start, 1 + doc.content.count("\n", 0, chunk.char_start))
        case.assertEqual(chunk.line_end, 1 + doc.content.count("\n", 0, chunk.char_end - 1))
        case.assertEqual(chunk.metadata, doc.metadata)
        covered = chunk.char_end
    case.assertFalse(doc.content[covered:].strip())


class ChunkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.encoder = WordTokenizer()
        self.enterContext(patch("app.ingestion.chunker.get_tokenizer",
                                side_effect=AssertionError("Unexpected download")))

    def parts(self, text: str, size: int = 500, overlap: int = 0) -> list[Chunk]:
        doc = example(text)
        chunks = chunk_document(doc, size, overlap, self.encoder)
        check_coverage(self, doc, chunks)
        return chunks

    def test_short_no_headings(self) -> None:
        chunk, = self.parts("Hello world!")
        self.assertEqual(chunk.heading_path, [])
        self.assertEqual(chunk.token_count, 4)

    def test_hierarchy_and_skipped_levels(self) -> None:
        text = "".join("#" * i + f" H{i}\nbody\n" for i in range(1, 7))
        chunks = self.parts(text + "## Next\n### Child\n")
        self.assertEqual(chunks[5].heading_path, [f"H{i}" for i in range(1, 7)])
        self.assertEqual(chunks[-1].heading_path, ["H1", "Next", "Child"])
        self.assertEqual(self.parts("# A\n#### B")[-1].heading_path, ["A", "B"])

    def test_fences(self) -> None:
        text = "# Real\n```python\n# hidden\n```\n~~~\n## hidden\n~~~\n## Visible"
        self.assertEqual([c.heading_path for c in self.parts(text)],
                         [["Real"], ["Real", "Visible"]])

    def test_yaml_and_setext(self) -> None:
        text = "---\r\ntitle: Guide\r\n---\r\n\r\nSection\r\n=======\r\nBody"
        intro, section = self.parts(text)
        self.assertEqual(intro.heading_path, [])
        self.assertEqual(section.heading_path, ["Section"])
        self.assertEqual((section.line_start, section.line_end), (5, 7))

    def test_windows_and_special_tokens(self) -> None:
        text = " ".join(str(i) for i in range(40))
        chunks = self.parts(text, 10, 3)
        self.assertGreater(len(chunks), 1)
        for a, b in zip(chunks, chunks[1:]):
            self.assertEqual(a.token_count, 10)
            self.assertEqual(a.content.split()[-3:], b.content.split()[:3])
            self.assertEqual(b.line_start, 1)

    def test_natural_blocks_and_no_repeated_windows(self) -> None:
        text = "one two three four\n\n- a b\n- c d\n\n```\na b c d\n```"
        chunks = self.parts(text, 8, 3)
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[1].content.strip(), "- a b\n- c d")
        self.assertEqual(chunks[2].line_start, 6)

    def test_table(self) -> None:
        text = "one two three four\n\n|a|b|\n|---|---|\n|1|2|\n"
        first, second = self.parts(text, 7)
        self.assertEqual((first.line_end, second.line_start), (2, 3))
        self.assertTrue(second.content.startswith("|a|"))

    def test_metadata_is_independent(self) -> None:
        doc = example("one two three four")
        chunks = chunk_document(doc, 4, 0, self.encoder)
        self.assertEqual(chunks[0].metadata, doc.metadata)
        chunks[0].metadata["access_groups"].clear()
        self.assertEqual(chunks[1].metadata, doc.metadata)
        self.assertEqual(doc.metadata["access_groups"], ["staff"])

    def test_ids_across_repeated_text_and_documents(self) -> None:
        docs = [example("same " * 12, key) for key in ("A", "B")]
        chunks = chunk_documents(docs, 5, 0, self.encoder)
        self.assertEqual(chunks, chunk_documents(docs, 5, 0, self.encoder))
        self.assertEqual(len({c.chunk_id for c in chunks}), len(chunks))
        with self.assertRaises(ValueError):
            chunk_documents(docs * 2, tokenizer=self.encoder)

    def test_empty(self) -> None:
        self.assertEqual(self.parts("  \n"), [])
        with self.assertRaisesRegex(ValueError, "No chunks"):
            chunk_documents([example("")], tokenizer=self.encoder)

    def test_invalid_settings(self) -> None:
        for size, overlap in [(0, 0), (513, 0), (2, 0), (8, 6), (8, -1), (9.5, 1), (8, True)]:
            with self.subTest(size=size, overlap=overlap), self.assertRaises(ValueError):
                chunk_document(example("text"), size, overlap, self.encoder)


@unittest.skipUnless(os.getenv("RUN_BGE_INTEGRATION") == "1", "Opt-in BGE export check")
class IntegrationTests(unittest.TestCase):
    def test_snapshot_and_export(self) -> None:
        docs = load_documents()
        chunks = chunk_documents(docs)
        self.assertEqual(len(docs), 25)
        self.assertEqual(len({c.chunk_id for c in chunks}), len(chunks))
        self.assertEqual(json.loads(OUTPUT.read_text(encoding="utf-8")),
                         [asdict(c) for c in chunks])
        for doc in docs:
            parts = [c for c in chunks if c.document_id == doc.document_id]
            self.assertTrue(parts)
            check_coverage(self, doc, parts)
        for chunk in chunks:
            self.assertEqual(count_tokens(chunk.content, get_tokenizer()), chunk.token_count)
            self.assertLessEqual(chunk.token_count, 500)
