import re

from fastapi.testclient import TestClient

from demo.local_api import app


def test_chat_served_with_local_assets():
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assets = re.findall(r'(?:src|href)=["\'](/static/[^"\']+)["\']', page.text)
        assert assets
        assert all(client.get(asset).status_code == 200 for asset in assets)


def test_swagger_and_simulated_commercial_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert "/cases/{thread}/followup" in client.get("/openapi.json").json()["paths"]
        base = "/cases/seminaire"
        text = "Séminaire à Lyon. Pouvez-vous accorder une remise ?"
        message = {"event_id": "courriel-1", "text": text}
        held = client.post(base + "/messages", json=message).json()
        history = [{**message, "revision": 1}]
        assert held["messages"] == history and held["engine"] == "simulation"
        assert client.post(base + "/messages", json=message).json()["messages"] == history
        assert held["pending"] and held["mailbox"] == []
        assert client.post(base + "/approve", json={"revision": held["revision"] + 1}).status_code == 409
        for invalid_revision in (True, "1"):
            assert client.post(base + "/approve", json={"revision": invalid_revision}).status_code == 422
        assert client.get(base).json()["pending"]
        edited = "Notre équipe commerciale étudie votre demande de remise."
        result = client.post(base + "/approve", json={"revision": held["revision"], "text": edited})
        assert result.status_code == 200
        assert [mail["text"] for mail in result.json()["mailbox"]] == [edited]
        assert client.get(base).json()["status"] == "approved"
        assert client.get(base).json()["messages"] == history
        assert client.get("/cases/other").json()["messages"] == []
        assert client.post(base + "/followup", json={"revision": 1, "now": "2026-12-10T09:00:00"}).status_code == 422


def test_suggestions_checkpointed_and_known_to_next_turn(tmp_path, monkeypatch, model_turns):
    from demo import concierge_model

    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    seen = []
    calls = []

    def suggest(**kwargs):
        calls.append(kwargs)
        return ["Ask about Lyon", "Explore a stay in Nice"] if not kwargs["history"] else ["Compare the rates"]

    def decide(payload):
        seen.append(payload["pending"]["suggested_guest_messages"])
        return {"updates": {"service": "stay", "cities": ["Nice"]}, "tools": ["discover_hotels"]}

    monkeypatch.setattr(concierge_model, "suggest", suggest)
    model_turns(decide, lambda payload: "Here are your Nice options.")
    with TestClient(app) as client:
        url = "/cases/suggestions"
        initial = client.post(url + "/suggestions", json={"language": "en"}).raise_for_status().json()
        assert len(calls) == 1 and initial["revision"] == 0 and initial["mailbox"] == []
        assert client.get(url).json()["suggestions"] == initial["suggestions"]
        client.post(url + "/suggestions", json={"language": "en"}).raise_for_status()
        assert len(calls) == 1
        msg = {"text": "Your second suggestion please", "event_id": "m1", "language": "en"}
        state = client.post(url + "/messages", json=msg).raise_for_status().json()
        assert seen == [initial["suggestions"]] and len(calls) == 1
        assert state["suggestions"] == [] and state["suggestions_language"] is None
        assert state["concierge_context"]["city"] == "Nice"
        refreshed = client.post(url + "/suggestions", json={"language": "en"}).raise_for_status().json()
        assert calls[-1]["history"][-1]["content"] == state["draft"]
        assert refreshed["suggestions"] == ["Compare the rates"] and refreshed["revision"] == state["revision"]
        assert client.post(url + "/messages", json=msg).json()["suggestions"] == refreshed["suggestions"]
        assert len(calls) == 2


def test_selected_suggestion_requires_current_card_and_retries_once(tmp_path, monkeypatch, model_turns):
    from demo import concierge_model

    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "pick.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    seen = []
    def decide(payload):
        seen.append(payload["pending"])
        if payload["message"].startswith("Hotel stay"):
            return {"tools": ["search_stays"], "updates": {"service": "stay", "cities": ["Lyon"],
                    "date": "2027-03-17", "nights": 2, "guests": 100}}
        if "second hotel" in payload["message"]:
            return {"intent": "answer", "selection": 2}
        return {"intent": "answer", "tools": ["search_stays"]}
    def compose(payload):
        options = payload["current_tool_results"]["search_stays"]["options"]
        return {"text": "Group offers include " + ", ".join(o["hotel"] for o in options) + ".",
                "option_ids": [o["id"] for o in options], "asked_fields": []}
    model_turns(decide, compose)
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: ["Help me gather group requirements."])
    with TestClient(app) as client:
        url = "/cases/group"
        first = client.post(url + "/messages", json={"event_id": "m1", "text":
            "Hotel stay in Lyon from 2027-03-17 for 2 nights for 100 guests.", "language": "en"}).raise_for_status().json()
        first = client.post(url + "/suggestions", json={"language": "en"}).raise_for_status().json()
        label = first["suggestions"][0]
        pick = {"event_id": "m2", "language": "en", "text": label,
                "suggestion": {"revision": first["revision"], "text": label}}
        assert client.post(url + "/messages", json={**pick, "text": "Book another city"}).status_code == 409
        second = client.post(url + "/messages", json=pick).raise_for_status().json()
        assert seen[-1]["offers"] == first["offers"] and seen[-1]["selected_suggestion"] == label
        assert first["offers"] and all(o["guests"] == 100 for o in first["offers"])
        assert second["concierge_context"]["guests"] == 100
        assert second["concierge_context"]["date"] == "2027-03-17"
        assert client.post(url + "/messages", json=pick).json()["revision"] == second["revision"]
        assert client.post(url + "/messages", json={**pick, "event_id": "stale"}).status_code == 409
        chosen = client.post(url + "/messages", json={"event_id": "m3", "language": "en",
            "text": "I choose the second hotel."}).raise_for_status().json()
        assert chosen["selected_offer"] == second["offers"][1]


