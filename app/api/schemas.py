"""Public HTTP types. No checkpoint data or retrieval prompts cross this boundary."""

from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool

Department = Literal["engineering", "finance", "hr", "it_support", "accounts"]
Profile = Literal["employee", "engineering", "finance", "hr", "it_support", "accounts"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class DemoSession(Input):
    profile: Profile


class SessionResponse(BaseModel):
    session_id: UUID
    session_token: str = Field(repr=False)
    profile: Profile
    display_name: str
    demo: Literal[True] = True


class Question(Input):
    request_id: UUID
    question: str = Field(min_length=1, max_length=2000)
    department: Department | None = None


class Action(Input):
    request_id: UUID
    feedback_action_id: UUID


class Feedback(Action):
    satisfied: StrictBool
    reason: str | None = Field(default=None, max_length=1500)


class Clarification(Action):
    clarification: str = Field(min_length=1, max_length=1500)


class Citation(BaseModel):
    source_id: str
    document_id: str
    chunk_id: str
    title: str
    department: Department
    heading_path: list[str]
    source_url: str
    line_start: int
    line_end: int


class Message(BaseModel):
    role: Literal["assistant", "user"]
    text: str


class Ticket(BaseModel):
    ticket_id: UUID
    question_id: UUID
    assigned_department: Department | None
    status: Literal["simulated_open", "simulated_triage"]
    escalation_reason: str
    rag_attempt_count: int
    simulated: Literal[True] = True
    confirmation: str = "Simulated support request recorded. No real team was contacted."


class TicketDetails(Ticket):
    """Only ticket reads include the database creation time."""
    created_at: AwareDatetime


class ChatResponse(BaseModel):
    session_id: UUID
    workflow_id: UUID
    question_id: UUID
    question: str
    answer: str | None
    answer_type: Literal["knowledge_base", "general_ai"] | None
    answer_status: Literal["answered", "insufficient_evidence", "clarification_required"] | None
    citations: list[Citation]
    rag_attempt_count: int
    max_rag_attempts: Literal[3] = 3
    workflow_status: Literal["awaiting_feedback", "awaiting_clarification", "resolved",
                             "escalated", "failed"]
    pending_action: Literal["feedback", "clarification"] | None
    feedback_action_id: UUID | None
    clarification_question: str | None
    ticket_id: UUID | None
    ticket: Ticket | None
    history: list[Message]
    latency_ms: float


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    postgresql: bool
    pgvector: bool
    workflow_ready: bool
    groq_configured: bool
