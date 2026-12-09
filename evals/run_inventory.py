"""Offline case-by-case acceptance checks with a fixed demonstration clock."""
import json
from hashlib import sha256

from meetings_agent.telemetry import operation
from datetime import datetime, timedelta
from pathlib import Path

from meetings_agent.availability_graph import build_availability_graph

BASE = {"ville": "Lyon", "date": "2027-03-18", "debut": "09:00", "fin": "12:00",
        "effectif": 45, "disposition": "theatre", "equipements": ["projection"]}
CLOCK = datetime.fromisoformat("2026-12-09T12:00:00+01:00")


def evaluate_case(case):
    now = CLOCK + timedelta(minutes=case.get("age_minutes", 1))
    graph = build_availability_graph(
        allowed_hotels=case.get("scope", ["LY1", "LY2", "PA1", "LI1"]), clock=lambda: now,
        authorization={"active": True, "recipient_ok": case.get("recipient_ok", True),
                       "current_revision": case.get("current_revision", True),
                       "automation_enabled": case.get("automation_enabled", True)})
    case_id = sha256(case["case"].encode()).hexdigest()[:12]
    with operation("agent.request", {"accor.workload": "inventory_eval", "accor.case.id": case_id}) as span:
        result = graph.invoke({"request": {"query": BASE | case["query"],
                                           "action": case.get("action", "disponibilite")}})
        inventory, outcome = result["availability"], result["outcome"]
        actual = ([r["id"] for r in inventory["rooms"]], inventory["status"], outcome["decision"])
        span.set_attribute("accor.route", outcome["decision"])
        span.set_attribute("accor.eval.passed", actual == (case["rooms"], case["status"], case["decision"]))
        span.set_attribute("accor.eval.route_correct", outcome["decision"] == case["decision"])
    return actual


def run():
    cases = json.loads(Path(__file__).with_name("inventory_cases.json").read_text())
    failures = 0
    for case in cases:
        actual = evaluate_case(case)
        passed = actual == (case["rooms"], case["status"], case["decision"])
        failures += not passed
        print("OK" if passed else "ÉCHEC", case["case"], actual, sep=" | ")
    print(f"{len(cases) - failures}/{len(cases)} cas conformes.")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(run())
