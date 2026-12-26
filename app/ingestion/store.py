"""Validate an existing Phase 5 export and persist it in one transaction."""

import json
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import numpy as np
import psycopg
from pgvector.psycopg import register_vector

from app.config import load_embedding_settings
from app.database import repository as repo
from app.database.connection import get_connection
from app.database.init_db import check_schema
from app.embeddings.embedder import OUTPUT, EmbeddedChunk, embedding_text, validate_vector
from app.ingestion.chunker import Chunk, chunk_documents
from app.ingestion.loader import Document, load_documents


def read_embeddings(chunks: list[Chunk], model: str, path: Path = OUTPUT) -> list[EmbeddedChunk]:
    """Match by ID, independent of JSON order. Never invoke model inference."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or len(rows) != len(chunks) or not chunks:
        raise ValueError("Expected one exported embedding per current chunk.")
    remaining = {chunk.chunk_id: chunk for chunk in chunks}
    records = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("chunk"), dict):
            raise ValueError("Malformed embedding record.")
        key = row["chunk"].get("chunk_id")
        if not isinstance(key, str) or key not in remaining:
            raise ValueError(f"Duplicate or unexpected chunk: {key}")
        chunk = remaining.pop(key)
        if row["chunk"] != asdict(chunk):
            raise ValueError(f"Stale content or metadata: {key}")
        digest = sha256(embedding_text(chunk).encode("utf-8")).hexdigest()
        if row.get("model") != model or row.get("input_sha256") != digest:
            raise ValueError(f"Wrong model or input hash: {key}")
        values = row.get("embedding")
        if (row.get("dimension") != 384 or not isinstance(values, list)
                or len(values) != 384 or any(type(x) not in (float, int) for x in values)):
            raise ValueError(f"Expected 384 numeric components: {key}")
        validate_vector(np.asarray(values, dtype=np.float32))
        records.append(EmbeddedChunk(chunk, values, model, 384, digest))
    return records


def persist(conn: psycopg.Connection, documents: list[Document],
            records: list[EmbeddedChunk]) -> float:
    """Serialize writers while checking stale IDs and verifying the upserts."""
    with conn.transaction():
        check_schema(conn)
        register_vector(conn)
        conn.execute("LOCK TABLE documents, chunks IN SHARE ROW EXCLUSIVE MODE")
        repo.reject_stale_rows(conn, documents, records)
        repo.upsert_documents(conn, documents)
        repo.upsert_chunks(conn, records)
        return repo.verify_stored_embeddings(conn, documents, records)


def main() -> int:
    try:
        documents = load_documents()
        chunks = chunk_documents(documents)
        records = read_embeddings(chunks, load_embedding_settings().model)
        with get_connection() as conn:
            similarity = persist(conn, documents, records)
            stats = repo.get_department_statistics(conn)
    except psycopg.Error as exc:
        print(f"Import failed. Check connection, schema and privileges. SQLSTATE {exc.sqlstate}",
              file=sys.stderr)
    except (ValueError, OSError, OverflowError) as exc:
        print(f"Import failed: {exc}", file=sys.stderr)
    else:
        print(f"Verified {len(documents)} documents and {len(records)} vectors (384 dimensions).")
        for department, count, total in stats:
            print(f"{department}: {count} documents, {total} chunks")
        print(f"Stored vector self-similarity: {similarity:.6f}")
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
