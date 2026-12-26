from psycopg import Connection
from .models import ELIGIBLE, FIELDS, SearchResult


def keyword_search(conn: Connection, query: str, groups: list[str],
                   department: str | None = None, limit: int = 20) -> list[SearchResult]:
    if not groups or not query.strip():
        return []
    rows = conn.execute("""
        WITH search AS (SELECT websearch_to_tsquery('english', %(query)s) AS q)
        SELECT """ + FIELDS + """,
        ts_rank_cd(to_tsvector('english', c.content), (SELECT q FROM search)) AS score
        """ + ELIGIBLE + """
        AND to_tsvector('english', c.content) @@ (SELECT q FROM search)
        ORDER BY score DESC, c.chunk_id LIMIT %(limit)s
    """, dict(query=query, groups=groups, department=department, limit=limit))
    return [SearchResult(*row[:-1], keyword_score=row[-1]) for row in rows]
