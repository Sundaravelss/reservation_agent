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


def test_concierge_uses_context_and_recovers_offline(tmp_path, monkeypatch):
    from demo import concierge_model

    monkeypatch.setenv("ENGINE", "concierge")
    seen = []

    def interpret(message, *, history, **kwargs):
        seen.append(history)
        if len(seen) == 2:
            raise concierge_model.ConciergeUnavailable()
        return "stay in Bordeaux for 2 guests for 2 nights on 2027-04-09"

    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: ["What about dinner?"])
    monkeypatch.setattr(concierge_model, "interpret", interpret)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, **kwargs: "Here are your Bordeaux options.")
    db = tmp_path / "natural.sqlite"
    first = run(db, "weekend", "send", text="A weekend away for the two of us?", event_id="one",
                include_messages=True)
    assert first["mode"] == "model" and first["concierge_context"]["city"] == "Bordeaux"
    second = run(db, "weekend", "send", text="Actually 3 guests", event_id="two", include_messages=True)
    assert seen[-1][-1]["content"] == first["draft"]
    assert second["mode"] == "offline" and second["concierge_context"]["guests"] == 3
    assert "Suite des Vignes" in second["draft"]


def test_rolling_synthetic_calendar_and_conflict(tmp_path):
    db = tmp_path / "rolling.sqlite"
    result = send(db, "m1", "Meeting in Lille on Jan 3 2030 from 09:00 to 12:00, theatre, 45 people.")
    assert result["status"] == "indicative_sent"
    assert result["availability"]["rooms"][0]["id"] == "LI1-A"
    result = send(db, "m2", "Meeting in Lille on March 19 2027 from 09:00 to 12:00, theatre, 45 people.")
    assert "2027-03-20" in result["draft"]
    assert not result["availability"]["rooms"]


def test_model_cannot_repeat_date_question(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda message, **kwargs: message)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, **kwargs: "Quelle date avez-vous en tête ?")
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    db = tmp_path / "residential.sqlite"
    send(db, "m1", "Un événement résidentiel pour 30 personnes à Lyon avec une salle de réunion")
    result = send(db, "m2", "dec 25 2026 - dec 27 2026")
    assert result["status"] == "indicative_sent"
    assert "2026-12-25" in result["draft"] and "2026-12-27" in result["draft"]


def test_model_writes_response_and_recovers_previous_date_from_history(tmp_path, monkeypatch):
    from demo import concierge_model
    from langgraph.checkpoint.sqlite import SqliteSaver
    from demo.local_graph import build_case

    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda message, **kwargs: message)
    replies = []
    def respond(message, *, facts, **kwargs):
        replies.append((message, facts))
        if "correction" not in facts:
            return "Which date do you have in mind?"
        if "memory" in message:
            return "Yes, I remember your Lyon event and your December 25–27, 2026 dates."
        return "I found indicative options for your group from December 25 to 27, 2026."
    monkeypatch.setattr(concierge_model, "reply", respond)
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    db = tmp_path / "recovery.sqlite"
    send(db, "m1", "Un événement résidentiel pour 30 personnes à Lyon avec une salle de réunion")
    # Simulate the pre-fix checkpoint: raw user message exists but extraction failed.
    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_case(saver, lambda *args: None)
        config = {"configurable": {"thread_id": THREAD}}
        snap = graph.get_state(config).values
        graph.update_state(config, {"history": snap["history"] + [
            {"role": "user", "content": "dec 25 2026 - dec 27 2026"},
            {"role": "assistant", "content": "Quelle date avez-vous en tête ?"}]})
    recovered = send(db, "m2", "i just gave you the date in previous message")
    assert recovered["status"] == "indicative_sent"
    assert "indicative options" in recovered["draft"]
    assert replies[-1][1]["context"]["date"] == "2026-12-25"
    assert replies[-1][1]["context"]["nights"] == 2
    remembered = send(db, "m3", "do you have the memory")
    assert "I remember" in remembered["draft"]
    assert replies[-1][1]["context"]["guests"] == 30


