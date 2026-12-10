import json
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import pytest
from botocore.exceptions import ClientError
from fastapi.testclient import TestClient

from demo.local_api import app
from meetings_agent import email_delivery as mail


class Ledger:
    def __init__(self):
        self.items = {}
        self.lock = Lock()

    def put_item(self, *, Item, ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
        with self.lock:
            old = self.items.get(Item["delivery_id"])
            if old and (old["outcome"] != "rejected" or old["fingerprint"] != Item["fingerprint"]):
                raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
            self.items[Item["delivery_id"]] = Item.copy()

    def get_item(self, *, Key, ConsistentRead):
        assert ConsistentRead
        return {"Item": self.items[Key["delivery_id"]]} if Key["delivery_id"] in self.items else {}

    def update_item(self, *, Key, UpdateExpression, ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
        record = self.items[Key["delivery_id"]]
        assert record["attempt"] == ExpressionAttributeValues[":attempt"]
        record["outcome"] = ExpressionAttributeValues[":outcome"]


@pytest.fixture
def configured(monkeypatch, tmp_path):
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "chat.sqlite"))
    monkeypatch.setenv("ENGINE", "simulation")
    monkeypatch.setenv("GRAPH_ALLOWED_RECIPIENTS", "operator@example.invalid,backup@example.invalid")
    monkeypatch.setenv("GRAPH_SEND_SECRET_ARN", "mock")
    monkeypatch.setenv("GRAPH_DELIVERY_TABLE", "mock")
    table = Ledger()
    monkeypatch.setattr(mail, "_table", lambda: table)
    monkeypatch.setattr(mail, "mailbox_access", lambda arn: ("mailbox", "token"))
    return table


def test_reviewer_confirms_frozen_message_and_allowed_recipient(configured, monkeypatch):
    sends = []
    def submit(*params):
        sends.append(params)
        return "accepted_by_graph"
    monkeypatch.setattr(mail, "_send", submit)
    client = TestClient(app)
    path = "/cases/demo"
    held = client.post(path + "/messages", json={"event_id": "m1", "text": "Pouvez-vous accorder une remise ?"}).json()
    assert held["pending"] and held["email_enabled"] and sends == []
    data = {"text": "Our team will review your enquiry.", "revision": held["revision"]}
    allowed = held["email_recipients"][0]
    for fields in ({"recipient": allowed}, {"confirm_send": True}, {"confirm_send": True, "recipient": "outside@example.invalid"}):
        assert client.post(path + "/approve", json={**data, **fields}).status_code == 409
    assert client.get(path).json()["pending"]
    assert client.post(path + "/approve", json=data).json()["email_delivery"] is None
    assert sends == []
    request = {**data, "confirm_send": True, "recipient": allowed}
    assert client.post(path + "/approve", json={**request, "text": "An unreviewed change"}).status_code == 409
    first = client.post(path + "/approve", json=request).json()
    assert first["email_delivery"] == {"recipient": allowed, "revision": held["revision"], "status": "accepted_by_graph"}
    assert client.get(path).json()["email_delivery"] == first["email_delivery"]
    assert client.post(path + "/approve", json=request).json()["email_delivery"] == first["email_delivery"]
    assert client.post(path + "/approve", json={**request, "recipient": "backup@example.invalid"}).status_code == 409
    assert sends == [("mailbox", "token", allowed, data["text"])]


@pytest.mark.parametrize("outcomes,expected", [
    ([TimeoutError()], ["unknown", "unknown"]),
    (["rejected", "accepted_by_graph"], ["rejected", "accepted_by_graph"]),
])
def test_retry_delivery_only_after_confirmed_rejection(configured, monkeypatch, outcomes, expected):
    def submit(*args):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    monkeypatch.setattr(mail, "_send", submit)
    result = [mail.submit("dossier", 2, "operator@example.invalid", "approved")["status"] for _ in range(2)]
    assert result == expected and not outcomes


def test_parallel_confirmation_claims_once(configured, monkeypatch):
    sends = []
    def submit(*args):
        sends.append(args)
        return "accepted_by_graph"
    monkeypatch.setattr(mail, "_send", submit)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: mail.submit("case", 1, "operator@example.invalid", "approved"), range(8)))
    assert all(r["status"] in {"accepted_by_graph", "in_progress"} for r in results)
    assert len(sends) == 1
    row = next(iter(configured.items.values()))
    row.update(outcome="in_progress", started=0)
    assert mail.submit("case", 1, "operator@example.invalid", "approved")["status"] == "unknown"
    assert len(sends) == 1


@pytest.mark.parametrize(("draft", "subject"), [
    ("approved", "Accor Concierge | Your enquiry"),
    ("Subject: Booking enquiry\n\napproved", "Booking enquiry"),
    ("Objet : Demande de remise\r\n\r\napproved", "Demande de remise"),
])
def test_graph_receives_only_reviewed_text_and_one_recipient(monkeypatch, draft, subject):
    class Connection:
        def __init__(self, host, timeout):
            assert host == "graph.microsoft.com"
        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1.0/users/sender/sendMail"
            assert headers["Authorization"] == "Bearer fixture"
            message = json.loads(body)["message"]
            assert message["subject"] == subject
            assert message["body"] == {"contentType": "Text", "content": "approved"}
            assert message["toRecipients"] == [{"emailAddress": {"address": "recipient@example.invalid"}}]
        def getresponse(self):
            return type("Response", (), {"status": 202})()
        def close(self):
            pass
    monkeypatch.setattr(mail, "HTTPSConnection", Connection)
    assert mail._send("sender", "fixture", "recipient@example.invalid", draft) == "accepted_by_graph"


def test_unconfigured_web_chat_preserves_draft_without_a_send(monkeypatch, tmp_path):
    from demo.runtime import app as runtime
    monkeypatch.setenv("ACCOR_LOCAL_DB", str(tmp_path / "demo.sqlite"))
    monkeypatch.setenv("ENGINE", "concierge")
    monkeypatch.delenv("GRAPH_SEND_SECRET_ARN", raising=False)
    monkeypatch.setenv("GRAPH_ALLOWED_RECIPIENTS", "operator@example.invalid")
    monkeypatch.setenv("GRAPH_DELIVERY_TABLE", "mock")
    monkeypatch.setattr(mail, "_table", lambda: pytest.fail("No delivery ledger should be accessed"))
    client = TestClient(runtime)
    base = {"operation": "web_chat", "thread": "case"}
    state = client.post("/invocations", json={**base, "action": "status"}).json()
    assert state["email_enabled"] is False and state["email_recipients"] == [] and state["email_delivery"] is None
    blocked = client.post("/invocations", json={**base, "action": "approve", "revision": 1,
        "text": "Reviewed", "confirm_send": True, "recipient": "operator@example.invalid"}).json()
    assert blocked["error"]["status"] == 409
