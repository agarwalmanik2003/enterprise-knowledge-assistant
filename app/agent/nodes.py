"""Node functions return state changes. Only feedback.py contains interrupts."""

from dataclasses import asdict
from itertools import zip_longest
from uuid import uuid4

from app.llm.answer_generator import AnswerGenerator
from app.retrieval.models import SearchResult
from app.retrieval.retriever import retrieve
from .fallback import guidance
from .query_rewriter import rewrite
from .state import AgentState

# vector, keyword, rerank, final
LIMITS = [(20, 20, 10, 5), (30, 30, 15, 7), (40, 40, 20, 8)]


def initialize_question(state: AgentState) -> dict:
    question = state["original_question"]
    return dict(rag_attempt_count=0, current_query=question, queries=[question],
                current_answer="", current_citations=[], answer_status="", answer_type="",
                attempt_history=[], conversation_history=[{"question": question}],
                user_feedback=[], dissatisfaction_reason="", evidence=[],
                previously_seen_chunk_ids=[], retrieved_chunk_ids=[], ticket_id=None,
                clarification_question="", clarification_response="", action="",
                fallback_used=False, workflow_status="processing")


def clarify(question: str) -> dict:
    return dict(clarification_question=question, event_id=str(uuid4()),
                workflow_status="awaiting_clarification")


def record(state: AgentState, answer: str, status: str, citations: list[dict],
           general: bool = False) -> dict:
    number = state["rag_attempt_count"] + (0 if general else 1)
    kind = "general_ai" if general else "knowledge_base"
    entry = dict(attempt=number, type=kind, status=status, answer=answer,
                 documents=sorted({c["document_id"] for c in citations}),
                 citations=citations, queries=[] if general else state["queries"],
                 chunks=[] if general else state["retrieved_chunk_ids"])
    return dict(current_answer=answer, answer_type=kind, answer_status=status,
                current_citations=citations, rag_attempt_count=number,
                attempt_history=state["attempt_history"] + [entry],
                conversation_history=state["conversation_history"] + [dict(answer=answer)],
                fallback_used=general, event_id=str(uuid4()), workflow_status="awaiting_feedback")


class Nodes:
    def __init__(self, tickets, generator: AnswerGenerator | None = None,
                 search=retrieve, max_subqueries: int = 3):
        if not 1 <= max_subqueries <= 5:
            raise ValueError("Choose 1 to 5 subqueries.")
        self.tickets = tickets
        self.generator = generator or AnswerGenerator()
        self.search = search
        self.maximum = max_subqueries

    def plan(self, state: AgentState) -> dict:
        plan = rewrite(state, self.generator.client, self.maximum)
        update = dict(queries=plan.queries, current_query=plan.queries[0])
        if plan.clarification and plan.clarification.strip() and not state["clarification_response"]:
            update.update(clarify(plan.clarification))
        return update

    def fetch(self, state: AgentState) -> dict:
        vector, keyword, rerank, final = LIMITS[state["rag_attempt_count"]]
        groups = state["authorized_groups"]
        department = state["department"]
        seen = set(state["previously_seen_chunk_ids"])
        batches = []
        for query in state["queries"]:
            if state["clarification_response"]:
                query += " " + state["clarification_response"]
            hits = self.search(query, groups, department=department, top_k=final, vector_k=vector,
                               keyword_k=keyword, rerank_k=rerank, mode="hybrid",
                               use_reranker=True, seen_chunk_ids=seen)
            batches.append([asdict(hit) for hit in hits])

        # Round-robin keeps one subquestion from taking the entire context.
        # Include the prior authorized selection, with fresh hits taking priority.
        selected = {}
        if state["evidence"]:
            batches.append(state["evidence"])
        for row in zip_longest(*batches):
            for hit in row:
                if not hit or (department and hit["department"] != department):
                    continue
                allowed = hit["metadata"].get("access_groups")
                if isinstance(allowed, list) and any(g in allowed for g in groups):
                    selected.setdefault(hit["chunk_id"], hit)
        ids = list(selected)[:final]
        return dict(evidence=[selected[key] for key in ids], retrieved_chunk_ids=ids,
                    previously_seen_chunk_ids=sorted(seen.union(ids)),
                    workflow_status="processing")

    def generate(self, state: AgentState) -> dict:
        history = state["attempt_history"]
        # Limit quoted model prose only. Full answers stay in the checkpoint.
        previous = "\n".join(
            f"Attempt {a['attempt']}: {a['answer'][:240]}" + ("…" if len(a["answer"]) > 240 else "")
            for a in history
        )
        concerns = [" ".join(filter(None, (f.get("category"), f.get("reason"))))
                    for f in state["user_feedback"]]
        result = self.generator.generate_answer(
            state["original_question"], [SearchResult(**row) for row in state["evidence"]],
            previous_answer=previous or None, original_question=state["original_question"],
            dissatisfaction_reason="\n".join(concerns).strip() or None,
            clarification=state["clarification_response"] or None)
        if result.status == "clarification_required":
            if not state["clarification_response"]:
                return clarify(result.clarification_question)
            return record(state, "The evidence remains insufficient after clarification.",
                          "insufficient_evidence", [])
        return record(state, result.answer, result.status, [asdict(c) for c in result.citations])

    def general(self, state: AgentState) -> dict:
        answer = guidance(state, self.generator.client)
        return record(state, answer, "answered", [], general=True)

    def escalate(self, state: AgentState) -> dict:
        ticket = self.tickets(state)
        return dict(ticket=ticket, ticket_id=ticket["ticket_id"], workflow_status="escalated")
