import json
from unittest.mock import patch

import pytest

from demo import concierge_planner as planner


def decision(**kwargs):
    return {"intent": "acknowledge", "action": "none", "language": "en", "tools": [],
            "selection": None, "use_preferences": [], "review": "none", "action_evidence": None,
            "updates": [], "preference_updates": [], **kwargs}


def update(field, value, evidence):
    return {"field": field, "value": value, "evidence": evidence}


def test_correction_updates_criteria_without_discarding_destinations():
    message = "Compare the venues in general. I didn't ask for rates."
    brief = {"cities": ["Nice", "Paris"], "criteria": ["price"], "include_rates": True}
    doc = decision(intent="correct", tools=["discover_hotels"], updates=[
        update("include_rates", None, "I didn't ask for rates"),
        update("criteria", ["venue suitability"], "venues in general")])
    history = [{"role": "assistant", "content": "Quelle ville souhaitez-vous explorer ?"}]
    with patch.object(planner, "structured_message", return_value=doc) as model:
        result = planner.plan_turn(message, history=history, brief=brief, language="fr", today="2026-12-10")
    assert result["brief"] == {"cities": ["Nice", "Paris"], "criteria": ["venue suitability"]}
    assert result["tools"] == ["discover_hotels"] and result["language"] == "en"
    assert result["action"] == "none"
    data = json.loads(model.call_args.kwargs["message"])
    assert data["history"] == history and data["brief"] == brief
    assert "search_meetings" in data["available_tools"]


@pytest.mark.parametrize(("review", "intent", "action", "evidence"), [
    ("keep", "acknowledge", "none", None), ("none", "commercial", "book", "Yeah"),
    ("none", "clarify", "none", None)])
def test_contextual_assent_passes_exact_pending_state(review, intent, action, evidence):
    pending = {"last_question": "Shall I prepare the booking enquiry?", "review_pending": review == "keep"}
    doc = decision(review=review, action=action, intent=intent, action_evidence=evidence)
    with patch.object(planner, "structured_message", return_value=doc) as model:
        plan = planner.plan_turn("Yeah", history=[], brief={}, language="en",
                                 today="2026-12-10", pending=pending)
    model.call_args.kwargs["validate"](doc)
    assert json.loads(model.call_args.kwargs["message"])["pending"] == pending
    assert plan["review"] == review and plan["action"] == action


def test_preference_deletion_is_separate_from_enquiry():
    doc = decision(preference_updates=[update("layout", None, "forget that preference")])
    with patch.object(planner, "structured_message", return_value=doc):
        plan = planner.plan_turn("Please forget that preference", history=[], brief={"layout": "u"}, language="en",
                                 today="2026-12-10", preferences={"layout": "u"})
    assert plan["preference_updates"] == {"layout": None} and plan["brief"]["layout"] == "u"


@pytest.mark.parametrize("doc", [
    decision(intent="commercial", action="send", action_evidence="sure"),
    decision(intent="commercial", action="book", action_evidence="please book"),
    decision(action="book", action_evidence="sure"),
    decision(tools=["send_email"]),
    decision(intent="off_topic", tools=["search_stays"]),
    decision(updates=[update("guests", True, "sure")]),
    decision(updates=[update("start", "25:00", "sure")]),
    decision(updates=[update("date", "2024-01-02", "sure")]),
    decision(preference_updates=[update("email", "a@b", "sure")]),
    decision(preference_updates=[update("language", "fr", "remember")]),
])
def test_untrusted_or_invalid_plan_fails_closed(doc):
    with pytest.raises(ValueError):
        planner._validated_plan(doc, "sure", {}, "2026-12-10")


def test_writer_grounds_amounts_and_preserves_known_fields():
    results = {"search_meetings": {"options": [{"hotel": "Hotel A", "total_eur": 150}]}}
    plan = {"language": "en", "intent": "compare", "brief": {"cities": ["Nice"]}}
    def grounded(**request):
        validate = request["validate"]
        for invalid in [{"text": "Hotel A costs €175.", "option_ids": [], "asked_fields": []},
                        {"text": "Which city?", "option_ids": [], "asked_fields": ["cities"]},
                        {"text": "Your event is booked.", "option_ids": [], "asked_fields": []}]:
            with pytest.raises(ValueError):
                validate(invalid)
        good = {"text": "The indicative meeting-room total at Hotel A is €150.", "option_ids": [], "asked_fields": []}
        validate(good)
        return good
    with patch.object(planner, "structured_message", side_effect=grounded):
        assert "€150" in planner.write_reply("How much?", history=[], plan=plan, results=results)


def test_stored_preferences_apply_only_to_the_requested_tools():
    doc = decision(intent="search", tools=["search_meetings"], use_preferences=["layout"])
    preferences = {"layout": "u", "occupancy": "single"}
    plan = planner._validated_plan(doc, "Show me options.", {"cities": ["Nice"]}, "2026-12-10", preferences)
    assert plan["tool_brief"] == {"cities": ["Nice"], "layout": "u"}
    assert plan["brief"] == {"cities": ["Nice"]} and plan["preference_updates"] == {}
    with pytest.raises(ValueError):
        planner._validated_plan(doc, "Show me options.", {"layout": "classe"}, "2026-12-10", preferences)
    with pytest.raises(ValueError):
        planner._validated_plan(doc, "Show me options.", {}, "2026-12-10", {})


