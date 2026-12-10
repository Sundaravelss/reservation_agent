"""Clarification and correction regressions against the planner used by the hosted chat."""
from unittest.mock import patch

import pytest

from demo import concierge_planner as planner


def test_provider_failure_has_no_credential_or_fake_reply():
    with patch.object(planner, "structured_message", side_effect=RuntimeError("private detail")):
        with pytest.raises(planner.ConciergeUnavailable) as failure:
            planner.plan_turn("Hello", history=[], language="en", today="2026-12-10", brief={})
    assert "private detail" not in str(failure.value)


@pytest.mark.parametrize("field,value", [("guests",-3), ("nights",0), ("time","25:00")])
def test_invalid_typed_values_never_override_saved_group_size(field, value):
    message = "A change to the original group enquiry."
    doc = {"intent":"correct", "action":"none", "language":"en", "tools":[], "selection":None,
           "use_preferences":[], "review":"none", "action_evidence":None, "preference_updates":[],
           "updates":[{"field":field, "value":value, "evidence":message}]}
    with pytest.raises(ValueError):
        planner._validated_plan(doc, message, {"guests":100}, "2026-12-10")


@pytest.mark.parametrize("text", [
    "There is a pool in the hotel.", "Try a table for 2 guests.", "You arrive 2026-03-17.",
    "Your check-out is March 24, 2027.", "Try Hôtel des Deux Rives.", "Your hotel is in Paris.",
])
def test_unsupported_group_claim_is_checked_against_the_current_enquiry(text):
    facts = {"service":"stay", "group":True, "cities":["Lyon"], "guests":100, "date":"2027-03-17", "nights":2}
    results = {"search_stays":{"options":[{"id":"LY-1", "hotel":"Hôtel des Canuts", "total_eur":12500}]}}
    doc = {"text":text, "asked_fields":[], "option_ids":[]}
    def generate(**kwargs):
        kwargs["validate"](doc)
        return doc
    with patch.object(planner, "structured_message", side_effect=generate), patch.object(
            planner, "allows_response", return_value=False) as grounding:
        with pytest.raises(planner.ConciergeUnavailable):
            planner.write_reply("What do you suggest?", history=[], plan={"language":"en","intent":"search","brief":facts},
                                results=results)
    evidence = grounding.call_args.kwargs["facts"]
    assert evidence["availability"]["tool_results"] == results and evidence["context"] == facts
