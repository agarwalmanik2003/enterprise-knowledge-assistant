from dataclasses import dataclass
from typing import Any


@dataclass
class SearchResult:
    chunk_id: str
    document_id: str
    title: str
    department: str
    content: str
    heading_path: list[str]
    source_url: str
    line_start: int
    line_end: int
    metadata: dict[str, Any]
    vector_similarity: float | None = None
    keyword_score: float | None = None
    fusion_score: float | None = None
    reranker_score: float | None = None


# Both search paths must use the same parent document permissions.
FIELDS = """
    c.chunk_id, c.document_id, d.title, d.department, c.content,
    coalesce(c.heading_path, ARRAY[]::text[]), d.source_url, c.line_start, c.line_end,
    c.metadata || jsonb_build_object('access_groups', d.access_groups)
"""
ELIGIBLE = """
    FROM chunks c JOIN documents d USING (document_id)
    WHERE d.access_groups && %(groups)s::text[]
      AND (%(department)s::text IS NULL OR d.department = %(department)s)
"""
