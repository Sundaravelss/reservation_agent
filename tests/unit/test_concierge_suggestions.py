import json
from unittest.mock import patch

import pytest

from demo import concierge_model as model


def suggest_mock(documents, history=None, facts=None):
    calls = []
    def provider(**kwargs):
        calls.append(json.loads(kwargs["message"]))
        doc = documents[len(calls) - 1]
        kwargs["validate"](doc)
        return doc
    with patch.object(model, "structured_message", side_effect=provider):
        return model.suggest(history=history or [], language="en", facts=facts or {}), calls


def choices(*texts):
    return {"suggestions": [{"text": t, "option_ids": []} for t in texts]}


def test_empty_card_offers_openings_without_inventing_an_active_case():
    suggestions, calls = suggest_mock([choices("Could we compare hotels?", "I'd like a meeting room.")])
    assert len(calls) == 1 and len(suggestions) == 2


def test_semantic_review_uses_actual_card_and_preserves_only_grounded_suggestions():
    facts = {"context": {"cities": ["Nice", "Paris"], "guests": 100}, "offers": [{"id":"hotel-A"}]}
    history = [{"role": "user", "content": "Compare event hotels in both cities for next spring."}]
    doc = choices("Could we fit two guests?", "What&#39;s included here?", "Can we compare event spaces?")
    doc["suggestions"][1]["option_ids"] = ["hotel-A"]
    suggestions, calls = suggest_mock([doc, {"indices": [2,1]}], history, facts)
    assert suggestions == ["What's included here?", "Can we compare event spaces?"]
    assert calls[1]["candidates"] == doc["suggestions"]
    assert calls[1]["history"] == history and calls[1]["facts"] == facts


@pytest.mark.parametrize("doc", [choices("only one"), choices("yes", " YES "), choices("ok", None),
    choices("x" * 101, "ok"), {"suggestions":[{"text":"Choose option two", "option_ids":["missing"]},
                                               {"text":"Help me plan", "option_ids":[]}]}])
def test_bad_proposals_are_rejected(doc):
    with pytest.raises(model.ConciergeUnavailable):
        suggest_mock([doc])


def test_out_of_range_review_decision_cannot_expose_another_suggestion():
    with pytest.raises(model.ConciergeUnavailable):
        suggest_mock([choices("A", "B"), {"indices":[-1]}], facts={"context":{"service":"stay"}})
