"""Streamlit presentation only. FastAPI owns workflow transitions."""

from urllib.parse import urlsplit
from uuid import uuid4

import streamlit as st

from frontend.api_client import ApiError, Client, Operation

st.set_page_config(page_title="Enterprise Knowledge Assistant", page_icon=":material/forum:")
s = st.session_state
PROFILES = {"employee": "Employee", "engineering": "Engineering", "finance": "Finance",
            "hr": "HR", "it_support": "IT Support", "accounts": "Accounts"}


def reset_chat():
    s.update(view=None, pending=None, retry_answer=None, answers={}, ticket=None, draft=str(uuid4()), notice=None)


def reset_session():
    reset_chat()
    s.token = None


def accept(view):
    s.view = view
    s.pending = None
    if view["workflow_status"] != "failed":
        s.retry_answer = None
    if view["answer"]:
        for i in reversed(range(len(view["history"]))):
            entry = view["history"][i]
            if entry["role"] == "assistant" and entry["text"] == view["answer"]:
                s.answers[i] = (view["answer_type"], view["citations"])
                break


def report(error):
    if error.status == 401:
        reset_session()
        s.notice = str(error)
        st.rerun()
    st.error(str(error))


def refresh():
    try:
        with st.spinner("Restoring conversation…"):
            updated = client.workflow(s.view["workflow_id"])
        # Keep the original retry ID if the backend still awaits the same action.
        pending = s.pending
        accept(updated)
        if pending and updated["feedback_action_id"] == pending.body.get("feedback_action_id"):
            s.pending = pending
        st.rerun()
    except ApiError as error:
        report(error)


def submit(operation, *, retry=False):
    s.retry_answer = None
    s.pending = operation
    try:
        with st.spinner("Waiting for the assistant…"):
            result = client.submit(operation, retry=retry)
            if operation.path.endswith("/escalate"):
                s.ticket = result
                result = client.workflow(s.view["workflow_id"])
        accept(result)
        st.rerun()
    except ApiError as error:
        if (error.status == 429 and operation.path.endswith("/feedback")
                and operation.body.get("satisfied") is False):
            st.warning("The model rate limit was reached. Your feedback was saved. "
                       "Wait for the limit to reset, then select Retry same request.")
            return
        if error.status == 502 or (operation.path == "chat" and error.status in (429, 503)):
            s.retry_answer = operation
            s.pending = None
            s.notice = str(error)
            if s.view:
                refresh()
                return
            s.draft = str(uuid4())
            st.rerun()
        if error.status == 422:
            s.pending = None
        if error.status in (400, 409) and s.view:
            s.notice = str(error)
            refresh()
        else:
            report(error)


def ticket_card(item):
    reason = item.get("escalation_reason", "")
    if reason.startswith("General AI was skipped"):
        st.info(reason)
    with st.container(border=True):
        st.subheader("Simulated support ticket")
        st.code(item["ticket_id"], language=None)
        st.write(PROFILES.get(item["assigned_department"], "Triage"), "·",
                 item["status"].replace("_", " ").title())
        st.caption(item["confirmation"])


def sources(citations):
    if not citations:
        return
    with st.expander(f"Sources · {len(citations)}"):
        for c in citations:
            st.text(f"{c['source_id']} · {c['document_id']} · {c['title']}")
            st.text(f"{' › '.join(c['heading_path'])} · Lines {c['line_start']}–{c['line_end']}")
            url = c["source_url"]
            if urlsplit(url).scheme == "https":
                st.link_button(url, url)


if "view" not in s:
    reset_session()

with st.sidebar:
    st.header("Workspace")
    profile = st.selectbox("Demo profile", list(PROFILES), format_func=PROFILES.get,
                           on_change=reset_session)
    st.caption("Simulated identity · Changing profiles starts a new session.")
    department = st.selectbox("Department", [None, *list(PROFILES)[1:]],
                              format_func=lambda d: PROFILES.get(d, "All authorized departments"),
                              disabled=bool(s.view or s.pending))
    page = st.radio("View", ["Chat", "My Tickets"], horizontal=True)
    st.button("New conversation", icon=":material/add:", on_click=reset_chat,
              disabled=page != "Chat", width="stretch")
    st.divider()
    try:
        health = Client().health()
        st.badge("Backend connected" if health["workflow_ready"] else "Backend degraded",
                 color="green" if health["workflow_ready"] else "orange")
    except ApiError as error:
        st.badge("Backend unavailable", color="red")
        st.caption(str(error))
    st.button("Check connection")
    st.button("Reset demo session", on_click=reset_session)

