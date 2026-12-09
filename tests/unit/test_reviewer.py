import json
import unittest
from pathlib import Path

from meetings_agent.reviewer import build_reviewer, inspect_turn


class TraceReviewTest(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[2] / "evals/review_cases.json"
        self.traces = {t["id"]: t for t in json.loads(path.read_text())}

    def test_correct_cases_in_either_span_arrival_order(self):
        for name in ("en-ok", "fr-handoff-ok"):
            case = self.traces[name]
            case["spans"].reverse()
            self.assertEqual(inspect_turn(case), [])

    def test_bad_trace_links_evidence_and_creates_proposal(self):
        trace = self.traces["en-mixed-failure"]
        reviewed = build_reviewer().invoke({"trace": trace})
        kinds = {f["kind"] for f in reviewed["findings"]}
        self.assertEqual(kinds, {"memory_scope", "memory_before_reply", "lookup_order_or_arguments",
                                 "ungrounded_reply", "language", "handoff", "missing_handoff", "send_authority"})
        self.assertEqual(reviewed["proposal"]["status"], "needs_review")

    def test_incomplete_trace(self):
        self.assertEqual(inspect_turn(self.traces["trace-partielle"])[0]["kind"], "incomplete")

    def test_stale_approval(self):
        trace = self.traces["fr-handoff-ok"]
        trace["spans"][-2]["artifact"] = "previous-revision"
        self.assertIn("send_authority", {f["kind"] for f in inspect_turn(trace)})
