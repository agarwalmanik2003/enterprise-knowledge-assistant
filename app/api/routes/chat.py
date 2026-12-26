"""Translate HTTP inputs to the existing Workflow API. Routing stays in LangGraph."""

from hashlib import sha256
from time import perf_counter
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request

from app.agent.service import StartFailure, StaleFeedback
from ..auth import User
from ..dependencies import Database, PendingRequest
from ..schemas import Action, ChatResponse, Clarification, Feedback, Message, Question, Ticket

router = APIRouter(prefix="/chat")


def history(view: dict) -> list[Message]:
    messages = []
    for entry in view["conversation_history"]:
        if "question" in entry:
            messages.append(Message(role="user", text=entry["question"]))
        elif "answer" in entry:
            messages.append(Message(role="assistant", text=entry["answer"]))
        elif "feedback" in entry:
            reply = entry["feedback"]
            text = reply["action"] + (" — " + reply["reason"] if reply.get("reason") else "")
            messages.append(Message(role="user", text=text))
        elif "clarification" in entry:
            messages.append(Message(role="assistant", text=entry["clarification"]))
            messages.append(Message(role="user", text=entry["response"].get("text", "human")))
    return messages


def present(session_id: str, view: dict, start: float) -> ChatResponse:
    pending = view["request"] or {}
    kind = pending.get("kind")
    messages = history(view)
    clarification = pending["prompt"] if kind == "clarification" else None
    if clarification:
        messages.append(Message(role="assistant", text=clarification))
    status = view["workflow_status"]
    return ChatResponse(
        session_id=session_id, workflow_id=view["question_id"], question_id=view["question_id"],
        question=view["original_question"], answer=view["current_answer"] or None,
        answer_type=view["answer_type"] or None, answer_status=view["answer_status"] or None,
        citations=view["current_citations"], rag_attempt_count=view["rag_attempt_count"],
        workflow_status="failed" if status == "interrupted_by_error" else status,
        pending_action=kind, feedback_action_id=pending.get("event_id"),
        clarification_question=clarification, ticket_id=view["ticket_id"],
        ticket=view["ticket"], history=messages, latency_ms=round((perf_counter() - start)*1000, 2),
    )


def operate(store, user, body: Question | Action, key: UUID | None = None,
            kind: str = "start", reply: dict | None = None, retry: bool = False) -> ChatResponse:
    start = perf_counter()
    request_id = str(body.request_id)
    fingerprint = sha256(f"{kind}:{key}:{body.model_dump_json()}".encode()).hexdigest()
    try:
        existing = store.claim(user.session_id, request_id, fingerprint)
    except PendingRequest:
        if not (isinstance(body, Clarification) or isinstance(body, Feedback) and not body.satisfied):
            raise
        view = store.workflow.retry_failed(user, str(key), feedback_event=str(body.feedback_action_id),
                                           action="clarify" if isinstance(body, Clarification) else "no")
        store.finish(user.session_id, request_id, view["question_id"])
        return present(user.session_id, view, start)
    flow = store.workflow
    if existing:
        # Recheck current permissions even on replay. Never replay a cached answer.
        view = flow.view(user, existing)
        if view["workflow_status"] == "interrupted_by_error":
            if not retry or not isinstance(body, Question):
                raise StaleFeedback("Explicit retry required.")
            view = flow.retry_failed(user, existing, initial=True)
    elif isinstance(body, Question):
        try:
            view = flow.start(user, body.question, body.department)
        except StartFailure as exc:
            # Bind this request to the existing checkpoint even when generation fails.
            store.finish(user.session_id, request_id, exc.question_id)
            raise
    else:
        view = flow.view(user, str(key))
        pending = view["request"]
        if not pending or pending["event_id"] != str(body.feedback_action_id):
            raise HTTPException(409, "Feedback already consumed or stale. Refresh the workflow.")
        if kind != "escalate" and pending["kind"] != kind:
            raise HTTPException(400, "Unexpected action for this workflow.")
        view = flow.resume(user, str(key), pending["event_id"], reply)
    if not existing:
        store.finish(user.session_id, request_id, view["question_id"])
    return present(user.session_id, view, start)


@router.post("")
def start_chat(body: Question, request: Request, user: User, store: Database) -> ChatResponse:
    if len(body.question) > request.app.state.settings.question_limit:
        raise HTTPException(422, "Question exceeds configured limit.")
    return operate(store, user, body, retry=request.headers.get("X-Retry-Failed") == "1")


@router.get("/{workflow_id}")
def restore(workflow_id: UUID, user: User, store: Database) -> ChatResponse:
    start = perf_counter()
    return present(user.session_id, store.workflow.view(user, str(workflow_id)), start)


@router.post("/{workflow_id}/feedback")
def feedback(workflow_id: UUID, body: Feedback, request: Request,
             user: User, store: Database) -> ChatResponse:
    if len(body.reason or "") > request.app.state.settings.feedback_limit:
        raise HTTPException(422, "Feedback exceeds configured limit.")
    reply = {"action": "yes"} if body.satisfied else {"action": "no", "reason": body.reason or ""}
    return operate(store, user, body, workflow_id, "feedback", reply)


@router.post("/{workflow_id}/clarification")
def clarify(workflow_id: UUID, body: Clarification, request: Request,
            user: User, store: Database) -> ChatResponse:
    if len(body.clarification) > request.app.state.settings.feedback_limit:
        raise HTTPException(422, "Clarification exceeds configured limit.")
    return operate(store, user, body, workflow_id, "clarification",
                   {"action": "clarify", "text": body.clarification})


@router.post("/{workflow_id}/escalate")
def escalate(workflow_id: UUID, body: Action, user: User, store: Database) -> Ticket:
    result = operate(store, user, body, workflow_id, "escalate", {"action": "human"})
    if result.ticket is None:
        raise HTTPException(503, "Ticket unavailable.")
    return result.ticket
