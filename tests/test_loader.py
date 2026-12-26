"""Exercise the loader using disposable copies of the original snapshot."""

import json
import shutil
import unittest
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from app.ingestion.loader import DATA_DIR, DEPARTMENTS, Document, load_documents


class LoaderTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = Path(self.enterContext(TemporaryDirectory()))
        self.data = shutil.copytree(DATA_DIR, temporary / "data")
        self.metadata = self.data / "metadata.json"
        self.records = json.loads(self.metadata.read_text(encoding="utf-8"))
        self.first = self.records[0]
        self.path = self.data / self.first["relative_path"]

    def assert_invalid(self, message: str) -> None:
        self.metadata.write_text(json.dumps(self.records), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, message):
            load_documents(self.data)

    def test_original_snapshot(self) -> None:
        documents = load_documents(self.data)
        self.assertEqual(len(documents), 25)
        self.assertEqual(Counter(d.department for d in documents),
                         {name: 5 for name in DEPARTMENTS})
        for doc, record in zip(documents, self.records, strict=True):
            self.assertIsInstance(doc, Document)
            self.assertEqual(doc.metadata, record)
            self.assertEqual(doc.document_id, record["document_id"])
            self.assertEqual(doc.title, record["title"])
            self.assertEqual(doc.department, record["department"])
            self.assertEqual(doc.content.encode(), (self.data / record["relative_path"]).read_bytes())

    def test_missing_file(self) -> None:
        self.path.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "Missing Markdown"):
            load_documents(self.data)

    def test_empty_file(self) -> None:
        self.path.write_bytes(b" \n")
        self.assert_invalid("Empty document")

    def test_changed_bytes(self) -> None:
        self.path.write_bytes(self.path.read_bytes() + b"\n")
        self.assert_invalid("SHA-256 mismatch")

    def test_invalid_encoding(self) -> None:
        self.path.write_bytes(b"\xff")
        self.first["sha256"] = sha256(b"\xff").hexdigest()
        self.assert_invalid("Invalid UTF-8")

    def test_duplicate_id(self) -> None:
        self.records[1]["document_id"] = self.first["document_id"]
        self.assert_invalid("Duplicate document ID")

    def test_duplicate_path(self) -> None:
        self.records[1]["relative_path"] = self.first["relative_path"]
        self.assert_invalid("Duplicate file path")

    def test_required_fields(self) -> None:
        for key in ("document_id", "title", "department", "relative_path",
                    "category", "source_url", "access_groups", "sha256"):
            with self.subTest(key=key):
                original = self.first.pop(key)
                self.assert_invalid(key)
                self.first[key] = original

    def test_invalid_groups(self) -> None:
        self.first["access_groups"] = "employee"
        self.assert_invalid("access_groups")

    def test_invalid_department(self) -> None:
        self.first["department"] = "unknown"
        self.assert_invalid("invalid department")

    def test_wrong_total(self) -> None:
        self.records.pop()
        self.assert_invalid("exactly 25")

    def test_unbalanced_departments(self) -> None:
        self.first["department"] = self.records[-1]["department"]
        self.assert_invalid("Expected 5")

    def test_swapped_departments(self) -> None:
        last = self.records[-1]
        self.first["department"], last["department"] = last["department"], self.first["department"]
        self.assert_invalid("folder mismatch")

    def test_unsafe_paths(self) -> None:
        for path in (str(self.path), "knowledge_base/../outside.md",
                     "../evaluation/golden_dataset.json", "knowledge_base/hr/file.json"):
            with self.subTest(path=path):
                self.first["relative_path"] = path
                self.assert_invalid("inside knowledge_base")

    def test_symlink_escape(self) -> None:
        outside = self.path.rename(self.data / self.path.name)
        self.path.symlink_to(outside)
        self.assert_invalid("inside knowledge_base")

    def test_unlisted_markdown(self) -> None:
        shutil.copyfile(self.path, self.path.with_name("extra.md"))
        self.assert_invalid("do not match")
