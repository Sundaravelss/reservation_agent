import json
from pathlib import Path

import pytest

from evals.run_inventory import evaluate_case

CASES = json.loads((Path(__file__).parents[2] / "evals/inventory_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[case["case"] for case in CASES])
def test_inventory_decision(case):
    assert evaluate_case(case) == (case["rooms"], case["status"], case["decision"])
