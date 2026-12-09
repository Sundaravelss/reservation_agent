from datetime import datetime
import json

import pytest

from evals.conversation_gate import CASE_FILE, evaluate, failures

CORPUS = json.loads(CASE_FILE.read_text())
CASES = [case for case in CORPUS["cases"] if not case.get("model_only")]


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_offline_conversation_gate(case, monkeypatch):
    monkeypatch.setenv("ENGINE", "simulation")
    rows = evaluate(case, datetime.fromisoformat(CORPUS["clock"]))
    assert all(row["passed"] for row in rows), rows


def test_gate_rejects_missing_state_and_repeated_question():
    turn = {"expect": {"concierge_context.date": "2026-12-25"}, "not_asked": ["date"]}
    assert failures(turn, {"concierge_context": {"date": "2026-12-25", "asked": "date"}})
    assert failures(turn, {"concierge_context": {}})
