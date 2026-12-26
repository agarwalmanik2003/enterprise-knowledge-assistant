"""Reusable permission-filtered retrieval and command-line inspection."""

import argparse
from functools import cache
from time import perf_counter

from app.database.connection import get_connection
from app.embeddings.embedder import EmbeddingModel
from .fusion import fuse
from .keyword_search import keyword_search
from .models import SearchResult
from .reranker import Reranker
from .vector_search import vector_search


@cache
def _embedder() -> EmbeddingModel:
    return EmbeddingModel()


@cache
def _reranker() -> Reranker:
    return Reranker()


def retrieve(query: str, authorized_groups: list[str] | None = None,
             department: str | None = None, top_k: int = 5, vector_k: int = 20,
             keyword_k: int = 20, rerank_k: int = 10, use_reranker: bool = True,
             mode: str = "hybrid", seen_chunk_ids: set[str] | None = None,
             rrf_k: int = 60) -> list[SearchResult]:
    if not isinstance(query, str) or not query.strip():
        raise ValueError("A nonempty query is required.")
    if mode not in ("vector", "keyword", "hybrid"):
        raise ValueError("Unknown retrieval mode.")
    if any(type(k) is not int or k < 1 for k in (top_k, vector_k, keyword_k, rerank_k)):
        raise ValueError("Retrieval limits must be positive integers.")
    if not authorized_groups or isinstance(authorized_groups, str):
        return []
    groups = [g.strip() for g in authorized_groups if isinstance(g, str) and g.strip()]
    if not groups:
        return []
    with get_connection() as conn:
        semantic = (vector_search(conn, _embedder(), query, groups, department, vector_k)
                    if mode != "keyword" else [])
        lexical = (keyword_search(conn, query, groups, department, keyword_k)
                   if mode != "vector" else [])
    results = fuse(semantic, lexical, rrf_k) if mode == "hybrid" else semantic + lexical
    if seen_chunk_ids:
        # Move seen evidence down two positions without removing it.
        positions = {r.chunk_id: i for i, r in enumerate(results)}
        results.sort(key=lambda r: positions[r.chunk_id] + 2.5 * (r.chunk_id in seen_chunk_ids))
    if use_reranker and results:
        results = _reranker().rerank(query, results[:rerank_k])
    return results[:top_k]


def main() -> None:
    parser = argparse.ArgumentParser(description="Search using simulated PoC groups.")
    parser.add_argument("--query", required=True)
    parser.add_argument("--groups", nargs="+", required=True)
    parser.add_argument("--department")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--mode", choices=["vector", "keyword", "hybrid"], default="hybrid")
    parser.add_argument("--rerank", action=argparse.BooleanOptionalAction, default=True)
    args = parser.parse_args()
    start = perf_counter()
    results = retrieve(args.query, args.groups, args.department, args.top_k,
                       mode=args.mode, use_reranker=args.rerank)
    print(f"{len(results)} results in {perf_counter() - start:.3f}s")
    for rank, r in enumerate(results, 1):
        print(f"\n{rank}. {r.document_id} {r.title} ({r.department}) | {r.chunk_id}")
        print(" > ".join(r.heading_path))
        print(f"cosine={r.vector_similarity} lexical={r.keyword_score} "
              f"RRF={r.fusion_score} reranker={r.reranker_score}")
        print(f"{r.source_url} lines {r.line_start}-{r.line_end}\n{r.content}")


if __name__ == "__main__":
    main()
