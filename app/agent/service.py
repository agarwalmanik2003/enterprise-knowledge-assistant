"""A trusted caller supplies identity and groups separately from user feedback."""

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from threading import RLock
from uuid import UUID, uuid4

from langgraph.types import Command

from app.database.connection import get_connection
from app.llm.answer_generator import InvalidAnswer
from app.llm.groq_client import GroqOutputRejected, GroqRateLimit
from .checkpoints import configure, thread_lock
from .escalation import TOPICS, save_ticket
from .feedback import validate
from .graph import build_graph
from .nodes import Nodes
from .state import AgentState


@dataclass(frozen=True)
class Identity:
    user_id: str
    session_id: str
    groups: tuple[str, ...]

    def permissions(self) -> list[str]:
        if not self.user_id.strip() or not self.session_id.strip() or not isinstance(self.groups, tuple):
            raise PermissionError("Missing identity or permissions.")
        groups = sorted({g.strip() for g in self.groups if isinstance(g, str) and g.strip()})
        if not groups:
            raise PermissionError("No authorized groups.")
        return groups


class StaleFeedback(ValueError):
    pass


class StartFailure(RuntimeError):
    def __init__(self, key: str, rate_limited: bool = False, invalid_answer: bool = False):
        self.invalid_answer = invalid_answer
        self.rate_limited = rate_limited
        self.question_id = key
        super().__init__(f"First operation failed. Check workflow {key} before retrying.")


class Workflow:
    def __init__(self, saver, nodes: Nodes, connection=None):
        self.graph = build_graph(saver, nodes)
        self.connection = connection
        self.lock = RLock()

    @contextmanager
    def guard(self, question_id: str):
        with self.lock:
            if self.connection is None:
                yield
            else:
                with thread_lock(self.connection, str(UUID(question_id))):
                    yield

    def config(self, question_id: str) -> dict:
        return {"configurable": {"thread_id": str(UUID(question_id))}, "recursion_limit": 40}

    def start(self, identity: Identity, question: str, department: str | None = None) -> dict:
        if not isinstance(question, str) or not question.strip() or department not in (*TOPICS, None):
            raise ValueError("Invalid question or department.")
        key = str(uuid4())
        initial = AgentState(user_id=identity.user_id, session_id=identity.session_id,
                             question_id=key, original_question=question.strip(),
                             authorized_groups=identity.permissions(), department=department)
        with self.guard(key):
            try:
                self.graph.invoke(initial, self.config(key))
            except Exception as exc:
                invalid = isinstance(exc, (InvalidAnswer, GroqOutputRejected))
                raise StartFailure(key, isinstance(exc, GroqRateLimit), invalid) from None
            return self._view(identity, key)

    def _checked(self, identity: Identity, key: str):
        snapshot = self.graph.get_state(self.config(key))
        state = snapshot.values
        if (state.get("user_id") != identity.user_id or state.get("session_id") != identity.session_id
                or state.get("authorized_groups") != identity.permissions()):
            raise PermissionError("Workflow unavailable or permissions changed.")
        ids = state.get("previously_seen_chunk_ids", [])
        if self.connection is not None and ids:
            row = self.connection.execute("""
                SELECT count(*) AS total FROM chunks JOIN documents USING(document_id)
                WHERE chunk_id=ANY(%s) AND access_groups && %s::text[]
                AND (%s::text IS NULL OR department=%s)
            """, (ids, identity.permissions(), state["department"], state["department"])).fetchone()
            if row["total"] != len(ids):
                raise PermissionError("Evidence permissions changed. Start a new question.")
        return snapshot

    def _view(self, identity: Identity, key: str) -> dict:
        snapshot = self._checked(identity, key)
        fields = ("question_id", "original_question", "conversation_history", "workflow_status", "rag_attempt_count", "answer_type",
                  "answer_status", "current_answer", "current_citations", "ticket_id", "ticket")
        view = {field: snapshot.values.get(field) for field in fields}
        view["request"] = snapshot.interrupts[0].value if snapshot.interrupts else None
        # A task's pending writes can be visible before its next checkpoint exists.
        # Such snapshots may have no scheduled tasks and no live interrupt.
        if not snapshot.interrupts and (snapshot.next or view["workflow_status"] in
                                        ("processing", "evaluating_fallback", "escalating")):
            view.update(workflow_status="interrupted_by_error")
        return view

    def view(self, identity: Identity, key: str) -> dict:
        with self.guard(key):
            return self._view(identity, key)

    def resume(self, identity: Identity, key: str, event_id: str, payload: dict) -> dict:
        with self.guard(key):
            snapshot = self._checked(identity, key)
            if not snapshot.interrupts or event_id != snapshot.values["event_id"]:
                raise StaleFeedback("Stale or already consumed feedback.")
            reply = validate(payload, snapshot.interrupts[0].value["kind"])
            self.graph.invoke(Command(resume=reply), self.config(key), durability="sync")
            return self._view(identity, key)

    def retry_failed(self, identity: Identity, key: str, *, feedback_event: str | None = None,
                     action: str = "no", initial: bool = False) -> dict:
        """Explicitly resume the failed node without replaying consumed feedback."""
        with self.guard(key):
            snapshot = self._checked(identity, key)
            if initial:
                if (snapshot.interrupts or not snapshot.next or snapshot.values.get("event_id")
                        or snapshot.values.get("rag_attempt_count")):
                    raise StaleFeedback("Initial generation is no longer pending.")
            elif feedback_event is not None:
                # Only resume the matching failed step, never consume an interrupt twice.
                recoverable = any(str(task.error).startswith((
                    "GroqRateLimit(", "GroqOutputRejected(", "InvalidAnswer(", "InvalidReferenceFormat("
                )) for task in snapshot.tasks)
                if snapshot.next == ("general_ai_fallback",):
                    recoverable = recoverable or any(
                        str(task.error).startswith("GroqFailure(") for task in snapshot.tasks)
                # A completed feedback task can survive a failed checkpoint write.
                # Resume its saved transition, never submit the feedback twice.
                pending_fallback = (
                    snapshot.values.get("workflow_status") == "processing"
                    and snapshot.values.get("rag_attempt_count") == 3
                    and not snapshot.values.get("fallback_used")
                    and any(t.name == "collect_feedback" and isinstance(t.result, dict)
                            and t.result.get("action") == "no" for t in snapshot.tasks)
                )
                if (snapshot.interrupts or not (pending_fallback or (snapshot.next and recoverable))
                        or snapshot.values.get("event_id") != feedback_event
                        or snapshot.values.get("action") != action):
                    raise StaleFeedback("No matching interrupted operation.")
            elif snapshot.interrupts or not snapshot.next:
                raise ValueError("No failed operation to retry.")
            self.graph.invoke(None, self.config(key), durability="sync")
            return self._view(identity, key)


