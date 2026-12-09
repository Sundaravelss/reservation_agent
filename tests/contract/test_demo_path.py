"""Contract from synthetic Graph message through the Lambda adapter into the actual ASGI app."""
import io
import json
import uuid
from urllib.parse import parse_qs

from fastapi.testclient import TestClient

from demo import runtime, worker
from meetings_agent import graph_mail


def test_graph_to_runtime_contract(monkeypatch):
    client = TestClient(runtime.app)
    assert client.get("/ping").json() == {"status": "Healthy"}
    monkeypatch.setenv("ENGINE", "simulation")
    monkeypatch.setenv("RUNTIME_ARN", "runtime-demo")
    monkeypatch.setenv("GRAPH_SECRET", "graph-demo")
    tenant = str(uuid.UUID(int=1))
    seen = []

    def external_request(req, timeout):
        seen.append(req.full_url)
        if req.full_url.startswith("https://login.microsoftonline.com/"):
            assert parse_qs(req.data.decode())["scope"] == ["https://graph.microsoft.com/.default"]
            result = {"access_token": "fixture-token"}
        else:
            assert req.get_header("Authorization") == "Bearer fixture-token"
            assert req.get_header("Prefer") == 'outlook.body-content-type="text"'
            result = {"subject": "Séminaire à Lyon", "body": {"content": "Le 18 mars 2027 pour 45 personnes."}}
        return io.BytesIO(json.dumps(result).encode())

    class Secrets:
        def get_secret_value(self, SecretId):
            assert SecretId == "graph-demo"
            return {"SecretString": json.dumps({"tenant_id": tenant, "client_id": "id",
                    "client_secret": "fixture", "mailbox": "hotel@example.invalid"})}

    class Runtime:
        def invoke_agent_runtime(self, **args):
            assert args["agentRuntimeArn"] == "runtime-demo"
            assert args["qualifier"] == "LIVE"
            assert uuid.UUID(args["runtimeSessionId"])
            response = client.post("/invocations", json=json.loads(args["payload"]))
            response.raise_for_status()
            return {"response": io.BytesIO(response.content)}

    adapters = {"secretsmanager": Secrets(), "bedrock-agentcore": Runtime()}
    monkeypatch.setattr(worker, "urlopen", external_request)
    monkeypatch.setattr(graph_mail, "urlopen", external_request)
    monkeypatch.setattr(worker.boto3, "client", adapters.__getitem__)
    incoming = worker.handler({"action": "read", "input": {"message_id": "m/1"}}, None)
    answer = worker.handler({"action": "qualify", "input": incoming}, None)
    assert seen == [f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                    "https://graph.microsoft.com/v1.0/users/hotel%40example.invalid/messages/m%2F1?$select=subject,body"]
    assert answer["engine"] == "simulation"
    assert answer["route"] == "hôtel"
    assert answer["facts"] == {"ville": "Lyon", "date": "18 mars 2027", "effectif": "45 personnes",
                               "multi": False, "hors_sujet": False}
