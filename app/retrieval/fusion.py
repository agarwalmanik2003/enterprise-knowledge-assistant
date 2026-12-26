from dataclasses import replace
from .models import SearchResult


def fuse(vector: list[SearchResult], keyword: list[SearchResult], k: int = 60) -> list[SearchResult]:
    if k < 0:
        raise ValueError("RRF k must be nonnegative.")
    merged: dict[str, SearchResult] = {}
    for ranking in (vector, keyword):
        seen: set[str] = set()
        for result in ranking:
            key = result.chunk_id
            if key in seen:
                continue
            seen.add(key)
            if key not in merged:
                merged[key] = replace(result, fusion_score=0.0)
            item = merged[key]
            if result.keyword_score is not None:
                item.keyword_score = result.keyword_score
            if result.vector_similarity is not None:
                item.vector_similarity = result.vector_similarity
            item.fusion_score = (item.fusion_score or 0) + 1 / (k + len(seen))
    return sorted(merged.values(), key=lambda r: (-(r.fusion_score or 0), r.chunk_id))