def test_saved_group_card_reprices_without_sending_a_message(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from langgraph.checkpoint.sqlite import SqliteSaver
    from demo.local_graph import build_case

    database = tmp_path / "old.sqlite"
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(database))
    monkeypatch.setenv("ENGINE", "simulation")
    old = {"service": "stay", "city": "Lyon", "date": "2027-03-17", "nights": 2, "guests": 100}
    with closing(sqlite3.connect(database)) as conn:
        graph = build_case(SqliteSaver(conn), lambda *args: None)
        graph.update_state({"configurable": {"thread_id": "older"}},
            {"concierge_context": old, "status": "indicative_sent", "revision": 3,
             "event": {"at":"2026-12-09T12:01:00+01:00"}, "draft": "Previous inventory response",
             "suggestions": ["Try four?"], "suggestions_language": "en"}, as_node="suggest")
    with TestClient(app) as client:
        assert client.get("/cases/older").json()["suggestions_language"] is None
        refreshed = client.post("/cases/older/suggestions", json={"language":"en"}).raise_for_status().json()
        assert refreshed["revision"] == 3 and refreshed["mailbox"] == []
        assert refreshed["offers"] and refreshed["offers"][0]["guests"] == 100
        assert refreshed["draft"] == "Previous inventory response"
        assert client.get("/cases/older").json()["offers"] == refreshed["offers"]


def test_multisite_event_quote_routes_to_central_sales(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "event.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    with TestClient(app) as client:
        state = client.post("/cases/event/messages", json={"event_id": "multi",
            "text": "Un séminaire à Lyon et Paris pour 45 participants. Pouvez-vous préparer un devis ?"}).raise_for_status().json()
        assert state["pending"] and state["review_team"] == "central" and not state["mailbox"]
        reply = client.post("/cases/event/approve", json={"revision": state["revision"]}).raise_for_status().json()
        assert reply["status"] == "approved" and len(reply["mailbox"]) == 1


def test_moderation_blocks_input_before_persisting_and_screens_output(tmp_path, monkeypatch):
    from meetings_agent import guardrails
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "guarded.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    monkeypatch.setattr(guardrails, "allows", lambda text, *, source: source == "INPUT" and text != "blocked fixture")
    with TestClient(app) as client:
        base = "/cases/moderation"
        blocked = client.post(base + "/messages", json={"event_id":"bad","text":"blocked fixture"})
        assert blocked.status_code == 403
        assert client.get(base).json()["messages"] == []
        accepted = client.post(base + "/messages", json={"event_id":"good","text":"Hotel in Lyon"})
        assert accepted.status_code == 200
        result = accepted.json()
        assert "cannot share that response" in result["draft"]
        assert result["mailbox"][-1]["text"] == result["draft"]


def test_required_moderation_misconfiguration_blocks_api_before_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "required.sqlite"))
    monkeypatch.setenv("ACCOR_GUARDRAIL_REQUIRED", "1")
    monkeypatch.delenv("ACCOR_GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("ACCOR_GUARDRAIL_VERSION", raising=False)
    with TestClient(app) as client:
        blocked = client.post("/cases/required/messages", json={"event_id":"m1","text":"Hotel in Lyon"})
        assert blocked.status_code == 503
    assert not (tmp_path / "required.sqlite").exists()


def test_required_grounding_misconfiguration_blocks_api_before_state(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "required-grounding.sqlite"))
    monkeypatch.setenv("ACCOR_GROUNDING_REQUIRED", "1")
    monkeypatch.delenv("ACCOR_GROUNDING_GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("ACCOR_GROUNDING_GUARDRAIL_VERSION", raising=False)
    with TestClient(app) as client:
        blocked = client.post("/cases/required/messages", json={"event_id":"m1","text":"Hotel in Lyon"})
        assert blocked.status_code == 503
    assert not (tmp_path / "required-grounding.sqlite").exists()


def test_unedited_prior_draft_is_checked_before_approval(tmp_path, monkeypatch):
    from meetings_agent import guardrails
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "approved.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    with TestClient(app) as client:
        base = "/cases/review-moderation"
        pending = client.post(base + "/messages", json={"event_id":"m1","text":"Séminaire à Lyon. Pouvez-vous accorder une remise ?"}).raise_for_status().json()
        assert pending["pending"]
        monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "example")
        monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", "1")
        monkeypatch.setattr(guardrails, "allows", lambda text, *, source: False)
        response = client.post(base + "/approve", json={"revision":pending["revision"]})
        assert response.status_code == 403
        assert client.get(base).json()["pending"]


