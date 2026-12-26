"""Persistent simulated tickets. No outbound notifications."""

import re
from uuid import uuid4

from psycopg import Connection
from psycopg.types.json import Jsonb

from .state import AgentState

TOPICS = {
    "engineering": r"merge request|deployment|code review|pipeline",
    "finance": r"reimburs|expense|budget|forecast|procurement",
    "hr": r"\bleave\b|vacation|benefit|performance review",
    "it_support": r"okta|laptop|device|browser|computer|helpdesk",
    "accounts": r"invoice|billing|payroll|accounts payable",
}


def ticket_details(state: AgentState) -> dict:
    matches = [key for key, pattern in TOPICS.items()
               if re.search(pattern, state["original_question"], re.I)]
    department = state["department"] or (matches[0] if len(matches) == 1 else None)
    reason = ("Human requested" if state["action"] == "human" else
              "General guidance rejected" if state["fallback_used"] else
              "General AI was skipped because safe public guidance was unavailable."
              if state["workflow_status"] == "escalating" else
              "General AI was skipped because the request could not be safely answered "
              "as a public question. Company rules and access decisions need verified guidance.")
    summaries = [{key: entry[key] for key in ("attempt", "type", "status", "documents")}
                 for entry in state["attempt_history"]]
    return dict(ticket_id=str(uuid4()), session_id=state["session_id"],
                question_id=state["question_id"], user_id=state["user_id"],
                original_question=state["original_question"], assigned_department=department,
                rag_attempt_count=state["rag_attempt_count"], escalation_reason=reason,
                attempt_summaries=summaries,
                status="simulated_open" if department else "simulated_triage")


def save_ticket(conn: Connection, state: AgentState) -> dict:
    details = ticket_details(state)
    row = conn.execute("""
        INSERT INTO support_tickets
          (ticket_id,session_id,question_id,user_id,original_question,assigned_department,
           rag_attempt_count,escalation_reason,attempt_summaries,status)
        VALUES (%(ticket_id)s,%(session_id)s,%(question_id)s,%(user_id)s,%(original_question)s,
                %(assigned_department)s,%(rag_attempt_count)s,%(escalation_reason)s,
                %(attempt_summaries)s,%(status)s)
        ON CONFLICT (question_id) DO NOTHING
        RETURNING ticket_id
    """, {**details, "attempt_summaries": Jsonb(details["attempt_summaries"])}).fetchone()
    if row:
        return details
    stored = conn.execute("""
        SELECT to_jsonb(t) AS ticket FROM support_tickets t
        WHERE question_id=%(question_id)s AND user_id=%(user_id)s AND session_id=%(session_id)s
    """, details).fetchone()
    if not stored:
        raise PermissionError("Ticket owner mismatch.")
    return stored["ticket"]
