"""Replay guest enquiries and human decisions against the persistent chat graph."""
from decimal import Decimal
import json
from pathlib import Path
import re

import pytest

from demo.local_flow import run
from meetings_agent import inventory


CORPUS = json.loads((Path(__file__).resolve().parents[2] / "evals/commercial_scenarios.json").read_text())


@pytest.mark.parametrize("case", CORPUS["cases"], ids=lambda case: case["id"])
def test_commercial_scenario(case, tmp_path, monkeypatch):
    monkeypatch.setenv("ENGINE", "simulation")
    if "remove_room_rate" in case:
        catalog = json.loads(inventory.FIXTURE.read_text())
        room = next(room for room in catalog["salles"] if room["id"] == case["remove_room_rate"])
        del room["hourly_eur"]
        fixture = tmp_path / "inventory.json"
        fixture.write_text(json.dumps(catalog))
        monkeypatch.setattr(inventory, "FIXTURE", fixture)

    db = tmp_path / "case.sqlite"
    state = {"revision": 0, "mailbox": []}
    for i, turn in enumerate(case["turns"]):
        mailbox = state["mailbox"]
        action = turn.get("action", "send")
        if action != "send":
            assert state["pending"]
            revision = state["revision"]
            if turn.get("stale"):
                with pytest.raises(ValueError):
                    run(db, case["id"], action, revision=revision - 1)
                assert run(db, case["id"], "status")["mailbox"] == mailbox
                continue
            draft = state["draft"]
            state = run(db, case["id"], action, revision=revision)
            assert state["status"] == turn["status"] and not state["pending"]
            if action == "approve":
                assert state["mailbox"] == [*mailbox, {"revision": revision, "text": draft, "kind": "approved"}]
                assert run(db, case["id"], action, revision=revision)["mailbox"] == state["mailbox"]
            else:
                assert state["mailbox"] == mailbox
            continue

        state = run(db, case["id"], "send", event_id=str(i), text=turn["message"],
                    language=case["language"], now=CORPUS["clock"], include_messages=True)
        draft = state["draft"].casefold()
        assert state["pending"] == turn["pending"], state["draft"]
        if state["pending"]:
            subject = "objet" if case["language"] == "fr" else "subject"
            assert draft.splitlines()[0].startswith(subject), state["draft"]
            assert state["mailbox"] == mailbox
        else:
            assert state["mailbox"][-1]["text"] == state["draft"]
        for term in turn.get("contains", []):
            assert term.casefold() in draft, state["draft"]
        for term in turn.get("excludes", []):
            assert term.casefold() not in draft, state["draft"]
        expected_prices = turn.get("eur", [])
        if expected_prices:
            amounts = re.findall(r"(?:€|eur)\s*(\d+(?:[.,]\d+)?)|(\d+(?:[.,]\d+)?)\s*(?:€|eur)", draft)
            prices = {Decimal((before or after).replace(",", ".")) for before, after in amounts}
            assert set(expected_prices) <= prices, state["draft"]
            # The comparison may display its hourly basis as well as a slot total.
            # Every EUR figure in these fixtures must come from the expected offer.
            assert prices <= set(expected_prices + turn.get("hourly_eur", [])), state["draft"]
