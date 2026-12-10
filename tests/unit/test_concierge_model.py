import json
from unittest.mock import patch

import pytest

from demo import concierge_model as concierge


def test_contextual_query_keeps_reference_date_and_recent_conversation():
    history = [{"role": "user", "content": "I want a table for two in Lyon."}]
    with patch.object(concierge, "structured_message", return_value={"query": "Dinner in Lyon for 2 on 2026-12-10"}) as provider:
        query = concierge.interpret("Tomorrow instead.", history=history, language="en",
                                    facts={"city": "Lyon"}, today="2026-12-09")
    payload = json.loads(provider.call_args.kwargs["message"])
    assert payload["history"] == history and payload["today"] == "2026-12-09"
    assert payload["message"] == "Tomorrow instead." and query["query"].endswith("2026-12-10")


def test_reply_includes_catalog_and_trusted_grounding():
    with patch.object(concierge, "structured_message",
                      return_value={"kind": "answer", "text": "Would you prefer a suite?"}) as provider:
        facts = {"grounding": "Suite Confluence in Lyon."}
        assert concierge.reply("What else?", history=[], language="en", facts=facts).endswith("suite?")
    prompt = provider.call_args.kwargs["prompt"]
    assert prompt.startswith("You are a Meetings & Events enquiry assistant")
    assert "one short, natural sentence" in prompt
    assert concierge.CARD_RULES in prompt and "Bains des Rives" in prompt
    assert json.loads(provider.call_args.kwargs["message"])["facts"] == facts


@pytest.mark.parametrize("text", ["Your reservation is confirmed.", "La table est réservée.",
                                   "The spa is available at 19:00."])
def test_untrusted_commitment_is_replaced_with_tool_result(text):
    with patch.object(concierge, "structured_message", return_value={"kind": "answer", "text": text}):
        assert concierge.reply("Book it.", history=[], language="en",
                               facts={"grounding": "Staff review required."}) == "Staff review required."
        with pytest.raises(concierge.ConciergeUnavailable):
            concierge.reply("Réservez.", history=[], language="fr")


def test_provider_failure_has_no_credential_or_fake_reply():
    with patch.object(concierge, "structured_message", side_effect=RuntimeError("private detail")):
        with pytest.raises(concierge.ConciergeUnavailable) as failure:
            concierge.reply("Hello", history=[], language="en")
    assert "private detail" not in str(failure.value)


@pytest.mark.parametrize("kind,text", [
    ("answer", "The sample menu is €39. Staff can check availability before your booking can be confirmed."),
    ("handoff", "The hotel can review that request. A reservation has not been made."),
    ("answer", "Votre table n’est pas encore réservée. L’équipe doit vérifier la disponibilité."),
])
def test_conditional_replies_preserve_model_wording(kind, text):
    facts = {"grounding": "Bistrot des Quais — 39 €", "context": {"city": "Bordeaux"}}
    with patch.object(concierge, "structured_message", return_value={"kind": kind, "text": text}):
        assert concierge.reply("Table for two?", history=[], language="en", facts=facts) == text


@pytest.mark.parametrize("text", [
    "The sample menu is €900.",
    "There is a pool in the hotel.",
    "The table has not been booked, but I have charged your card.",
])
def test_catalogue_and_transaction_claims_must_be_grounded(text):
    facts = {"grounding": "Bistrot des Quais — 39 €", "context": {"city": "Bordeaux"}}
    with patch.object(concierge, "structured_message", return_value={"kind": "answer", "text": text}):
        assert concierge.reply("Anything else?", history=[], language="en", facts=facts) == facts["grounding"]


def group_enquiry():
    return {"context": {"service": "stay", "group": True, "city": "Lyon", "guests": 100,
                        "date": "2027-03-17", "nights": 2},
            "offers": [{"hotel": "Hôtel des Canuts", "total_eur": 12500}],
            "selected_offer": {"hotel": "Hôtel des Canuts"},
            "grounding": "100 guests in Lyon from March 17 to 19, 2027, at Hôtel des Canuts."}


@pytest.mark.parametrize("text", ["Try a table for 2 guests.", "You arrive 2026-03-17.",
                                   "Your check-out is March 24, 2027.", "Try Hôtel des Deux Rives.",
                                   "Your hotel is in Paris."])
def test_group_reply_cannot_alter_enquiry_or_selected_hotel(text):
    facts = group_enquiry()
    with patch.object(concierge, "structured_message", return_value={"kind": "answer", "text": text}):
        assert concierge.reply("What do you suggest?", history=[], language="en", facts=facts) == facts["grounding"]


def test_group_total_and_explicit_correction():
    facts = group_enquiry()
    text = "Hôtel des Canuts has an indicative group total of €12,500 for 100 guests."
    with patch.object(concierge, "structured_message", return_value={"kind": "answer", "text": text}):
        assert concierge.reply("And the total?", history=[], language="en", facts=facts) == text
    with patch.object(concierge, "structured_message", return_value={"query": "Group stay for 110 guests in Lyon"}):
        assert "110 guests" in concierge.interpret("Actually 110 guests", history=[], language="en",
                                                  facts=facts, today="2026-12-09")["query"]


def test_gather_requirements_does_not_turn_into_search_for_two():
    message = "I'm organizing a large group of 100 and need help gathering requirements for the team."
    with patch.object(concierge, "structured_message", return_value={"query": "Stay for two."}):
        assert concierge.interpret(message, history=[], language="en", facts=group_enquiry(), today="2026-12-09")["query"] == message


def test_group_chips_keep_card_and_decode_entities():
    choices = ["Could we fit 2 guests?", "What&#39;s included in the group offer?", "Which room layouts suit us?"]
    with patch.object(concierge, "structured_message", return_value={"suggestions": choices}):
        assert concierge.suggest(history=[], language="en", facts=group_enquiry()) == [
            "What's included in the group offer?", "Which room layouts suit us?"]


def test_known_date_question_is_invalid_but_confirmation_is_allowed():
    facts = group_enquiry()
    assert concierge.repeats_known_date("Which date do you have in mind?", facts)
    assert concierge.repeats_known_date("Quelle date avez-vous en tête ?", facts)
    assert not concierge.repeats_known_date("I remember your arrival on March 17, 2027.", facts)


def test_model_retries_when_function_reports_question_for_confirmed_field():
    facts = group_enquiry()
    bad = {"kind":"answer","text":"How many people will attend?","asked_fields":["guests"]}
    good = {"kind":"answer","text":"I have 100 guests saved. Which hotel do you prefer?","asked_fields":[]}
    with patch.object(concierge, "structured_message", side_effect=[bad,good]) as provider:
        assert concierge.reply("Do you remember the details?", history=[], language="en", facts=facts) == good["text"]
    assert provider.call_count == 2
    assert "correction" in json.loads(provider.call_args.kwargs["message"])["facts"]


def test_invalid_typed_values_are_marked_for_clarification():
    result = concierge.validated_updates({"guests": -3, "nights": 0, "time": "25:00"},
        message="negative values", history=[], today="2026-12-09")
    assert set(result["invalid_fields"]) == {"guests", "nights", "time"}
    assert "guests" not in result and "nights" not in result and "time" not in result
