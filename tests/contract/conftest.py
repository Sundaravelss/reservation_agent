"""Model responses for contract tests that exercise the real live graph."""
import json

import pytest

from demo import concierge_planner


@pytest.fixture
def model_turns(monkeypatch):
    def install(decide, write):
        def generate(*, schema, message, validate, **kwargs):
            payload = json.loads(message)
            if schema is concierge_planner.PLAN_SCHEMA:
                decision = decide(payload)
                updates = decision.get("updates", {})
                document = {
                    "language": "en", "intent": "search", "action": "none",
                    "action_evidence": None, "selection": None, "tools": [],
                    "review": "none", "preference_updates": [], "use_preferences": [], **decision,
                    "updates": [{"field": key, "value": value, "evidence": payload["message"]}
                                for key, value in updates.items()],
                }
            else:
                assert schema is concierge_planner.REPLY_SCHEMA
                reply = write(payload)
                document = {"option_ids": [], **({"text": reply, "asked_fields": []}
                                               if isinstance(reply, str) else reply)}
            validate(document)
            return document
        monkeypatch.setattr(concierge_planner, "structured_message", generate)
    return install