def test_hosted_safety_layers_apply_in_one_conversation(tmp_path, monkeypatch, model_turns):
    from unittest.mock import Mock
    from demo import concierge_model

    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "guarded-hosted.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_GUARDRAIL_REQUIRED", "1")
    monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "moderationfixture")
    monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", "3")
    monkeypatch.setenv("ACCOR_GROUNDING_REQUIRED", "1")
    monkeypatch.setenv("ACCOR_GROUNDING_GUARDRAIL_ID", "groundingfixture")
    monkeypatch.setenv("ACCOR_GROUNDING_GUARDRAIL_VERSION", "4")
    model_turns(lambda payload: {"tools": ["search_stays"], "updates": {
        "service": "stay", "cities": ["Lyon"], "guests": 2, "nights": 1, "date": "2027-04-09"}},
        lambda payload: "I have indicative accommodation options for two guests in Lyon on April 9, 2027.")
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: [])
    client = Mock()
    def decision(**kwargs):
        if kwargs["guardrailIdentifier"] == "groundingfixture":
            return {"action":"NONE","assessments":[{"contextualGroundingPolicy":{"filters":[
                {"type":"GROUNDING","score":0.9,"threshold":0.7,"action":"NONE"},
                {"type":"RELEVANCE","score":0.9,"threshold":0.7,"action":"NONE"}]}}]}
        return {"action":"NONE"}
    client.apply_guardrail.side_effect = decision
    monkeypatch.setattr("boto3.client", lambda *args, **kwargs: client)
    with TestClient(app) as http:
        result = http.post("/cases/guarded/messages",
            json={"event_id":"m1","text":"Stay in Lyon for 2 guests for one night on April 9 2027"}).raise_for_status().json()
        assert result["guardrails"] == {"enabled":True,"required":True}
        assert result["grounding"]["grounding_required"] and result["grounding"]["grounding_configured"]
        assert result["moderation_status"] == "allowed" and result["status"] == "indicative_sent"
    calls = [call.kwargs for call in client.apply_guardrail.call_args_list]
    assert [(c["guardrailIdentifier"], c["guardrailVersion"], c["source"]) for c in calls] == [
        ("moderationfixture","3","INPUT"), ("groundingfixture","4","OUTPUT"),
        ("moderationfixture","3","OUTPUT")]
    assert [item["text"]["qualifiers"] for item in calls[1]["content"]] == [["grounding_source"],["query"],["guard_content"]]


def test_live_web_chat_uses_paris_date_for_relative_enquiries(tmp_path, monkeypatch, model_turns):
    from datetime import datetime, timedelta, timezone
    from demo import chat_actions

    instant = datetime(2031, 7, 9, 22, 30, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return instant.astimezone(tz)

    def plan(payload):
        assert payload["today"] == "2031-07-10"
        return {"intent": "search", "tools": ["search_stays"],
                "updates": {"service": "stay", "cities": ["Nice"], "date": "2031-07-11", "guests": 2, "nights": 1}}

    monkeypatch.setattr(chat_actions, "datetime", Clock)
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "calendar.sqlite"))
    model_turns(plan, lambda _: "Here are the stay options in Nice.")
    with TestClient(app) as client:
        msg = {"text": "Hotel stay for two in Nice tomorrow for one night", "event_id":"first"}
        url = "/cases/relative/messages"
        first = client.post(url, json=msg).raise_for_status().json()
        assert first["concierge_context"]["date"] == "2031-07-11"
        instant += timedelta(days=1)
        replay = client.post(url, json=msg).raise_for_status().json()
        assert replay["offers"] == first["offers"] and replay["revision"] == 1



def test_loopback_launcher_selects_concierge_with_configured_secret(tmp_path, monkeypatch, capsys):
    import os
    from demo import serve_chat

    monkeypatch.setattr(os, "environ", os.environ.copy())
    monkeypatch.chdir(tmp_path)
    for name in ("ENGINE", "ANTHROPIC_API_KEY", "ANTHROPIC_SECRET_ARN", "ACCOR_MODEL_MAX_ATTEMPTS", "LANGFUSE_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text("ANTHROPIC_SECRET_ARN=arn:example\nACCOR_MODEL_MAX_ATTEMPTS=2\n")
    launched = []
    monkeypatch.setattr(serve_chat.uvicorn, "run", lambda *a, **k: launched.append(os.environ["ENGINE"]))
    serve_chat.main()
    monkeypatch.setenv("ENGINE", "simulation")
    serve_chat.main()
    assert launched == ["concierge", "simulation"] and os.environ["ACCOR_MODEL_MAX_ATTEMPTS"] == "2"
    assert "ENGINE=concierge" in capsys.readouterr().out
