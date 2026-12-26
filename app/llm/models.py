"""The provider supplies source labels only. Python owns citation details."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

Status = Literal["answered", "insufficient_evidence", "clarification_required"]


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    answer: str
    status: Status
    citations: list[str]
    clarification_question: str | None


@dataclass(frozen=True)
class Citation:
    source_id: str
    chunk_id: str
    document_id: str
    title: str
    department: str
    heading_path: list[str]
    source_url: str
    line_start: int
    line_end: int


@dataclass
class AnswerResult:
    answer: str
    status: Status
    citations: list[Citation]
    clarification_question: str | None
    model_name: str
    retrieved_chunk_ids: list[str]
    latency: float
    token_usage: dict[str, int] | None = None
    retrieval_latency: float = 0.0
    answer_type: Literal["knowledge_base"] = "knowledge_base"
