"""Load and validate the local GitLab Markdown snapshot in memory."""

import json
import sys
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEPARTMENTS = ("engineering", "finance", "hr", "it_support", "accounts")
PER_DEPARTMENT = 5
TOTAL = len(DEPARTMENTS) * PER_DEPARTMENT
TEXT_FIELDS = ("document_id", "title", "department", "relative_path",
               "source_url", "category", "sha256")


@dataclass
class Document:
    document_id: str
    title: str
    department: str
    content: str
    metadata: dict[str, Any]


def _validate_metadata(record: dict[str, Any], number: int) -> None:
    """Check required fields before using a record to locate a file."""
    if not isinstance(record, dict):
        raise ValueError(f"Record {number}: expected a JSON object.")
    for key in TEXT_FIELDS:
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Record {number}: missing or invalid {key}.")
    groups = record.get("access_groups")
    if not isinstance(groups, list) or not groups or not all(
        isinstance(group, str) and group.strip() for group in groups
    ):
        raise ValueError(f"Record {number}: missing or invalid access_groups.")
    if record["department"] not in DEPARTMENTS:
        raise ValueError(f"Record {number}: invalid department.")


def _resolve_path(root: Path, relative_path: str) -> Path:
    """Resolve data-relative paths and check the destination after symlinks."""
    relative = Path(relative_path)
    if relative.is_absolute() or relative.parts[:1] != ("knowledge_base",) or ".." in relative.parts:
        raise ValueError(f"Expected a relative path inside knowledge_base: {relative}")
    path = (root.parent / relative).resolve()
    if not path.is_relative_to(root) or path.suffix != ".md" or relative.suffix != ".md":
        raise ValueError(f"Expected a Markdown file inside knowledge_base: {relative}")
    if not path.is_file():
        raise FileNotFoundError(f"Missing Markdown file: {relative}")
    return path


def _read_markdown(path: Path, expected_hash: str) -> str:
    """Hash the exact bytes on disk, preserving line endings when decoding."""
    raw = path.read_bytes()
    if not raw.strip():
        raise ValueError(f"Empty document: {path.name}")
    if sha256(raw).hexdigest() != expected_hash.lower():
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Invalid UTF-8: {path.name}") from error
    if not content.strip():
        raise ValueError(f"Empty document: {path.name}")
    return content


def load_documents(data_dir: Path = DATA_DIR) -> list[Document]:
    """Return all documents in metadata order only if the entire snapshot passes."""
    data_dir = data_dir.resolve()
    root = data_dir / "knowledge_base"
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a local knowledge_base directory.")
    records = json.loads((data_dir / "metadata.json").read_text(encoding="utf-8"))
    if not isinstance(records, list) or len(records) != TOTAL:
        raise ValueError(f"Expected exactly {TOTAL} metadata records.")

    documents: list[Document] = []
    ids: set[str] = set()
    paths: set[Path] = set()
    for number, record in enumerate(records, start=1):
        _validate_metadata(record, number)
        document_id = record["document_id"]
        department = record["department"]
        path = _resolve_path(root, record["relative_path"])
        if document_id in ids:
            raise ValueError(f"Duplicate document ID: {document_id}")
        if path in paths:
            raise ValueError(f"Duplicate file path: {path.name}")
        ids.add(document_id)
        paths.add(path)
        content = _read_markdown(path, record["sha256"])
        documents.append(Document(document_id, record["title"], department, content, record))

    counts = Counter(doc.department for doc in documents)
    for department in DEPARTMENTS:
        if counts[department] != PER_DEPARTMENT:
            raise ValueError(f"Expected {PER_DEPARTMENT} documents for {department}, "
                             f"found {counts[department]}.")
    for doc in documents:
        if Path(doc.metadata["relative_path"]).parts[1] != doc.department:
            raise ValueError(f"Department folder mismatch: {doc.document_id}")
    if paths != set(root.rglob("*.md")):
        raise ValueError("Markdown files on disk do not match metadata.json.")
    return documents


def main() -> int:
    """Print a validation summary and return a shell exit code."""
    try:
        documents = load_documents()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        return 1

    print(f"Loaded {len(documents)} documents")
    counts = Counter(doc.department for doc in documents)
    for department in DEPARTMENTS:
        print(f"  {department}: {counts[department]}")
    print("Validation passed: metadata, unique IDs and paths, Markdown files, "
          "UTF-8, SHA-256 and department counts.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
