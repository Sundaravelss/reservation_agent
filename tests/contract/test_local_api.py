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
        edited = "Notre équipe commerciale étudie votre demande de remise."
        result = client.post(base + "/approve", json={"revision": held["revision"], "text": edited})
        assert result.status_code == 200
        assert [mail["text"] for mail in result.json()["mailbox"]] == [edited]
        assert client.get(base).json()["status"] == "approved"
        assert client.get(base).json()["messages"] == history
        assert client.get("/cases/other").json()["messages"] == []
        assert client.post(base + "/followup", json={"revision": 1, "now": "2026-12-10T09:00:00"}).status_code == 422


def test_suggestions_checkpointed_and_known_to_next_turn(tmp_path, monkeypatch):
    from demo import concierge_model

    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    seen = []
    calls = []

    def suggest(**kwargs):
        calls.append(kwargs)
        return ["Ask about Lyon", "Explore a stay in Nice"] if not kwargs["history"] else ["Compare the rates"]

    def interpret(message, *, facts, **kwargs):
        seen.append(facts["suggested_guest_messages"])
        return "stay in Nice for 2 guests for 2 nights on 2027-04-09"

    monkeypatch.setattr(concierge_model, "suggest", suggest)
    monkeypatch.setattr(concierge_model, "interpret", interpret)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, **kwargs: "Here are your Nice options.")
    with TestClient(app) as client:
        url = "/cases/suggestions"
        initial = client.post(url + "/suggestions", json={"language": "en"}).raise_for_status().json()
        assert len(calls) == 1 and initial["revision"] == 0 and initial["mailbox"] == []
        assert client.get(url).json()["suggestions"] == initial["suggestions"]
        client.post(url + "/suggestions", json={"language": "en"}).raise_for_status()
        assert len(calls) == 1
        msg = {"text": "Your second suggestion please", "event_id": "m1", "language": "en"}
        state = client.post(url + "/messages", json=msg).raise_for_status().json()
        assert seen == [initial["suggestions"]] and calls[-1]["history"][-1]["content"] == state["draft"]
        assert state["suggestions"] == ["Compare the rates"] and state["concierge_context"]["city"] == "Nice"
        assert client.post(url + "/messages", json=msg).json()["suggestions"] == state["suggestions"]
        assert len(calls) == 2


def test_selected_suggestion_requires_current_card_and_retries_once(tmp_path, monkeypatch):
    from demo import concierge_model

    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "pick.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    seen = []
    def interpret(message, *, facts, **kwargs):
        seen.append(facts)
        return message
    monkeypatch.setattr(concierge_model, "interpret", interpret)
    monkeypatch.setattr(concierge_model, "reply", lambda *args, facts, **kwargs: facts["grounding"])
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: ["Help me gather group requirements."])
    with TestClient(app) as client:
        url = "/cases/group"
        first = client.post(url + "/messages", json={"event_id": "m1", "text":
            "Hotel stay in Lyon from 2027-03-17 for 2 nights for 100 guests.", "language": "en"}).raise_for_status().json()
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
