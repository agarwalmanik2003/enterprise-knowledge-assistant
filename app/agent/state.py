"""Checkpoint data only. Runtime clients are injected into the graph."""

from typing import TypedDict


class AgentState(TypedDict, total=False):
    session_id: str
    user_id: str
    question_id: str
    original_question: str
    current_query: str
    queries: list[str]
    department: str | None
    authorized_groups: list[str]
    rag_attempt_count: int
    current_answer: str
    current_citations: list[dict]
    answer_status: str
    answer_type: str
    conversation_history: list[dict]
    attempt_history: list[dict]
    retrieved_chunk_ids: list[str]
    previously_seen_chunk_ids: list[str]
    evidence: list[dict]
    user_feedback: list[dict]
    dissatisfaction_reason: str
    clarification_question: str
    clarification_response: str
    workflow_status: str
    fallback_used: bool
    ticket_id: str | None
    ticket: dict
    action: str
    event_id: str
