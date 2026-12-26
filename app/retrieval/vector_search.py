from pgvector.psycopg import register_vector
from psycopg import Connection

from app.embeddings.embedder import EmbeddingModel
from .models import ELIGIBLE, FIELDS, SearchResult


def vector_search(conn: Connection, model: EmbeddingModel, query: str, groups: list[str],
                  department: str | None = None, limit: int = 20) -> list[SearchResult]:
    if not groups or not query.strip():
        return []
    params = dict(groups=groups, department=department, model=model.settings.model, limit=limit)
    mismatch = conn.execute("SELECT 1 " + ELIGIBLE +
                            " AND c.embedding_model <> %(model)s LIMIT 1", params).fetchone()
    if mismatch:
        raise ValueError("Eligible embeddings differ from the configured model.")
    register_vector(conn)
    params["vector"] = model.embed_query(query)
    rows = conn.execute("SELECT " + FIELDS + ", 1 - (c.embedding <=> %(vector)s) AS score "
                        + ELIGIBLE + """
        AND c.embedding_model = %(model)s
        ORDER BY score DESC, c.chunk_id LIMIT %(limit)s
    """, params)
    return [SearchResult(*row[:-1], vector_similarity=row[-1]) for row in rows]