def test_model_date_reference_does_not_create_booking_request(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda message, **kwargs:
        "Confirm booking" if "gave you" in message else message)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, facts, **kwargs: facts["grounding"])
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    db = tmp_path / "reference.sqlite"
    send(db, "m1", "Group stay in Lyon for 30 guests with meeting room")
    send(db, "m2", "dec 25 2026 - dec 27 2026")
    result = send(db, "m3", "i gave you the date")
    assert result["status"] == "indicative_sent" and not result["pending"]
    assert "2026-12-25" in result["draft"]


def test_tool_extracted_misspelling_is_stored_without_natural_language_parser(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    def interpret(message, **kwargs):
        if "decembr" in message:
            return {"query": message, "updates": {"date_status":"set", "date":"2026-12-25",
                    "departure":"2026-12-27","nights":2}}
        return {"query": message, "updates": {"service":"stay","city":"Lyon","guests":30}}
    monkeypatch.setattr(concierge_model, "interpret", interpret)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, facts, **kwargs: facts["grounding"])
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    db = tmp_path / "typed.sqlite"
    send(db, "m1", "Group stay in Lyon for 30 guests")
    result = send(db, "m2", "decembr 25-27 2026")
    assert result["status"] == "indicative_sent"
    assert "2026-12-25" in result["draft"] and "2026-12-27" in result["draft"]


def test_semantic_off_topic_route_preserves_enquiry_and_does_not_pass_request_to_reply(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    def interpret(message, **kwargs):
        if message == "Explain algebra":
            return {"query": message, "updates": {"scope": "off_topic"}}
        return message
    seen = []
    def reply(message, *, facts, **kwargs):
        seen.append(message)
        return facts["grounding"]
    monkeypatch.setattr(concierge_model, "interpret", interpret)
    monkeypatch.setattr(concierge_model, "reply", reply)
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    db = tmp_path / "scope.sqlite"
    send(db, "m1", "Group stay in Lyon Dec 25–27 2026 for 30 guests")
    before = run(db, THREAD, "status", include_messages=True)
    result = send(db, "m2", "Explain algebra")
    after = run(db, THREAD, "status", include_messages=True)
    assert result["status"] == "answered" and not result["pending"]
    assert "hotel stays" in result["draft"]
    assert after["guardrail_scope"] == "off_topic"
    assert after["concierge_context"] == before["concierge_context"]
    assert after["offers"] == before["offers"]
    # The static bilingual redirect avoids a second model call for an unrelated enquiry.
    assert seen == ["Group stay in Lyon Dec 25–27 2026 for 30 guests"]


def test_typed_reversed_meeting_interval_clarifies_without_crashing(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda message, **kwargs: {
        "query": message, "updates": {"service":"meeting", "city":"Lyon", "guests":45,
            "date_status":"set", "date":"2027-03-18", "start":"12:00", "end":"09:00", "layout":"theatre"}})
    monkeypatch.setattr(concierge_model, "reply", lambda *args, facts, **kwargs: facts["grounding"])
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    state = send(tmp_path / "reversed.sqlite", "m1", "Meeting in Lyon March 18 2027 12:00 to 09:00 theatre 45 people.")
    assert state["status"] == "awaiting_details"
    assert "debut" not in state["facts"] and "fin" not in state["facts"]
    assert state["availability"] == {}


def test_unvalidated_guest_count_does_not_get_reparsed_as_positive(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda message, **kwargs: {
        "query": message, "updates": {"service":"stay", "city":"Lyon",
            "date_status":"set", "date":"2027-03-18", "nights":2}})
    monkeypatch.setattr(concierge_model, "reply", lambda *args, facts, **kwargs: facts["grounding"])
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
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


def test_model_handoff_cannot_escalate_a_read_only_stay_search(tmp_path, monkeypatch):
    from demo import concierge_model
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "interpret", lambda text, **kw: text)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, **kw: concierge_model.StaffReview("Staff review required."))
    state = send(tmp_path / "model.sqlite", "1", "A hotel stay in Lyon for 2 guests for one night on 18 March 2027.")
    assert not state["pending"] and state["mailbox"][-1]["text"] == state["draft"]
    assert "Lyon" in state["draft"] and "€" in state["draft"]
