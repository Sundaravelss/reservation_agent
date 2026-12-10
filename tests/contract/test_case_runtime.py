from fastapi.testclient import TestClient
import pytest

from demo.runtime import app

OPENING = "Séminaire à Lyon le 18 mars 2027 de 9 h à midi en théâtre avec projection."


@pytest.fixture
def call(tmp_path, monkeypatch):
    monkeypatch.setenv("ENGINE", "simulation")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "session.sqlite"))
    monkeypatch.setenv("ENABLE_CASE_SIMULATOR", "1")
    client = TestClient(app)

    def invoke(action, **data):
        return client.post("/invocations", json={"operation": "demo_case", "thread": "dossier-1",
                                                 "action": action, **data})
    return invoke


def test_http_resume_same_thread_and_freeze_approval(call):
    first = call("send", event_id="m1", text=OPENING).json()
    assert first["status"] == "awaiting_details"
    next_turn = call("send", event_id="m2", text="Pour 45 personnes.").json()
    assert next_turn["status"] == "indicative_sent"
    assert "Confluence" in next_turn["mailbox"][-1]["text"]
    held = call("send", event_id="m3", text="Posez une option.").json()
    assert held["pending"]
    assert call("approve", revision=held["revision"]-1).status_code == 409
    approved = call("approve", revision=held["revision"], text="Votre demande est en cours de revue.").json()
    assert approved["mailbox"][-1]["text"] == "Votre demande est en cours de revue."
    assert call("status").json() == approved


def test_disabled_and_unknown_payload_do_not_leak(call, monkeypatch):
    assert call("send", event_id=[], text="secret-client").status_code == 422
    for field in ("db", "ACCOR_LOCAL_DB", "ENGINE", "ENABLE_CASE_SIMULATOR"):
        response = call("status", **{field: "secret-client"})
        assert response.status_code == 422
        assert "secret-client" not in response.text
    response = TestClient(app).post("/invocations", json=["secret-client"])
    assert response.status_code == 422 and "secret-client" not in response.text
    monkeypatch.delenv("ENABLE_CASE_SIMULATOR")
    assert call("status").status_code == 403
    original = TestClient(app).post("/invocations", json={"message": OPENING})
    assert original.status_code == 200 and original.json()["engine"] == "simulation"


def test_revision_and_clock_for_refusal_and_reminder(call):
    assert call("send", event_id="m1", text=OPENING).status_code == 200
    assert call("followup", revision=1, now="2026-12-12T12:01").status_code == 422
    assert call("followup", now="2026-12-12T12:01:00+01:00").status_code == 422
    reminder = call("followup", revision=1, now="2026-12-12T12:01:00+01:00").json()
    assert reminder["mailbox"][-1]["kind"] == "reminder"
    held = call("send", event_id="m2", text="Please reserve it.").json()
    assert held["pending"]
    assert call("refuse", revision=True).status_code == 422
    denied = call("refuse", revision=2).json()
    assert denied["status"] == "refused" and denied["mailbox"] == reminder["mailbox"]


def test_web_chat_shares_the_console_contract(tmp_path, monkeypatch, model_turns):
    from demo import concierge_model
    from demo.local_api import app as console

    api = TestClient(app)
    local = TestClient(console)
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "chat.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setattr(concierge_model, "suggest", lambda **kwargs: ["Explore a stay in Nice"])
    model_turns(lambda payload: {"tools": ["discover_hotels"], "updates": {"cities": ["Nice"]}},
                lambda payload: "Here are your options.")

    def invoke(action, **data):
        return api.post("/invocations", json={"operation": "web_chat", "thread": "case", "action": action,
                                              **data}).raise_for_status().json()

    suggestions = invoke("suggestions", language="en")
    assert suggestions["suggestions"] == ["Explore a stay in Nice"]
    selected = {"text": suggestions["suggestions"][0], "revision": 0}
    assert invoke("send", event_id="m1", text="different", suggestion=selected)["error"]["status"] == 409
    state = invoke("send", event_id="m1", text=selected["text"], language="en", suggestion=selected)
    assert state["messages"][0]["text"] == selected["text"] and state["engine"] == "concierge"
    assert invoke("status") == local.get("/cases/case").raise_for_status().json()
    assert invoke("followup", revision=1, now="2027-01-01T10:00:00")["error"]["status"] == 422
    assert invoke("refuse", revision=999)["error"]["status"] == 409
    assert invoke("approve", revision=999)["error"]["status"] == 409
    assert invoke("status", unexpected="secret")["error"] == {"status": 422, "detail": "Corps de requête invalide."}
    monkeypatch.setenv("ENGINE", "anthropic")
    assert invoke("status")["error"]["status"] == 403


def test_profile_storage_ids_cannot_be_opened_as_conversations(call, monkeypatch):
    from meetings_agent.preferences import PREFIX

    key = PREFIX + "private"
    assert call("status", thread=key).status_code == 422
    monkeypatch.setenv("ENGINE", "concierge")
    invoke = TestClient(app).post("/invocations", json={"operation": "web_chat", "action": "status",
                                                        "thread": key, "owner": "browser-principal"})
    assert invoke.json()["error"]["status"] == 422


def test_ownerless_sessions_do_not_share_durable_preferences(tmp_path, monkeypatch, model_turns):
    from demo.chat_actions import apply

    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "anonymous.sqlite"))
    seen = []
    def decide(payload):
        seen.append(payload["preferences"])
        if payload["message"].startswith("Remember"):
            return {"intent": "answer", "preference_updates": [{
                "field": "layout", "value": "theatre", "evidence": payload["message"]}]}
        return {"intent": "answer"}
    model_turns(decide, lambda payload: "I can help with that.")
    for thread, message in [("anonymous-1", "Remember theatre seating"), ("anonymous-2", "New enquiry")]:
        apply(thread, "send", text=message, event_id="m1")
    assert seen == [{}, {}]


def test_chat_runtime_rejects_qualification_payload_without_internal_error(monkeypatch):
    from demo.runtime import app
    monkeypatch.setenv("ENGINE", "concierge")
    with TestClient(app) as http:
        reply = http.post("/invocations", json={"message": "A workshop in Paris"})
        assert reply.status_code == 422 and "web_chat" in reply.json()["detail"]
