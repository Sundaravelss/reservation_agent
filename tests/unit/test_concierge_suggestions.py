import json
from datetime import datetime
from unittest.mock import patch

import pytest

from demo import concierge_model as model
from meetings_agent.config import CATALOGUE_PORTFOLIO


def capabilities(brief=None):
    return model.suggestion_capabilities(brief or {}, "fr",
        now=datetime.fromisoformat("2026-12-10T12:00:00+01:00"), portfolio=CATALOGUE_PORTFOLIO)


def suggest_mock(documents, history=None, facts=None, language="en"):
    calls = []
    def provider(**kwargs):
        calls.append(json.loads(kwargs["message"]))
        doc = documents[len(calls) - 1]
        kwargs["validate"](doc)
        return doc
    with patch.object(model, "structured_message", side_effect=provider):
        return model.suggest(history=history or [], language=language, facts=facts or {}, capabilities=capabilities()), calls


def choices(*texts):
    return {"suggestions": [{"tool": "discover_hotels", "text": t, "option_ids": []} for t in texts]}


def test_empty_card_offers_openings_without_inventing_an_active_case():
    doc = choices("Quels événements ont lieu près de l'hôtel le mois prochain ?",
                  "Où consulter le calendrier officiel de Lyon ?")
    for item in doc["suggestions"]:
        item["tool"] = "local_event_calendars"
    suggestions, calls = suggest_mock([doc, {"indices": [1]}], language="fr")
    assert suggestions == [doc["suggestions"][1]["text"]]
    scopes = calls[0]["capabilities"]
    assert scopes["local_event_calendars"]["evidence"]["Lyon"].startswith("https://")
    assert set(scopes) == {"discover_hotels", "hotel_policies", "local_event_calendars"}
    assert calls[1]["capabilities"] == scopes


def test_capabilities_follow_actual_catalogue_and_required_inputs():
    assert "local_event_calendars" not in capabilities({"cities": ["Unknown City"]})
    brief = {"cities": ["Paris"], "date": "2027-01-15", "guests": 2, "nights": 1}
    scopes = capabilities(brief)
    assert all(room["city"] == "Paris" for room in scopes["search_stays"]["evidence"])
    assert "search_meetings" not in scopes
    assert "lookup_reservation" not in scopes


def test_fewer_suggestions_and_rejection_of_unavailable_tool():
    assert suggest_mock([choices()])[0] == []
    doc = choices("Is a spa appointment available?")
    doc["suggestions"][0]["tool"] = "search_spa"
    with pytest.raises(model.ConciergeUnavailable):
        suggest_mock([doc])


def test_semantic_review_uses_actual_card_and_preserves_only_grounded_suggestions():
    facts = {"context": {"cities": ["Nice", "Paris"], "guests": 100}, "offers": [{"id":"hotel-A"}]}
    history = [{"role": "user", "content": "Compare event hotels in both cities for next spring."}]
    doc = choices("Could we fit two guests?", "What&#39;s included here?", "Can we compare event spaces?")
    doc["suggestions"][1]["option_ids"] = ["hotel-A"]
    suggestions, calls = suggest_mock([doc, {"indices": [2,1]}], history, facts)
    assert suggestions == ["What's included here?", "Can we compare event spaces?"]
    assert calls[1]["candidates"] == doc["suggestions"]
    assert calls[1]["history"] == history and calls[1]["facts"] == facts


@pytest.mark.parametrize("doc", [choices("one","two","three","four"), choices("yes", " YES "), choices("ok", None),
    choices("x" * 101, "ok"), {"suggestions":[{"tool":"discover_hotels","text":"Choose option two", "option_ids":["missing"]},
                                               {"tool":"discover_hotels","text":"Help me plan", "option_ids":[]}]}])
def test_bad_proposals_are_rejected(doc):
    with pytest.raises(model.ConciergeUnavailable):
        suggest_mock([doc])


def test_out_of_range_review_decision_cannot_expose_another_suggestion():
    with pytest.raises(model.ConciergeUnavailable):
        suggest_mock([choices("A", "B"), {"indices":[-1]}], facts={"context":{"service":"stay"}})
