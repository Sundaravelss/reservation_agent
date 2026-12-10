"""Model responses for contract tests that exercise the real live graph."""
from datetime import datetime
import json

import pytest

from demo import chat_actions, concierge_planner
from demo.local_flow import DEMO_CLOCK


@pytest.fixture
def model_turns(monkeypatch):
    # Synthetic briefs specify dates relative to the fixture clock; production
    # supplies the actual venue time. A calendar-specific test overrides this clock.
    class FixtureClock(datetime):
        @classmethod
        def now(cls, tz):
            return DEMO_CLOCK.astimezone(tz)

    monkeypatch.setattr(chat_actions, "datetime", FixtureClock)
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
