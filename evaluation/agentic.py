"""Offline scenario runner. Exercise graph and citation mechanics with scripted answers."""

import json
import unittest
from pathlib import Path
from unittest.mock import Mock

from langgraph.checkpoint.memory import InMemorySaver

from app.agent.nodes import Nodes
from app.agent.service import Workflow
from app.ingestion.loader import load_documents
from app.llm.answer_generator import AnswerGenerator
from app.retrieval.models import SearchResult
from tests.test_agent import FakeClient, WHO
from tests.test_grounded import response

ROOT = Path(__file__).parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def exercise(case, docs, golden):
    check = unittest.TestCase()
    client = FakeClient()
    search = Mock()
    ticket = Mock()
    workflow = Workflow(InMemorySaver(), Nodes(ticket, AnswerGenerator(client), search))

    def excerpt(key, start, end):
        doc = docs[key]
        check.assertIn("employee", doc.metadata["access_groups"])
        content = "\n".join(doc.content.splitlines()[start-1:end])
        check.assertTrue(content.strip())
        return SearchResult(f"{key}-{start}", key, doc.title, doc.department, content, [],
                            doc.metadata["source_url"], start, end, doc.metadata)

    if "golden" in case:
        item = golden[case["golden"]]
        ref = item["expected_sources"][0]
        hit = excerpt(ref["document_id"], ref["line_start"], ref["line_end"])
        search.return_value = [hit]
        client.answers = [response(answer=item["expected_answer"])]
        view = workflow.start(WHO, item["question"])
        check.assertIn(item["expected_answer"], view["current_answer"])
        check.assertEqual(view["current_citations"][0]["chunk_id"], hit.chunk_id)
        attempts = 1
    else:
        late, card, items = excerpt("FIN004",12,12), excerpt("FIN004",31,31), excerpt("ACC002",420,425)
        check.assertIn("over 90 days", late.content)
        check.assertIn("unless approved by your Manager", late.content)
        check.assertIn("meet the expense policy", card.content)
        check.assertIn("approval prior to purchase", items.content)
        search.side_effect = [[late], [card, items]]
        client.answers = [
            response(answer="Ask your Manager about the 90-day limit."),
            response(answer="**Possibly.** My earlier answer omitted eligibility. At 100 days "
                     "Manager approval is required for lateness. Personal-card expenses must "
                     "still qualify. Home-office exceptions require prior approval via Compass.",
                     citations=["S1", "S2", "S3"])]
        view = workflow.start(WHO, case["question"])
        check.assertEqual(view["rag_attempt_count"], 1)
        check.assertEqual(view["workflow_status"], "awaiting_feedback")
        reason = "Distinguish the late submission exception from actual equipment eligibility."
        view = workflow.resume(WHO, view["question_id"], view["request"]["event_id"],
                               {"action":"no", "reason":reason})
        history = client.calls[-1][1]["conversation"]
        check.assertIn(reason, history["dissatisfaction_reason"])
        check.assertIn("90-day limit", history["previous_answer"])
        check.assertIn("**Possibly.**", view["current_answer"])
        check.assertEqual({c["chunk_id"] for c in view["current_citations"]},
                          {late.chunk_id, card.chunk_id, items.chunk_id})
        attempts = 2

    check.assertEqual(view["workflow_status"], "awaiting_feedback")
    final = workflow.resume(WHO, view["question_id"], view["request"]["event_id"], {"action":"yes"})
    check.assertEqual(final["workflow_status"], "resolved")
    check.assertEqual(final["rag_attempt_count"], attempts)
    check.assertEqual(search.call_count, attempts)
    ticket.assert_not_called()


def run():
    docs = {doc.document_id: doc for doc in load_documents()}
    golden = {item["question_id"]: item for item in read("golden_dataset.json")}
    outcomes = {}
    for case in read("agentic_test_cases.json"):
        if "tests" in case:
            suite = unittest.defaultTestLoader.loadTestsFromNames(["tests.test_"+t for t in case["tests"]])
        else:
            suite = unittest.FunctionTestCase(lambda: exercise(case, docs, golden))
        result = unittest.TextTestRunner().run(suite)
        outcomes[case["id"]] = bool(result.testsRun and result.wasSuccessful() and not result.skipped)
    passed = sum(outcomes.values())
    report = dict(mode="offline scripted workflow checks", passed=passed, total=len(outcomes),
                  success_rate=passed/len(outcomes), scenarios=outcomes)
    (ROOT / "results.json").write_text(json.dumps(report, indent=2)+"\n", encoding="utf-8")
    print(f"{passed}/{len(outcomes)} scenarios passed")
    return passed == len(outcomes)


if __name__ == "__main__":
    raise SystemExit(0 if run() else 1)
