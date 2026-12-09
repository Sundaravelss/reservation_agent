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
