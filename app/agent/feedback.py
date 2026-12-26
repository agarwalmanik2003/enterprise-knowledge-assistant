"""Validate payloads before consuming an interrupt."""

from langgraph.types import interrupt
from .state import AgentState

CATEGORIES = ("incomplete", "incorrect", "unclear", "not_relevant", "more_steps", "other")


def validate(payload: dict, kind: str) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("Expected a feedback object.")
    action = payload.get("action")
    if action == "human" or (kind == "feedback" and action == "yes"):
        if set(payload) == {"action"}:
            return payload.copy()
    elif kind == "feedback" and action == "no":
        category = payload.get("category")
        reason = payload.get("reason", "")
        if (set(payload) <= {"action", "category", "reason"}
                and (category is None or category in CATEGORIES)
                and isinstance(reason, str) and len(reason) <= 1500):
            return dict(action="no", reason=reason.strip(), category=category)
    elif kind == "clarification" and action == "clarify":
        text = payload.get("text")
        if set(payload) == {"action", "text"} and isinstance(text, str) and 0 < len(text.strip()) <= 1500:
            return dict(action=action, text=text.strip())
    raise ValueError("Invalid action or unexpected feedback fields.")


def collect_feedback(state: AgentState) -> dict:
    reply = interrupt(dict(kind="feedback", event_id=state["event_id"],
                           prompt="Are you satisfied?", categories=list(CATEGORIES)))
    reason = " ".join(filter(None, [reply.get("category"), reply.get("reason")]))
    return dict(action=reply["action"], dissatisfaction_reason=reason,
                user_feedback=state["user_feedback"] + [reply],
                conversation_history=state["conversation_history"] + [dict(feedback=reply)],
                workflow_status="processing")


def collect_clarification(state: AgentState) -> dict:
    reply = interrupt(dict(kind="clarification", event_id=state["event_id"],
                           prompt=state["clarification_question"]))
    return dict(action=reply["action"], clarification_response=reply.get("text", ""),
                conversation_history=state["conversation_history"] + [
                    dict(clarification=state["clarification_question"], response=reply)],
                workflow_status="processing")
