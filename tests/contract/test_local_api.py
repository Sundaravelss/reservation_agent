from fastapi.testclient import TestClient

from demo.local_api import app


def test_swagger_and_simulated_commercial_decision(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 200
        assert "/cases/{thread}/followup" in client.get("/openapi.json").json()["paths"]
        base = "/cases/seminaire"
        held = client.post(base + "/messages", json={"event_id": "courriel-1",
                           "text": "Séminaire à Lyon. Pouvez-vous accorder une remise ?"}).json()
        assert held["pending"] and held["mailbox"] == []
        assert client.post(base + "/approve", json={"revision": held["revision"] + 1}).status_code == 409
        edited = "Notre équipe commerciale étudie votre demande de remise."
        result = client.post(base + "/approve", json={"revision": held["revision"], "text": edited})
        assert result.status_code == 200
        assert [mail["text"] for mail in result.json()["mailbox"]] == [edited]
        assert client.get(base).json()["status"] == "approved"
        assert client.post(base + "/followup", json={"revision": 1, "now": "2026-12-10T09:00:00"}).status_code == 422
