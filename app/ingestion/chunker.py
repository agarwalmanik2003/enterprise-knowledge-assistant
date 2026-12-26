"""Split validated Markdown into exact, source-addressable excerpts."""

import json
import re
from bisect import bisect_right
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import cache
from hashlib import sha256
from statistics import mean
from typing import Any, Protocol
from urllib.request import urlopen

from markdown_it import MarkdownIt
from tokenizers import Tokenizer

from app.ingestion.loader import DATA_DIR, Document, load_documents

TOKENIZER_URL = "https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/main/tokenizer.json"
TOKENIZER_HASH = "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"
TOKENIZER_FILE = DATA_DIR.parent / ".cache/bge-small-en-v1.5.json"
OUTPUT = DATA_DIR / "processed/chunks.json"


class Encoding(Protocol):
    @property
    def offsets(self) -> list[tuple[int, int]]: ...


class TextTokenizer(Protocol):
    def encode(self, text: str, *, add_special_tokens: bool) -> Encoding: ...


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    title: str
    department: str
    content: str
    chunk_index: int
    heading_path: list[str]
    token_count: int
    line_start: int
    line_end: int
    metadata: dict[str, Any]
    char_start: int
    char_end: int


@dataclass
class Section:
    start: int
    end: int
    heading_path: list[str]
    block_starts: list[int]


@cache
def get_tokenizer() -> Tokenizer:
    """Cache only the verified tokenizer definition. Never load model weights."""
    if TOKENIZER_FILE.exists():
        raw = TOKENIZER_FILE.read_bytes()
    else:
        with urlopen(TOKENIZER_URL, timeout=30) as response:
            raw = response.read()
    if sha256(raw).hexdigest() != TOKENIZER_HASH:
        raise ValueError("Unexpected BGE tokenizer checksum. Check the tokenizer cache.")
    if not TOKENIZER_FILE.exists():
        TOKENIZER_FILE.parent.mkdir(exist_ok=True)
        TOKENIZER_FILE.write_bytes(raw)
    tokenizer = Tokenizer.from_str(raw.decode("utf-8"))
    tokenizer.no_truncation()
    tokenizer.no_padding()
    return tokenizer


def count_tokens(text: str, tokenizer: TextTokenizer | None = None) -> int:
    """Count the entire input, including the tokenizer's special tokens."""
    encoder = tokenizer or get_tokenizer()
    return len(encoder.encode(text, add_special_tokens=True).offsets)


def _line_starts(text: str) -> list[int]:
    return [0] + [match.end() for match in re.finditer(r"\r\n?|\n", text)]


def split_markdown_sections(text: str) -> list[Section]:
    """Use parser line maps for structure, retaining the original text for slicing."""
    lines = _line_starts(text)
    # A closing YAML delimiter can look like a Setext heading underline.
    # Mask front matter only in the parser input, keeping its line numbers.
    parser_text = text.replace("\r\n", "\n").replace("\r", "\n")
    front = re.match(r"---[ \t]*\n.*?^---[ \t]*(?:\n|$)", parser_text, re.M | re.S)
    if front:
        parser_text = "\n" * front[0].count("\n") + parser_text[front.end():]
    tokens = MarkdownIt("commonmark").enable("table").parse(parser_text)
    headings: list[tuple[int, str]] = []
    sections = [Section(0, len(text), [], [])]
    for index, token in enumerate(tokens):
        if token.map is None or token.level != 0 or token.nesting == -1:
            continue
        start = lines[token.map[0]]
        if token.type == "heading_open":
            level = int(token.tag[1])
            while headings and headings[-1][0] >= level:
                headings.pop()
            headings.append((level, tokens[index + 1].content))
            sections[-1].end = start
            sections.append(Section(start, len(text), [h for _, h in headings], []))
        sections[-1].block_starts.append(start)
    return [s for s in sections if text[s.start:s.end].strip()]