@pytest.mark.parametrize(("changes", "expected"), [
    ({"date": "2027-03-20"}, {"date": "2027-03-20"}),
    ({"date": "2027-03-20", "nights": 3}, {"date": "2027-03-20", "departure": "2027-03-23", "nights": 3}),
    ({"nights": 1}, {"date": "2027-03-18", "departure": "2027-03-19", "nights": 1}),
    ({"departure": "2027-03-23"}, {"date": "2027-03-18", "departure": "2027-03-23", "nights": 5}),
    ({"departure": None}, {"date": "2027-03-18"}),
])
def test_stay_duration_and_checkout_reconcile_after_correction(changes, expected):
    brief = {"date": "2027-03-18", "departure": "2027-03-21", "nights": 3}
    doc = decision(intent="correct", updates=[update(k, v, "change") for k, v in changes.items()])
    assert planner._validated_plan(doc, "change", brief, "2026-12-10")["brief"] == expected


def test_writer_can_clarify_a_known_invalid_interval():
    def model(**request):
        reply = {"text": "The end precedes the start. What end time did you intend?", "option_ids": [], "asked_fields": ["end"]}
        request["validate"](reply)
        return reply
    plan = {"language": "en", "intent": "clarify", "brief": {"start": "13:00", "end": "11:00"}}
    results = {"search_meetings": {"status": "needs_details", "missing": ["end"], "options": []}}
    with patch.object(planner, "structured_message", side_effect=model):
        assert "end time" in planner.write_reply("Yes.", history=[], plan=plan, results=results)


def test_writer_validates_displayed_options_and_returns_their_order():
    options = [{"id": name, "hotel": name} for name in ["Hotel A", "Hotel B", "Hotel C"]]
    result = {"discover_hotels": {"options": options}}
    good = {"text": "Hotel B and Hotel A have meeting facilities.", "asked_fields": [], "option_ids": ["Hotel B", "Hotel A"]}
    def model(**request):
        for invalid in (["Hotel Z"], ["Hotel B", "Hotel B"], ["Hotel C"]):
            with pytest.raises(ValueError):
                request["validate"]({**good, "option_ids": invalid})
        request["validate"](good)
        return good
    plan = {"language": "en", "intent": "compare", "brief": {}}
    with patch.object(planner, "structured_message", side_effect=model):
        reply = planner.write_reply("Compare the hotels", history=[], plan=plan, results=result, include_options=True)
    assert reply == {"text": good["text"], "option_ids": ["Hotel B", "Hotel A"]}


def test_nightly_rates_disclaimer_is_a_valid_factual_reply():
    reply = {"text": "Hotel A starts at €165 per night. These are indicative catalogue rates, not date-specific availability or confirmed prices.",
             "asked_fields": [], "option_ids": ["Hotel A"]}
    def model(**request):
        request["validate"](reply)
        return reply
    plan = {"language": "en", "intent": "compare", "brief": {}}
    results = {"discover_hotels": {"options": [{"hotel": "Hotel A", "id": "Hotel A", "nightly_eur": 165}]}}
    with patch.object(planner, "structured_message", side_effect=model):
        assert planner.write_reply("Compare starting rates", history=[], plan=plan, results=results) == reply["text"]


def test_rejected_discovery_prose_can_return_checked_french_catalogue_facts(monkeypatch):
    from datetime import datetime
    from demo.concierge_tools import run_tool

    brief = {"cities": ["Paris", "Nice"], "service": "discovery"}
    results = {"discover_hotels": run_tool("discover_hotels", brief, now=datetime.now(), allowed_hotels=[])}
    def invalid(**kwargs):
        raise planner.InvalidModelOutput("Reply failed grounding checks")
    monkeypatch.setattr(planner, "structured_message", invalid)
    checked = []
    def check(text, **kwargs):
        checked.append(kwargs["facts"]["grounding"])
        return checked[-1] == text
    monkeypatch.setattr(planner, "allows_response", check)
    args = dict(history=[], plan={"brief": brief, "language": "fr", "intent":"compare"}, results=results)
    text = planner.write_reply("Comparez Paris et Nice", **args)
    assert checked == [text] and all(x in text for x in ("Paris", "Nice", "personnes")) and "€" not in text
    monkeypatch.setattr(planner, "allows_response", lambda *args, **kwargs: False)
    with pytest.raises(planner.ConciergeUnavailable):
        planner.write_reply("Comparez Paris et Nice", **args)


def test_verified_lodging_evidence_keeps_price_basis_and_stay_dates():
    brief = {"date":"2027-03-22", "guests":2, "nights":1, "cities":["Lyon"]}
    from datetime import datetime
    from demo.concierge_tools import run_tool
    results = {"search_stays": run_tool("search_stays", brief, now=datetime.now(), allowed_hotels=[])}
    evidence = planner.venue_evidence(results, brief, "en")
    assert evidence["option_ids"] and all(term in evidence["text"] for term in
        ("Lyon", "2027-03-22", "2027-03-23", "€/night", "indicative total"))