def postgres_workflow(conn, **options) -> Workflow:
    saver = configure(conn)

    def persist_ticket(state: AgentState) -> dict:
        # Saver background writes use a psycopg pipeline on this same connection.
        with saver.lock:
            return save_ticket(conn, state)

    return Workflow(saver, Nodes(persist_ticket, **options), conn)


def prompt(request: dict) -> dict:
    text = input(request["prompt"] + " (or human): ").strip()
    if text.lower() == "human":
        return {"action": "human"}
    if request["kind"] == "clarification":
        return {"action": "clarify", "text": text}
    reply = {"action": text.lower()}
    if reply["action"] == "no":
        reply["reason"] = input("Optional reason: ")
    return reply


def main() -> None:
    parser = argparse.ArgumentParser(description="Simulated identity. Live questions use Groq.")
    parser.add_argument("--user", default="demo")
    parser.add_argument("--session", default="local")
    parser.add_argument("--groups", nargs="+", default=["employee"])
    parser.add_argument("--department", choices=list(TOPICS))
    parser.add_argument("--resume")
    parser.add_argument("--retry-failed", action="store_true",
                        help="Explicitly retry a failed operation with --resume")

    args = parser.parse_args()
    if args.retry_failed and not args.resume:
        parser.error("--retry-failed requires --resume")
    who = Identity(args.user, args.session, tuple(args.groups))
    with get_connection() as conn:
        service = postgres_workflow(conn)
        view = (service.view(who, args.resume) if args.resume else
                service.start(who, input("Question: "), args.department))
        key = view["question_id"]
        print("Workflow ID:", key)
        if args.retry_failed:
            view = service.retry_failed(who, key)
        while view["request"]:
            request = view["request"]
            if request["kind"] == "feedback":
                print(view["answer_type"], view["rag_attempt_count"], view["answer_status"])
                print(view["current_answer"])
                for c in view["current_citations"]:
                    print(f"[{c['source_id']}] {c['title']} lines {c['line_start']}-{c['line_end']} "
                          f"{c['source_url']}")
                print("Enter yes, no or human.")
            try:
                reply = validate(prompt(request), request["kind"])
            except ValueError:
                print("Invalid feedback. Please try again.")
                continue
            view = service.resume(who, key, request["event_id"], reply)
        print(view["workflow_status"])
        if view["ticket"]:
            ticket = view["ticket"]
            print("Simulated ticket", ticket["ticket_id"], ticket["assigned_department"] or "triage",
                  ticket["status"], ticket["escalation_reason"])


if __name__ == "__main__":
    try:
        main()
    except (StartFailure, PermissionError) as exc:
        raise SystemExit(str(exc)) from None
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("Stopped. Resume a saved workflow using its ID.") from None
    except Exception:
        raise SystemExit("Workflow failed. Check configuration and use --resume to inspect it.") from None
