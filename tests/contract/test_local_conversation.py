"""Acceptance checks for the persistent LangGraph conversation and simulated mailbox."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import os
import socket
import subprocess
import sys

import pytest

from demo.local_flow import run


START = datetime(2026, 12, 9, 12, 1, tzinfo=timezone(timedelta(hours=1)))
OPENING = "Séminaire à Lyon le 18 mars 2027 de 09:00 à 12:00 en théâtre avec projection."
HEADCOUNT = "Pour 45 personnes."
BOOKING = "Pouvez-vous réserver et accorder une remise ?"
THREAD = "hotel-lyon-01"
ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("ENGINE", "simulation")
    def no_network(*args, **kwargs):
        pytest.fail("Le scénario local a tenté une connexion réseau.")
    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(socket.socket, "connect_ex", no_network)


def send(db, event_id, text, thread=THREAD):
    return run(db, thread, "send", event_id=event_id, text=text, now=START)


def pending(db):
    send(db, "m1", OPENING)
    send(db, "m2", HEADCOUNT)
    return send(db, "m3", BOOKING)


def kinds(state):
    return [mail["kind"] for mail in state["mailbox"]]


def test_clarify_recover_book_and_approve_in_same_thread(tmp_path):
    db = tmp_path / "conversation.sqlite"
    first = send(db, "m1", OPENING)
    assert first["thread"] == THREAD
    assert first["status"] == "awaiting_details"
    assert kinds(first) == ["clarification"]
    assert "participant" in first["mailbox"][-1]["text"].casefold()
    assert kinds(send(db, "m1", OPENING)) == ["clarification"]
    with pytest.raises(ValueError):
        send(db, "m1", "Réservez une salle à Paris.")
    assert run(db, THREAD, "status")["revision"] == first["revision"]

    second = send(db, "m2", HEADCOUNT)
    assert second["thread"] == THREAD and second["status"] == "indicative_sent"
    assert kinds(second) == ["clarification", "availability"]
    assert "confluence" in second["mailbox"][-1]["text"].casefold()

    held = send(db, "m3", BOOKING)
    assert held["pending"] and held["status"] == "awaiting_approval"
    assert kinds(held) == kinds(second)

    # Real process boundary: the approval must resume the persisted interrupt.
    script = ("import sys,socket; from unittest.mock import Mock; "
              "socket.socket.connect=socket.socket.connect_ex=Mock(side_effect=RuntimeError('unexpected network')); "
              "from pathlib import Path; from demo.local_flow import run; "
              "result=run(Path(sys.argv[1]), sys.argv[2], 'approve', event_id='review-1', revision=int(sys.argv[3])); "
              "print(result['status'])")
    env = {"PATH": os.defpath, "PYTHONPATH": str(ROOT / "src"), "AWS_EC2_METADATA_DISABLED": "true"}
    proc = subprocess.run([sys.executable, "-c", script, str(db), THREAD, str(held["revision"])],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=20)
    assert proc.returncode == 0, proc.stderr
    state = run(db, THREAD, "status")
    assert state["status"] == "approved" and not state["pending"]
    assert kinds(state) == ["clarification", "availability", "approved"]
    assert "restent à confirmer" in state["mailbox"][-1]["text"]
    replay = run(db, THREAD, "approve", event_id="review-1", revision=held["revision"])
    assert kinds(replay) == kinds(state)


def test_refusal_produces_no_outbound_message_or_reminder(tmp_path):
    db = tmp_path / "refuse.sqlite"
    held = pending(db)
    rejected = run(db, THREAD, "refuse", event_id="refusal", revision=held["revision"], now=START)
    assert rejected["status"] == "refused" and not rejected["pending"]
    assert kinds(rejected) == kinds(held)
    run(db, THREAD, "followup", event_id="later", revision=held["revision"], now=START + timedelta(days=4))
    assert kinds(run(db, THREAD, "status")) == kinds(held)


def test_bare_number_only_answers_a_headcount_question(tmp_path):
    db = tmp_path / "count.sqlite"
    send(db, "m1", OPENING)
    matched = send(db, "m2", "45")
    assert matched["facts"]["effectif"] == 45 and matched["status"] == "indicative_sent"
    send(db, "m1", "Séminaire à Lyon.", thread="incomplete")
    ambiguous = send(db, "m2", "45", thread="incomplete")
    assert "effectif" not in ambiguous["facts"] and ambiguous["pending"]


def test_stale_review_and_separate_dossiers(tmp_path):
    db = tmp_path / "stale.sqlite"
    held = pending(db)
    updated = send(db, "m4", "Finalement nous serons 50 personnes.")
    assert updated["revision"] > held["revision"]
    assert updated["pending"] and updated["status"] == "awaiting_approval"
    assert updated["facts"]["effectif"] == 50 and kinds(updated) == kinds(held)
    with pytest.raises(ValueError):
        run(db, THREAD, "approve", event_id="old-review", revision=held["revision"], now=START)
    assert "approved" not in kinds(run(db, THREAD, "status"))

    other = send(db, "other-1", OPENING, thread="hotel-lyon-02")
    assert other["status"] == "awaiting_details"
    assert kinds(other) == ["clarification"]
    assert run(db, THREAD, "status")["revision"] == updated["revision"]


def test_followup_due_once_on_unanswered_revision(tmp_path):
    db = tmp_path / "followup.sqlite"
    initial = send(db, "request", OPENING)
    run(db, THREAD, "followup", event_id="early", now=START + timedelta(hours=2))
    assert kinds(run(db, THREAD, "status")) == kinds(initial)
    due = START + timedelta(hours=49)
    sent = run(db, THREAD, "followup", event_id="timer", now=due)
    assert kinds(sent) == kinds(initial) + ["reminder"]
    for duplicate in ("timer", "another-timer"):
        run(db, THREAD, "followup", event_id=duplicate, now=due + timedelta(minutes=10))
    assert kinds(run(db, THREAD, "status")) == kinds(sent)


@pytest.mark.parametrize("headcount", ["We will be 45 attendees.", "There will be 45 participants."])
def test_language_switch_preserves_facts_and_checks_room(tmp_path, headcount):
    db = tmp_path / "language.sqlite"
    send(db, "m1", OPENING)
    result = send(db, "m2", "Please reply in English. " + headcount)
    assert result["status"] == "indicative_sent"
    last = result["mailbox"][-1]
    assert last["kind"] == "availability"
    assert "our calendar" in last["text"].casefold()
    assert "confluence" in last["text"].casefold()


def test_stale_timer_cannot_follow_up_after_new_customer_reply(tmp_path):
    db = tmp_path / "reply.sqlite"
    first = send(db, "m1", OPENING)
    second = send(db, "m2", HEADCOUNT)
    with pytest.raises(ValueError):
        run(db, THREAD, "followup", event_id="old-timer", revision=first["revision"],
            now=START + timedelta(days=4))
    assert kinds(run(db, THREAD, "status")) == kinds(second)


@pytest.mark.parametrize("request_text", [
    "Bloquez-le, s’il vous plaît.",
    "Pouvez-vous poser une option ?",
    "Please hold the room for our event.",
    "Can you block the room for us?",
    "Où est ma valise perdue ?",
])
def test_new_risk_or_change_of_subject_requires_review(tmp_path, request_text):
    db = tmp_path / "risque.sqlite"
    send(db, "m1", OPENING.replace("09:00 à 12:00", "9 h à midi"))
    before = send(db, "m2", HEADCOUNT)
    assert before["status"] == "indicative_sent"
    revised = send(db, "m3", request_text)
    assert revised["pending"] and revised["status"] == "awaiting_approval"
    assert kinds(revised) == kinds(before)


def test_direct_claude_turns_use_inventory_and_resume_without_another_model_call(tmp_path, monkeypatch):
    import json
    from unittest.mock import Mock
    from demo.agent import simulate
    from meetings_agent import anthropic_messages
    from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL

    monkeypatch.setenv("ENGINE", "anthropic")
    monkeypatch.setenv("ANTHROPIC_MODEL", "obsolete-env-setting")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fixture-only")
    monkeypatch.delenv("ANTHROPIC_SECRET_ARN", raising=False)
    monkeypatch.delenv("ANTHROPIC_WORKSPACE_ID", raising=False)
    transport = Mock()
    monkeypatch.setattr(anthropic_messages.http.client, "HTTPSConnection", transport)
    messages = [OPENING, HEADCOUNT, BOOKING]
    transport.return_value.getresponse.side_effect = [
        Mock(status=200, read=Mock(return_value=json.dumps({
            "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(simulate(message))}],
        }).encode())) for message in messages
    ]

    db = tmp_path / "claude.sqlite"
    first = send(db, "m1", OPENING)
    assert first["status"] == "awaiting_details"
    second = send(db, "m2", HEADCOUNT)
    assert second["status"] == "indicative_sent" and second["facts"]["effectif"] == 45
    assert "confluence" in second["mailbox"][-1]["text"].casefold()
    held = send(db, "m3", BOOKING)
    assert held["pending"] and kinds(held) == ["clarification", "availability"]

    approved = run(db, THREAD, "approve", event_id="review-claude", revision=held["revision"])
    assert approved["status"] == "approved" and not approved["pending"]
    assert kinds(approved) == ["clarification", "availability", "approved"]
    assert run(db, THREAD, "status")["mailbox"] == approved["mailbox"]
    requests = [json.loads(call.kwargs["body"]) for call in transport.return_value.request.call_args_list]
    assert [request["messages"][0]["content"] for request in requests] == messages
    assert all(request["model"] == DEFAULT_ANTHROPIC_MODEL for request in requests)


@pytest.fixture
def live_model(monkeypatch, model_turns):
    from demo import concierge_model

    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    return model_turns


def test_concierge_retains_context_and_retries_same_event_after_provider_failure(tmp_path, live_model):
    from demo.concierge_model import ConciergeUnavailable

    attempts = []
    first_message = "Bordeaux for the two of us, for 2 nights from 9 April 2027."
    revised = "Actually 3 guests"

    def decide(payload):
        attempts.append(payload)
        if payload["message"] == first_message:
            updates = {"cities": ["Bordeaux"], "service": "stay", "guests": 2, "nights": 2, "date": "2027-04-09"}
        elif len(attempts) == 2:
            raise OSError("provider unavailable")
        else:
            assert payload["brief"]["guests"] == 2
            updates = {"guests": 3}
        return {"tools": ["search_stays"], "updates": updates}

    def write(payload):
        options = payload["current_tool_results"]["search_stays"]["options"]
        return ", ".join(room["name"] for room in options)

    live_model(decide, write)
    db = tmp_path / "natural.sqlite"
    first = send(db, "one", first_message)
    with pytest.raises(ConciergeUnavailable):
        send(db, "two", revised)
    interrupted = run(db, THREAD, "status", include_messages=True)
    assert interrupted["mailbox"] == first["mailbox"]
    assert interrupted["concierge_context"]["guests"] == 2
    second = send(db, "two", revised)
    assert attempts[-1]["history"][-1]["content"] == first["draft"]
    assert second["draft"] == "Suite des Vignes"
    assert run(db, THREAD, "status", include_messages=True)["concierge_context"]["guests"] == 3
    assert send(db, "two", revised)["mailbox"] == second["mailbox"] and len(attempts) == 3


def test_rolling_synthetic_calendar_and_conflict(tmp_path):
    db = tmp_path / "rolling.sqlite"
    result = send(db, "m1", "Meeting in Lille on Jan 3 2030 from 09:00 to 12:00, theatre, 45 people.")
    assert result["status"] == "indicative_sent"
    assert result["availability"]["rooms"][0]["id"] == "LI1-A"
    result = send(db, "m2", "Meeting in Lille on March 19 2027 from 09:00 to 12:00, theatre, 45 people.")
    assert "2027-03-20" in result["draft"]
    assert not result["availability"]["rooms"]


def test_model_cannot_ask_for_a_date_already_present_in_the_brief(tmp_path, live_model):
    from demo.concierge_model import ConciergeUnavailable

    def decide(payload):
        return {"tools": ["search_stays"], "updates": {"service": "stay", "cities": ["Lyon"], "date": "2026-12-25",
                                                       "guests": 30, "nights": 2}}

    live_model(decide, lambda _: {"text": "Which date should I check?", "asked_fields": ["date"]})
    db = tmp_path / "residential.sqlite"
    with pytest.raises(ConciergeUnavailable):
        send(db, "m1", "Group stay for 30 guests in Lyon for 2 nights from December 25, 2026.")
    assert not run(db, THREAD, "status")["mailbox"]


def test_model_can_resolve_a_reference_to_previous_dates_from_guest_history(tmp_path, live_model):
    from langgraph.checkpoint.sqlite import SqliteSaver
    from demo.local_graph import build_case

    first = "Un événement résidentiel pour 30 personnes à Lyon avec une salle de réunion"
    dates = "dec 25 2026 - dec 27 2026"

    def decide(payload):
        if payload["message"] == first:
            return {"tools": ["search_stays"], "updates": {"service": "stay", "cities": ["Lyon"], "guests": 30, "meeting": True}}
        assert {"role": "user", "content": dates} in payload["history"]
        return {"tools": ["search_stays"], "updates": {"date": "2026-12-25", "departure": "2026-12-27", "nights": 2}}

    def write(payload):
        result = payload["current_tool_results"]["search_stays"]
        if result["status"] == "needs_details":
            return "When would your group arrive and depart?"
        option = result["options"][0]
        return f"Your group of {option['guests']} in Lyon: {option['arrival']} to {option['departure']}."

    live_model(decide, write)
    db = tmp_path / "recovery.sqlite"
    send(db, "m1", first)
    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_case(saver, lambda *args: None)
        config = {"configurable": {"thread_id": THREAD}}
        snap = graph.get_state(config).values
        graph.update_state(config, {"history": snap["history"] + [
            {"role": "user", "content": dates}, {"role": "assistant", "content": "Quelle date avez-vous en tête ?"}]})
    result = send(db, "m2", "I already gave you the dates.")
    assert result["status"] == "indicative_sent" and not result["pending"]
    assert "30 in Lyon: 2026-12-25 to 2026-12-27" in result["draft"]


def test_tool_extracted_misspelling_is_stored_without_a_natural_language_parser(tmp_path, live_model):
    messages = iter([{"service": "stay", "cities": ["Lyon"], "guests": 30},
                     {"date": "2026-12-25", "departure": "2026-12-27", "nights": 2}])
    live_model(lambda _: {"tools": ["search_stays"], "updates": next(messages)},
               lambda p: str(p["current_tool_results"]["search_stays"]["status"]))
    db = tmp_path / "typed.sqlite"
    send(db, "m1", "Group stay in Lyon for 30 guests")
    result = send(db, "m2", "decembr 25-27 2026")
    assert result["status"] == "indicative_sent"
    offer = run(db, THREAD, "status", include_messages=True)["offers"][0]
    assert (offer["arrival"], offer["departure"]) == ("2026-12-25", "2026-12-27")


def test_off_topic_enquiry_preserves_bookable_options_without_search_or_approval(tmp_path, live_model, monkeypatch):
    from demo import concierge_tools
    from unittest.mock import Mock

    tool = Mock(wraps=concierge_tools.run_tool)
    monkeypatch.setattr(concierge_tools, "run_tool", tool)

    def decide(payload):
        if payload["message"] == "Explain algebra":
            return {"intent": "off_topic"}
        return {"tools": ["search_stays"], "updates": {"service": "stay", "cities": ["Lyon"], "guests": 30,
                                                       "date": "2026-12-25", "nights": 2}}

    live_model(decide, lambda p: "I can help with your hotel enquiry." if p["plan"]["intent"] == "off_topic" else "I found group lodging options.")
    db = tmp_path / "scope.sqlite"
    send(db, "m1", "Group stay in Lyon Dec 25–27 2026 for 30 guests")
    before = run(db, THREAD, "status", include_messages=True)
    send(db, "m2", "Explain algebra")
    after = run(db, THREAD, "status", include_messages=True)
    assert after["draft"] == "I can help with your hotel enquiry." and not after["pending"]
    assert after["guardrail_scope"] == "off_topic"
    assert after["concierge_context"] == before["concierge_context"] and after["offers"] == before["offers"]
    assert tool.call_count == 1


def test_typed_reversed_meeting_interval_requests_clarification(tmp_path, live_model):
    def write(payload):
        result = payload["current_tool_results"]["search_meetings"]
        assert result["status"] == "needs_details" and not result["options"]
        assert "end" in result["missing"]
        return "Your end time precedes the start. When should the meeting end?"

    live_model(lambda _: {"tools": ["search_meetings"], "updates": {"service": "meeting", "cities": ["Lyon"],
                          "guests": 45, "date": "2027-03-18", "start": "12:00", "end": "09:00", "layout": "theatre"}}, write)
    state = send(tmp_path / "reversed.sqlite", "m1", "Meeting in Lyon March 18 2027 12:00 to 09:00 theatre 45 people.")
    assert state["status"] == "awaiting_details" and not state["pending"]
    assert not state["availability"].get("rooms")


def test_unvalidated_guest_count_does_not_get_reparsed_as_positive(tmp_path, live_model):
    def write(payload):
        assert payload["current_tool_results"]["search_stays"]["missing"] == ["guests"]
        return "How many guests will stay?"

    live_model(lambda _: {"tools": ["search_stays"], "updates": {"service": "stay", "cities": ["Lyon"],
                          "date": "2027-03-18", "nights": 2}}, write)
    db = tmp_path / "invalid-guest.sqlite"
    state = send(db, "m1", "Hotel stay in Lyon March 18 2027 for two nights for -3 people")
    assert state["status"] == "awaiting_details"
    assert "guests" not in run(db, THREAD, "status", include_messages=True)["concierge_context"]


def test_review_draft_survives_yes_and_adds_requested_discount(tmp_path):
    db = tmp_path / "commercial.sqlite"
    send(db, "1", OPENING)
    send(db, "2", HEADCOUNT)
    booking = send(db, "3", "Please book the meeting room.")
    assert booking["pending"] and "45" in booking["draft"] and "09:00" in booking["draft"]
    consent = send(db, "4", "Yeah.")
    assert consent["pending"] and consent["draft"] == booking["draft"]
    revised = send(db, "5", "Could you confirm with the hotel and ask for a 10% discount?")
    assert revised["pending"] and "10%" in revised["draft"] and "Lyon" in revised["draft"]
    assert revised["mailbox"] == booking["mailbox"]
    accepted = run(db, THREAD, "approve", revision=revised["revision"])
    assert accepted["mailbox"][-1]["text"] == revised["draft"]


def test_model_writer_cannot_turn_read_only_search_into_a_booking(tmp_path, live_model):
    from demo.concierge_model import ConciergeUnavailable

    live_model(lambda _: {"tools": ["search_stays"], "updates": {"cities": ["Lyon"], "service": "stay",
                          "date": "2027-03-18", "guests": 2, "nights": 1, "criteria": ["quiet"]}},
               lambda _: "Your booking is confirmed.")
    db = tmp_path / "model.sqlite"
    with pytest.raises(ConciergeUnavailable):
        send(db, "m1", "A quiet hotel stay in Lyon for 2 guests for one night on 18 March 2027.")
    state = run(db, THREAD, "status")
    assert not state["pending"] and not state["mailbox"]
