"""Explicitly approved public-only evaluation. One run permits at most ten HTTP requests."""

import json
import os
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import groq
import httpx
from fastapi.testclient import TestClient

from app.agent.checkpoints import configure
from app.agent.service import postgres_workflow
from app.api.main import create_app
from app.database.connection import get_connection
from app.ingestion.chunker import chunk_documents
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator
from app.llm.groq_client import GroqClient
from app.retrieval.retriever import retrieve
from tests.test_api_postgres import TemporaryStore

OUTPUT = Path(__file__).with_name("live_results.json")
SAMPLES = [
    ("engineering", "Who can propose reverting a merge request at GitLab?", [],
     "A standard merge request."),
    ("expense", "A GitLab team member bought work equipment on a personal credit card 100 days ago "
     "and forgot to submit the expense. Can they still be reimbursed?",
     ["Distinguish the late submission exception from actual equipment eligibility."],
     "It was a phone for a home office."),
    ("PTO", "How much notice should I give for three days of planned PTO at GitLab?",
     ["Explain the calculation.", "Include who I should coordinate with.", "I need human review."],
     "Three business days of planned time off."),
]


def run():
    if os.getenv("RUN_PHASE12_LIVE") != "1" or OUTPUT.exists():
        raise SystemExit("Explicit approval and a fresh output path are required.")
    public = {c.chunk_id: c for c in chunk_documents(load_documents())
              if c.metadata.get("public_source") is True and "employee" in c.metadata["access_groups"]
              and c.metadata["source_url"].startswith("https://handbook.gitlab.com/")}
    report = dict(requests=[], steps=[])
    calls = report["requests"]
    steps = report["steps"]

    def save():
        OUTPUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")

    def before_send(request):
        if len(calls) >= 10 or request.url.host != "api.groq.com":
            raise RuntimeError("Budget or destination guard")
        name = json.loads(request.content)["response_format"]["json_schema"]["name"]
        calls.append(dict(kind=name, case=steps[-1]["case"]))
        save()

    class Meter(GroqClient):
        def complete(self, request):
            start = perf_counter()
            raw, usage = super().complete(request)
            calls[-1].update(ms=round(1000*(perf_counter()-start), 2), usage=usage)
            save()
            return raw, usage

    def search(*args, **kwargs):
        start = perf_counter()
        hits = retrieve(*args, **kwargs)
        steps[-1]["retrieval_ms"].append(round(1000*(perf_counter()-start), 2))
        for hit in hits:
            original = public[hit.chunk_id]
            if (any(getattr(original, k) != getattr(hit, k) for k in
                    ("document_id","content","line_start","line_end","title","heading_path","department"))
                    or hit.source_url != original.metadata["source_url"]):
                raise ValueError("Unexpected source")
        return hits

    client = Meter(retries=0)
    with httpx.Client(event_hooks={"request":[before_send]}, follow_redirects=False) as transport, get_connection() as conn:
        client.sdk = groq.Groq(api_key=client.settings.api_key, max_retries=0,
                               http_client=transport, timeout=client.settings.timeout_seconds)
        configure(conn)
        for table in ("api_sessions","api_requests","support_tickets","checkpoints",
                      "checkpoint_blobs","checkpoint_writes"):
            conn.execute(f"CREATE TEMP TABLE {table} (LIKE public.{table} INCLUDING ALL)")
        store = TemporaryStore(conn)
        store.agent = postgres_workflow(conn, generator=AnswerGenerator(client), search=search)
        with TestClient(create_app(store)) as api:
            token = api.post("/api/v1/sessions", json={"profile":"employee"}).json()["session_token"]
            api.headers["Authorization"] = "Bearer " + token
            for case, question, reasons, clarification in SAMPLES:
                path, body = "/api/v1/chat", {"question":question}
                for _ in range(6):
                    if len(calls) >= 10:
                        return
                    step = dict(case=case, action=path.split("/")[-1], retrieval_ms=[])
                    steps.append(step)
                    start = perf_counter()
                    response = api.post(path, json={**body,"request_id":str(uuid4())})
                    step.update(ms=round(1000*(perf_counter()-start),2), http=response.status_code)
                    if response.status_code != 200:
                        save()
                        break
                    view = response.json()
                    step.update(status=view["workflow_status"], attempt=view["rag_attempt_count"],
                                answer=view["answer"], clarification=view["clarification_question"],
                                citations=[[c["document_id"],c["line_start"],c["line_end"]]
                                           for c in view["citations"]])
                    save()
                    if not view["pending_action"]:
                        break
                    path = "/api/v1/chat/" + view["workflow_id"] + "/" + view["pending_action"]
                    body = {"feedback_action_id":view["feedback_action_id"]}
                    if view["pending_action"] == "clarification":
                        body["clarification"] = clarification
                    else:
                        i = view["rag_attempt_count"] - 1
                        body["satisfied"] = i >= len(reasons)
                        if i < len(reasons):
                            body["reason"] = reasons[i]


if __name__ == "__main__":
    run()