def _window(text: str, section: Section, start: int, budget: int,
            overlap: int, tokenizer: TextTokenizer) -> tuple[int, int]:
    """Return an exclusive end and the next start, both in source characters."""
    offsets = tokenizer.encode(text[start:section.end], add_special_tokens=False).offsets
    if len(offsets) <= budget:
        return section.end, section.end

    # Prefer whole Markdown blocks. Within large blocks prefer complete lines.
    limit = start + offsets[budget][0]
    blocks = [p for p in section.block_starts if start < p <= limit]
    end = blocks[-1] if blocks else limit
    if not blocks:
        newline = text.rfind("\n", start, limit)
        if newline >= start and text[start:newline].strip():
            end = newline + 1

    # WordPiece boundaries can change when a substring is encoded independently.
    used = tokenizer.encode(text[start:end], add_special_tokens=False).offsets
    while len(used) > budget:
        end = min(end - 1, start + used[budget][0])
        used = tokenizer.encode(text[start:end], add_special_tokens=False).offsets
    if end <= start:
        raise ValueError("Token budget too small to split this source character.")
    if not overlap or len(used) <= overlap:
        return end, end
    candidate = start + used[-overlap][0]
    # Prefer a whole trailing block over a fragment of a list or code block.
    boundary = next((p for p in blocks if candidate <= p < end), candidate)
    return end, boundary if start < boundary < end else end


def embedding_prefix(title: str, heading_path: list[str]) -> str:
    """Keep the prefix identical during budgeting and inference."""
    return "\n".join([title, *heading_path]) + "\n"


def chunk_document(document: Document, chunk_size: int = 500, overlap: int = 100,
                   tokenizer: TextTokenizer | None = None) -> list[Chunk]:
    """Chunk one document. Sizes include special tokens, overlap counts source tokens."""
    if type(chunk_size) is not int or not 1 <= chunk_size <= 512:
        raise ValueError("chunk_size must be an integer from 1 to 512.")
    if type(overlap) is not int or not 0 <= overlap < chunk_size:
        raise ValueError("overlap must be a nonnegative integer below chunk_size.")
    if not document.content.strip():
        return []
    encoder = tokenizer or get_tokenizer()
    budget = chunk_size - count_tokens("", encoder)
    if overlap >= budget:
        raise ValueError("overlap must be smaller than the available source token budget.")

    text = document.content
    lines = _line_starts(text)
    chunks: list[Chunk] = []
    for section in split_markdown_sections(text):
        prefix = embedding_prefix(document.title, section.heading_path)
        section_budget = min(budget, 512 - count_tokens(prefix, encoder))
        if section_budget <= overlap:
            raise ValueError(f"Insufficient space after headings in {document.document_id}")
        start = section.start
        covered = start
        while start < section.end:
            end, next_start = _window(text, section, start, section_budget, overlap, encoder)
            if end <= covered:
                # Drop overlap if it prevents the next block from fitting.
                start = covered
                continue
            covered = end
            content = text[start:end]
            if content.strip():
                count = count_tokens(content, encoder)
                if count > chunk_size:
                    raise ValueError(f"Token limit exceeded in {document.document_id}")
                digest = sha256(content.encode()).hexdigest()
                chunks.append(Chunk(
                    chunk_id=f"{document.document_id}:{start}:{end}:{digest}",
                    document_id=document.document_id, title=document.title,
                    department=document.department, content=content,
                    chunk_index=len(chunks), heading_path=section.heading_path.copy(),
                    token_count=count, line_start=bisect_right(lines, start),
                    line_end=bisect_right(lines, end - 1),
                    metadata=deepcopy(document.metadata), char_start=start, char_end=end,
                ))
            start = next_start
    return chunks


def chunk_documents(documents: list[Document], chunk_size: int = 500, overlap: int = 100,
                    tokenizer: TextTokenizer | None = None) -> list[Chunk]:
    chunks: list[Chunk] = []
    seen: set[str] = set()
    for document in documents:
        if document.document_id in seen:
            raise ValueError(f"Duplicate document ID: {document.document_id}")
        seen.add(document.document_id)
        parts = chunk_document(document, chunk_size, overlap, tokenizer)
        if not parts:
            raise ValueError(f"No chunks for {document.document_id}")
        chunks.extend(parts)
    return chunks


def main() -> None:
    documents = load_documents()
    chunks = chunk_documents(documents)
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_text(json.dumps([asdict(c) for c in chunks], ensure_ascii=False, indent=2)
                      + "\n", encoding="utf-8")
    print(f"Documents: {len(documents)} | Chunks: {len(chunks)} | All documents covered")
    for department, total in sorted(Counter(c.department for c in chunks).items()):
        print(f"  {department}: {total}")
    counts = [c.token_count for c in chunks]
    print(f"Tokens: min {min(counts)}, max {max(counts)}, average {mean(counts):.2f}")
    print("Exported data/processed/chunks.json. Sample:")
    print(json.dumps(asdict(chunks[0]), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
