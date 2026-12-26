"""One permission-aware retrieval followed by at most one generation attempt."""

import argparse
from functools import cache
from time import perf_counter

from app.llm.answer_generator import AnswerGenerator, InvalidAnswer
from app.llm.groq_client import GroqFailure
from app.llm.models import AnswerResult
from app.retrieval.retriever import retrieve


@cache
def _generator() -> AnswerGenerator:
    return AnswerGenerator()


def answer_question(question: str, authorized_groups: list[str] | None,
                    department: str | None = None, top_k: int = 5, *,
                    generator: AnswerGenerator | None = None) -> AnswerResult:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("A nonempty question is required.")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k must be positive.")
    groups = {g.strip() for g in authorized_groups if isinstance(g, str) and g.strip()} if isinstance(
        authorized_groups, list) else set()
    start = perf_counter()
    hits = retrieve(question, sorted(groups), department, top_k,
                    mode="hybrid", use_reranker=True) if groups else []
    authorized = []
    for hit in hits:
        # Retriever projects current document permissions into metadata.
        allowed = hit.metadata.get("access_groups")
        if isinstance(allowed, list) and any(group in allowed for group in groups):
            if department is None or department == hit.department:
                authorized.append(hit)
    elapsed = perf_counter() - start
    result = (generator or _generator()).generate_answer(question, authorized)
    result.retrieval_latency = elapsed
    return result


def display(question: str, result: AnswerResult) -> None:
    print(f"Question: {question}\nStatus: {result.status}\nAnswer: {result.answer}")
    if result.clarification_question:
        print(f"Clarification: {result.clarification_question}")
    for c in result.citations:
        print(f"[{c.source_id}] {c.document_id} {c.title} | {' > '.join(c.heading_path)} "
              f"| lines {c.line_start}-{c.line_end} | {c.source_url}")
    print(f"Model: {result.model_name} | retrieval {result.retrieval_latency:.3f}s "
          f"| generation {result.latency:.3f}s")
    if result.token_usage:
        print(f"Tokens: {result.token_usage}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Single grounded attempt with simulated groups")
    parser.add_argument("--question", required=True)
    parser.add_argument("--groups", required=True, nargs="+")
    parser.add_argument("--department")
    parser.add_argument("--top-k", type=int, default=5)
    args = parser.parse_args()
    try:
        result = answer_question(args.question, args.groups, args.department, args.top_k)
    except (GroqFailure, InvalidAnswer) as exc:
        parser.exit(1, f"{exc}\n")
    except Exception:
        parser.exit(1, "Check question, configuration, retrieval and model availability.\n")
    display(args.question, result)


if __name__ == "__main__":
    main()
