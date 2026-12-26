"""Measure the top five returned chunks without using answers or department labels."""

import json
from pathlib import Path
from statistics import mean
from time import perf_counter

from app.retrieval.models import SearchResult
from app.retrieval.retriever import retrieve


def metrics(case: dict, hits: list[SearchResult]) -> tuple[float, int, float, int]:
    expected = set(case["expected_document_ids"])
    documents = [r.document_id for r in hits[:5]]
    matched = expected.intersection(documents)
    reciprocal = next((1 / rank for rank, key in enumerate(documents, 1)
                       if key in expected), 0.0)
    evidence = False
    for result in hits[:5]:
        for source in case["expected_sources"]:
            if result.document_id != source["document_id"]:
                continue
            anchor = source.get("anchor_line")
            if anchor is not None:
                evidence |= result.line_start <= anchor <= result.line_end
            else:
                evidence |= (result.line_start <= source["line_end"]
                             and result.line_end >= source["line_start"])
    return len(matched) / len(expected), int(bool(matched)), reciprocal, int(evidence)


def main() -> None:
    cases = json.loads(Path(__file__).with_name("golden_dataset.json").read_text())
    print(f"{len(cases)} questions | recall hit MRR evidence mean_ms")
    for mode, rerank in [("vector", False), ("keyword", False), ("hybrid", False), ("hybrid", True)]:
        def search(case: dict) -> list[SearchResult]:
            return retrieve(case["question"], [case["user_role"]], mode=mode, use_reranker=rerank)

        search(cases[0])  # Exclude one warm-up call per strategy.
        rows = []
        for case in cases:
            start = perf_counter()
            hits = search(case)
            elapsed = (perf_counter() - start) * 1000
            rows.append((*metrics(case, hits), elapsed))
        print(mode, "reranked" if rerank else "", *(f"{mean(col):.4f}" for col in zip(*rows)),
              flush=True)


if __name__ == "__main__":
    main()
