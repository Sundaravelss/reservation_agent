"""Exercise the actual concierge model and read-only inventory on synthetic enquiries."""
from datetime import date
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from demo import concierge_tools

from langgraph.checkpoint.sqlite import SqliteSaver

from demo.local_flow import run
from demo.local_graph import build_case


def main():
    os.environ["ENGINE"] = "concierge"
    cases = json.loads(Path(__file__).with_name("semantic_cases.json").read_text())
    with TemporaryDirectory() as directory:
        db = str(Path(directory) / "eval.sqlite")
        for case in cases:
            thread = case["id"]
            if question := case.get("prior_question"):
                with SqliteSaver.from_conn_string(db) as saver:
                    graph = build_case(saver, lambda *args: None)
                    graph.update_state({"configurable": {"thread_id": thread}},
                        {"semantic_brief": {"cities": ["Paris", "Nice"], "service": "discovery"},
                         "history": [{"role":"user", "content":"An event in Paris or Nice."},
                                     {"role":"assistant", "content":question}],
                         "draft":question, "status":"awaiting_details", "language":"en"}, as_node="dispatch")
            prior = {}
            for i, step in enumerate(case["turns"]):
                args = dict(text=step["message"], event_id=str(i), include_messages=True)
                with patch.object(concierge_tools, "run_tool", wraps=concierge_tools.run_tool) as lookup:
                    state = run(db, thread, "send", **args)
                    executed = {call.args[0] for call in lookup.call_args_list}
                    calls = lookup.call_count
                    replay = run(db, thread, "send", **args)
                    assert replay == state and lookup.call_count == calls, "Duplicate event reran a turn"
                with SqliteSaver.from_conn_string(db) as saver:
                    snap = build_case(saver, lambda *args: None).get_state({"configurable": {"thread_id": thread}}).values
                checks = [state["pending"] == step["pending"],
                          set(step.get("tools", [])) <= executed,
                          all(city in snap["semantic_brief"].get("cities", []) for city in step.get("cities", [])),
                          all(term in state["draft"] for term in step.get("contains", []))]
                result = snap["tool_results"].get("lookup_reservation", {})
                if "lookup_status" in step:
                    checks.append(result.get("status") == step["lookup_status"])
                if "reservation_status" in step:
                    checks.append(result.get("reservation", {}).get("status") == step["reservation_status"])
                if step.get("recovery"):
                    blanket_denial = re.search(r"no (?:such |matching )?(?:reservation|booking) (?:was |is )?found|(?:booking|reservation) does(?:n.t| not) exist", state["draft"], re.I)
                    checks.append(not blanket_denial and any(word in state["draft"].lower() for word in ("hotel", "reference", "property")))
                if city := step.get("alternative_city"):
                    alternative = state["availability"].get("city_results", {}).get(city, {}).get("alternative", {})
                    checks.append(bool(alternative.get("rooms")))
                    if alternative.get("date"):
                        day = date.fromisoformat(alternative["date"])
                        named_day = rf"(?:{day.day}(?:st|nd|rd|th)?\s+{day:%B}|{day:%B}\s+{day.day}(?:st|nd|rd|th)?)"
                        checks.append(day.isoformat() in state["draft"] or bool(re.search(named_day, state["draft"], re.I)))
                if step.get("has_stay_offers"):
                    checks.append(bool(state.get("offers")) and state["status"] == "indicative_sent")
                if "exact_rooms" in step:
                    checks.append({r["name"] for r in state["availability"]["rooms"]} == set(step["exact_rooms"]))
                if "totals" in step:
                    prices = {r["name"]: r.get("total_eur") for r in state["availability"]["rooms"]}
                    checks.append(all(prices.get(k) == v for k, v in step["totals"].items()))
                if step.get("exclude_rates"):
                    checks.append(not re.search(r"€|\b(?:EUR|euros?)\b", state["draft"], re.I))
                if step.get("asks"):
                    checks.append("?" in state["draft"])
                if step.get("rates"):
                    checks.append("€" in state["draft"] or "EUR" in state["draft"])
                if step.get("same_draft"):
                    checks.append(state["draft"] == prior.get("draft"))
                if not all(checks):
                    raise AssertionError(f"{thread} turn {i + 1}: {state['draft']}")
                print(f"{thread} turn {i + 1} passed", flush=True)
                prior = state


if __name__ == "__main__":
    main()
