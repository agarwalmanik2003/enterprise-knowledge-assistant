"""Database operations. The caller owns the transaction."""

from math import isclose

import numpy as np
from psycopg import Connection
from psycopg.types.json import Jsonb

from app.embeddings.embedder import EmbeddedChunk
from app.ingestion.loader import Document


def upsert_documents(conn: Connection, documents: list[Document]) -> None:
    rows = []
    for doc in documents:
        meta = doc.metadata
        rows.append((doc.document_id, doc.title, doc.department, meta.get("category"),
                     meta["source_url"], meta["access_groups"], meta["sha256"], Jsonb(meta)))
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO documents
                (document_id,title,department,category,source_url,access_groups,sha256,metadata)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (document_id) DO UPDATE SET
                title=excluded.title, department=excluded.department, category=excluded.category,
                source_url=excluded.source_url, access_groups=excluded.access_groups,
                sha256=excluded.sha256, metadata=excluded.metadata, updated_at=now()
        """, rows)


def upsert_chunks(conn: Connection, records: list[EmbeddedChunk]) -> None:
    rows = []
    for record in records:
        c = record.chunk
        metadata = {**c.metadata, "char_start": c.char_start, "char_end": c.char_end}
        rows.append((c.chunk_id, c.document_id, c.chunk_index, c.content, c.heading_path,
                     c.token_count, c.line_start, c.line_end,
                     np.asarray(record.embedding, dtype=np.float32), record.model,
                     record.input_sha256, Jsonb(metadata)))
    with conn.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO chunks
                (chunk_id,document_id,chunk_index,content,heading_path,token_count,line_start,
                 line_end,embedding,embedding_model,embedding_input_hash,metadata)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (chunk_id) DO UPDATE SET
                document_id=excluded.document_id, chunk_index=excluded.chunk_index,
                content=excluded.content, heading_path=excluded.heading_path,
                token_count=excluded.token_count, line_start=excluded.line_start,
                line_end=excluded.line_end, embedding=excluded.embedding,
                embedding_model=excluded.embedding_model,
                embedding_input_hash=excluded.embedding_input_hash,
                metadata=excluded.metadata, updated_at=now()
        """, rows)


def get_document_count(conn: Connection) -> int:
    return conn.execute("SELECT count(*) FROM documents").fetchone()[0]


def get_chunk_count(conn: Connection) -> int:
    return conn.execute("SELECT count(*) FROM chunks").fetchone()[0]


def get_department_statistics(conn: Connection) -> list[tuple[str, int, int]]:
    return conn.execute("""
        SELECT d.department, count(DISTINCT d.document_id), count(c.chunk_id)
        FROM documents d LEFT JOIN chunks c USING (document_id)
        GROUP BY d.department ORDER BY d.department
    """).fetchall()


def reject_stale_rows(conn: Connection, documents: list[Document],
                      records: list[EmbeddedChunk]) -> None:
    """Stop before an old chunk can collide with a new position."""
    for query, expected, label in (
        ("SELECT document_id FROM documents", {d.document_id for d in documents}, "documents"),
        ("SELECT chunk_id FROM chunks", {r.chunk.chunk_id for r in records}, "chunks"),
    ):
        unexpected = {row[0] for row in conn.execute(query)} - expected
        if unexpected:
            raise ValueError(f"Found {len(unexpected)} unexpected {label}. "
                             f"Review before importing: {sorted(unexpected)[:5]}")


def verify_stored_embeddings(conn: Connection, documents: list[Document],
                             records: list[EmbeddedChunk]) -> float:
    """Compare the complete stored snapshot with the validated input before commit."""
    if get_document_count(conn) != len(documents) or get_chunk_count(conn) != len(records):
        raise ValueError("Stored counts differ from the source.")
    expected_docs = {d.document_id: d for d in documents}
    for key, *fields in conn.execute("""
        SELECT document_id,title,department,category,source_url,access_groups,sha256,metadata
        FROM documents
    """):
        doc = expected_docs[key]
        m = doc.metadata
        if fields != [doc.title, doc.department, m.get("category"), m["source_url"],
                      m["access_groups"], m["sha256"], m]:
            raise ValueError(f"Document mismatch: {key}")

    expected = {r.chunk.chunk_id: r for r in records}
    for key, vector, *fields in conn.execute("""
        SELECT chunk_id,embedding,document_id,chunk_index,content,heading_path,token_count,
               line_start,line_end,embedding_model,embedding_input_hash,metadata
        FROM chunks
    """, binary=True):
        record = expected.pop(key)
        c = record.chunk
        metadata = {**c.metadata, "char_start": c.char_start, "char_end": c.char_end}
        if fields != [c.document_id, c.chunk_index, c.content, c.heading_path, c.token_count,
                      c.line_start, c.line_end, record.model, record.input_sha256, metadata]:
            raise ValueError(f"Chunk mismatch: {key}")
        if vector.dimensions() != 384 or not np.array_equal(vector.to_numpy(), np.float32(record.embedding)):
            raise ValueError(f"Embedding mismatch: {key}")
    if expected:
        raise ValueError("Missing stored chunks.")
    similarity = conn.execute("""
        SELECT 1 - (embedding <=> embedding) FROM chunks ORDER BY chunk_id LIMIT 1
    """).fetchone()[0]
    if not isclose(similarity, 1.0, abs_tol=1e-6):
        raise ValueError("Stored vector cosine smoke test failed.")
    return similarity
