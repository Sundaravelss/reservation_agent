from demo.chat_actions import apply
from demo import concierge_tools


def test_partial_catalogue_outage_retains_the_other_result(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    real_lookup = concierge_tools.run_tool
    calls = []

    def lookup(name, *args, **kwargs):
        calls.append(name)
        if name == "search_meetings":
            raise TimeoutError
        return real_lookup(name, *args, **kwargs)

    monkeypatch.setattr(concierge_tools, "run_tool", lookup)
    def write(payload):
        results = payload["current_tool_results"]
        assert results["search_meetings"]["status"] == "unavailable"
        assert results["discover_hotels"]["options"]
        return "I can compare the catalogue properties in Paris. I couldn't check the meeting calendar just now."

    model_turns(lambda _: {"tools": ["search_meetings", "discover_hotels"], "updates": {"cities": ["Paris"]}}, write)
    state = apply("partial", "send", text="Compare hotels and check meeting availability in Paris.", event_id="1")
    assert calls == ["search_meetings"] * 3 + ["discover_hotels"]
    assert state["pending"] is False
    assert len(state["mailbox"]) == 1


def test_quote_question_uses_only_planned_tools(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "quote.sqlite"))
    calls = []
    real_lookup = concierge_tools.run_tool

    def lookup(name, *args, **kwargs):
        calls.append(name)
        return real_lookup(name, *args, **kwargs)

    monkeypatch.setattr(concierge_tools, "run_tool", lookup)
    message = "Ask for a formal quote for a meeting in Paris or Nice."
    model_turns(lambda _: {"intent": "commercial", "action": "quote", "action_evidence": message,
                           "updates": {"service": "meeting", "cities": ["Paris", "Nice"]}}, lambda _: "")
    state = apply("quote", "send", text=message, event_id="1")
    assert calls == []
    assert state["pending"] and state["review_team"] == "commercial"
    assert "Paris" in state["draft"] and "Nice" in state["draft"] and "€" not in state["draft"]


def test_acknowledgement_after_discovery_does_not_issue_another_offer(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "ack.sqlite"))

    def decide(payload):
        if payload["message"] == "Thanks":
            return {"intent": "acknowledge"}
        return {"intent": "discover", "tools": ["discover_hotels"], "updates": {"cities": ["Nice"]}}

    model_turns(decide, lambda payload: "You're welcome." if payload["message"] == "Thanks" else "Here are the Nice options.")
    first = apply("discovery", "send", text="Compare hotels in Nice.", event_id="1")
    assert first["status"] == "indicative_sent"
    followup = apply("discovery", "send", text="Thanks", event_id="2")
    assert followup["status"] == "answered" and not followup["pending"]


def test_conflicting_reservation_cannot_open_an_amendment_or_cancellation(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "existing.sqlite"))
    message = "Cancel my Lyon reservation DEMO-1042"
    model_turns(lambda _: {"intent": "commercial", "action": "cancel", "action_evidence": message,
                           "updates": {"cities": ["Lyon"], "reference": "DEMO-1042"},
                           "tools": ["lookup_reservation"]},
                lambda p: "The demo record lists Paris. Did you mean that booking or a different one in Lyon?")
    state = apply("conflict", "send", text=message, event_id="1")
    assert state["status"] == "awaiting_details" and not state["pending"]
    assert "Paris" in state["draft"] and "Lyon" in state["draft"]


def test_accepting_specific_draft_offer_with_incomplete_brief(tmp_path, monkeypatch, model_turns):
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "draft.sqlite"))
    first = "We have only decided on Paris and Nice."
    def decide(p):
        if p["message"] == first:
            return {"intent": "answer", "updates": {"cities": ["Paris", "Nice"]}}
        assert p["pending"]["offered_draft_action"] == "quote"
        return {"intent": "acknowledge", "accepts_previous_draft_offer": True, "action_evidence": p["message"]}
    model_turns(decide, lambda p: {"text": "Would you like me to draft a request for a formal quote?",
                                   "asked_fields": [], "offered_draft_action": "quote"})
    apply("draft", "send", text=first, event_id="1")
    state = apply("draft", "send", text="That would help, yes.", event_id="2")
    assert state["pending"] and "formal quote" in state["draft"] and "Paris" in state["draft"]
