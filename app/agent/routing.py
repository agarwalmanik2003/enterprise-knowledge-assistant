"""Deterministic transitions. No model controls the attempt counter."""

from .state import AgentState
from .fallback import eligible


def after_feedback(state: AgentState) -> str:
    if state["action"] == "yes":
        return "resolve_question"
    if state["action"] == "human" or state["fallback_used"]:
        return "escalate_to_human"
    if state["rag_attempt_count"] == 3:
        return "evaluate_fallback"
    return "rewrite_query"


def retrieval_node(state: AgentState) -> str:
    return ("direct_rag", "corrective_rag", "advanced_rag")[state["rag_attempt_count"]]


def after_plan(state: AgentState) -> str:
    if state["workflow_status"] == "awaiting_clarification":
        return "collect_clarification"
    return retrieval_node(state)


def after_clarification(state: AgentState) -> str:
    return "escalate_to_human" if state["action"] == "human" else retrieval_node(state)


def after_generation(state: AgentState) -> str:
    if state["workflow_status"] == "awaiting_clarification":
        return "collect_clarification"
    return "collect_feedback"


def fallback_route(state: AgentState) -> str:
    return "general_ai_fallback" if eligible(state) else "escalate_to_human"