st.title("Enterprise Knowledge Assistant")
if s.notice:
    st.warning(s.notice)
    s.notice = None

try:
    if not s.token:
        with st.spinner("Connecting demo session…"):
            s.token = Client().create_session(profile)
except ApiError as error:
    st.error(str(error))
    st.stop()

client = Client(s.token)
if page == "My Tickets":
    st.subheader("My Tickets")
    st.caption("Simulated requests for this session. No support team is contacted.")
    try:
        with st.spinner("Loading tickets…"):
            tickets = client.tickets()
        if not tickets:
            st.info("No tickets in this session.")
        else:
            ids = [t["ticket_id"] for t in tickets]
            selected = st.selectbox("Ticket ID", ids)
            ticket_card(client.ticket(selected))
    except ApiError as error:
        report(error)
    st.stop()

view = s.view
if view:
    left, right = st.columns([3, 1])
    left.caption(f"RAG attempt {view['rag_attempt_count']}/{view['max_rag_attempts']}  ·  "
                 + view["workflow_status"].replace("_", " ").title())
    if right.button("Refresh", icon=":material/refresh:"):
        refresh()
    for index, message in enumerate(view["history"]):
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.text(message["text"])
            else:
                kind, citations = s.answers.get(index, (None, []))
                if kind == "general_ai":
                    st.warning("General AI guidance")
                elif kind == "knowledge_base":
                    st.badge("Knowledge base", color="blue")
                text = message["text"]
                if kind == "general_ai":
                    text = text.removeprefix("General AI guidance\n\n")
                st.markdown(text.replace("![", "\\!["), unsafe_allow_html=False)
                sources(citations)
    if view["workflow_status"] == "resolved":
        st.success("Resolved. Start a new conversation for another question.")
    elif view["workflow_status"] == "failed" and not s.get("retry_answer"):
        st.error("The workflow stopped before the current step finished.")
    if view["ticket"] or s.ticket:
        ticket_card(view["ticket"] or s.ticket)
else:
    st.subheader("What would you like to know?")
    st.caption("Search company documents and review the cited passages. "
               "Questions and selected excerpts are sent to Groq. Avoid sensitive details.")

if s.get("retry_answer") and not s.pending:
    if st.button("Retry answer", key=s.retry_answer.body["request_id"]):
        submit(s.retry_answer, retry=True)

if not s.pending:
    if not view:
        question = st.chat_input("Ask about a policy, process or tool", key=s.draft, max_chars=2000)
        if question and question.strip():
            submit(Operation.question(question.strip(), department))
    elif view["pending_action"]:
        event = view["feedback_action_id"]
        with st.container(border=True):
            if view["pending_action"] == "feedback":
                st.markdown("**Are you satisfied with this answer?**")
                with st.form("feedback-" + event, enter_to_submit=False):
                    reason = st.text_input("If no, what was missing? (optional)", max_chars=1500)
                    yes, no = st.columns(2)
                    accepted = yes.form_submit_button("Yes", type="primary", width="stretch")
                    rejected = no.form_submit_button("No", width="stretch")
                if accepted or rejected:
                    submit(Operation.action(view, "feedback", satisfied=accepted,
                                            reason=None if accepted else reason))
            else:
                with st.form("clarify-" + event):
                    text = st.text_input("Your clarification", max_chars=1500)
                    if st.form_submit_button("Send clarification", type="primary"):
                        if text.strip():
                            submit(Operation.action(view, "clarification", clarification=text.strip()))
                        else:
                            st.warning("Enter a clarification.")
            if not s.pending and st.button("Request Human Support", key="human-" + event,
                                           icon=":material/support_agent:"):
                submit(Operation.action(view, "escalate"))
            st.caption("Human support is simulated.")

if s.pending:
    st.info("Delivery is unconfirmed. Retrying reuses the original request ID.")
    if st.button("Retry same request", key=s.pending.body["request_id"]):
        submit(s.pending, retry=True)
