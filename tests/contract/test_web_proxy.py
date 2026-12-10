"""Protect the deployed demo's login boundary and AgentCore routing contract."""
import base64
import io
import json
import time
from uuid import uuid4

import pytest


@pytest.fixture
def proxy(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "eu-north-1")
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setenv("AUTH_SECRET", "test-secret")
    monkeypatch.setenv("SESSION_SECRET", "signing-secret")
    monkeypatch.setenv("RUNTIME_ARN", "test-runtime")
    monkeypatch.delenv("ACCOR_GATEWAY_ENDPOINT", raising=False)
    from demo import web_proxy

    monkeypatch.setattr(web_proxy, "auth_cache", (0.0, ""))
    monkeypatch.setattr(web_proxy, "session_cache", (0.0, ""))
    monkeypatch.setattr(web_proxy.secrets, "get_secret_value", lambda **kwargs: {
        "SecretString": "s" * 48 if kwargs["SecretId"] == "signing-secret" else '{"username":"demo","password":"example"}'})
    return web_proxy


def request(proxy, path, method="GET", headers=None, body="", cookies=()):
    return proxy.handler({"rawPath": path, "requestContext": {"http": {"method": method}},
                          "headers": headers or {}, "body": body, "cookies": cookies}, None)


def test_browser_login_and_cookie_checks(proxy):
    page = request(proxy, "/", headers={"accept": "text/html"})["body"]
    assert '<title>Accor Concierge</title>' in page and '<h1>Accor Concierge</h1>' in page
    assert 'Independent interview demo' in page and 'Use the demo login only' in page
    assert '/static/accor-emblem.svg' in page
    logo = request(proxy, "/static/accor-emblem.svg")
    assert logo["statusCode"] == 200 and logo["headers"]["content-type"] == "image/svg+xml"
    assert request(proxy, "/static/chat.js")["statusCode"] == 401
    form = {"content-type": "application/x-www-form-urlencoded"}
    assert request(proxy, "/login", "POST", form, "username=demo&password=bad")["statusCode"] == 401
    login = request(proxy, "/login", "POST", form, "username=demo&password=example")
    assert login["statusCode"] == 303
    cookie = login["cookies"][0]
    assert all(flag in cookie for flag in ("Secure", "HttpOnly", "SameSite=Strict"))
    value = cookie.split(";")[0]
    assert request(proxy, "/", cookies=[value])["statusCode"] == 200
    assert request(proxy, "/", cookies=[value + "x"])["statusCode"] == 401
    assert request(proxy, "/", cookies=["chat_session=" + proxy.session_cookie(int(time.time()) - 1)])["statusCode"] == 401


def login_cookie(proxy):
    login = request(proxy, "/", headers={"accept": "text/html"})
    assert login["statusCode"] == 401
    login = request(proxy, "/login", "POST", {"content-type": "application/x-www-form-urlencoded"},
                    "username=demo&password=example")
    return login["cookies"][0].split(";")[0]


def test_paid_agent_requires_login_and_uses_dedicated_session(proxy, monkeypatch):
    calls = []

    def invoke(**kwargs):
        calls.append(kwargs)
        return {"response": io.BytesIO(b'{"error":{"status":409,"detail":"Conflict"}}')}

    monkeypatch.setattr(proxy.agent, "invoke_agent_runtime", invoke)
    thread = str(uuid4())
    path = "/cases/" + thread + "/approve"
    assert request(proxy, path, "POST", body="{}")["statusCode"] == 401
    cookie = login_cookie(proxy)
    auth = {"content-type": "application/json"}
    assert request(proxy, path, "POST", auth, '{"thread":"other"}', cookies=[cookie])["statusCode"] == 422
    assert request(proxy, path, "POST", auth, '{"owner":"other"}', cookies=[cookie])["statusCode"] == 422
    assert calls == []
    result = request(proxy, path, "POST", auth, '{"revision":1}', cookies=[cookie])
    assert result["statusCode"] == 409
    call, = calls
    assert call["qualifier"] == "DEFAULT" and call["agentRuntimeArn"] == "test-runtime"
    assert call["runtimeSessionId"] == thread
    assert json.loads(call["payload"]) == {"operation": "web_chat", "thread": thread, "action": "approve", "revision": 1,
                                          "owner": "browser-" + cookie.split(".")[1]}


def test_mailbox_challenge_and_batch_validation(proxy, monkeypatch):
    from demo import graph_intake
    tenant, user = str(uuid4()), str(uuid4())
    state = "a" * 48
    monkeypatch.setenv("GRAPH_QUEUE_URL", "queue")
    monkeypatch.setenv("GRAPH_INTAKE_SECRET", "intake")
    queued = []
    class Services:
        def get_secret_value(self, **kwargs):
            return {"SecretString": json.dumps(dict(tenant_id=tenant, mailbox_id=user, client_state=state))}

        def send_message_batch(self, **kwargs):
            queued.extend(kwargs["Entries"])
            return {}

    monkeypatch.setattr(graph_intake.boto3, "client", lambda service: Services())
    assert graph_intake.notification({"queryStringParameters": {"validationToken": "challenge"}}) == (200, "challenge")
    item = dict(changeType="created", tenantId=tenant, clientState=state,
                resource=f"Users/{user}/Messages/m1", resourceData={"id": "m1"})
    def deliver(items):
        return request(proxy, "/graph/notifications", "POST", body=json.dumps({"value": items}))["statusCode"]
    assert deliver([item, {**item, "clientState": "wrong"}]) == 403
    assert queued == []
    assert deliver([item]) == 202
    assert queued == [{"Id": "0", "MessageBody": "m1"}]


def test_queued_mail_uses_same_runtime_operation_on_replay(proxy, monkeypatch):
    from demo import graph_intake
    monkeypatch.setenv("GRAPH_READ_SECRET", "reader")
    monkeypatch.setattr(graph_intake, "mailbox_access", lambda _: ("mailbox", "token"))
    monkeypatch.setattr(graph_intake, "urlopen", lambda *a, **k: io.BytesIO(
        b'{"subject":"Meeting","body":{"content":"For 25 guests"},"conversationId":"c1"}'))
    calls = []
    monkeypatch.setattr(proxy, "invoke_case", lambda *args: calls.append(args) or {})
    event = {"Records": [{"eventSource": "aws:sqs", "body": "m1"}]}
    proxy.handler(event, None)
    proxy.handler(event, None)
    assert calls[0] == calls[1]
    thread, action, fields = calls[0]
    assert len(thread) == 36 and action == "send" and fields["text"] == "Meeting\nFor 25 guests"


def test_gateway_guest_proxy_routes_safe_actions_and_does_not_allow_reviewer_actions(proxy, monkeypatch):
    from unittest.mock import Mock

    endpoint = "https://accor-example.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge"
    monkeypatch.setenv("ACCOR_GATEWAY_ENDPOINT", endpoint)
    direct = Mock(side_effect=AssertionError("Direct runtime bypass"))
    monkeypatch.setattr(proxy.agent, "invoke_agent_runtime", direct)
    gateway = Mock()
    gateway.invoke_agent_runtime.return_value = {"response": io.BytesIO(
        b'{"status":"ready","email_enabled":true,"email_recipients":["reviewer@example.test"],'
        b'"email_delivery":{"private":true},"review_team":"sales","pending":true,"draft":"Internal draft"}')}
    client = Mock(return_value=gateway)
    monkeypatch.setattr(proxy, "gateway_client", client)
    thread = str(uuid4())
    cookie = login_cookie(proxy)
    auth = {"content-type": "application/json"}
    for action in ("approve", "refuse", "followup"):
        assert request(proxy, f"/cases/{thread}/{action}", "POST", auth, "{}", cookies=[cookie])["statusCode"] == 403
    gateway.invoke_agent_runtime.assert_not_called()
    response = request(proxy, f"/cases/{thread}", headers=auth, cookies=[cookie])
    assert response["statusCode"] == 200
    state = json.loads(response["body"])
    assert state["reviewer_enabled"] is False and state["email_enabled"] is False
    assert not {"email_recipients", "email_delivery", "review_team", "draft"} & state.keys()
    client.assert_called_once_with(endpoint)
    call = gateway.invoke_agent_runtime.call_args.kwargs
    assert call["runtimeSessionId"] == thread
    assert json.loads(call["payload"]) == {"operation": "web_chat", "thread": thread, "action": "status",
                                          "owner": "browser-" + cookie.split(".")[1]}
    gateway.invoke_agent_runtime.return_value = {"response": io.BytesIO(
        b'{"status":"refused","pending":false,"draft":"Declined internal draft"}')}
    refused = request(proxy, f"/cases/{thread}", headers=auth, cookies=[cookie])
    assert "draft" not in json.loads(refused["body"])
    direct.assert_not_called()


def test_gateway_client_requires_aws_https_runtime_target(proxy, monkeypatch):
    from unittest.mock import Mock
    client = Mock()
    monkeypatch.setattr(proxy.boto3, "client", client)
    proxy.gateway_client.cache_clear()
    try:
        for endpoint in ("http://accor-example.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge",
                         "https://example.org/AccorConcierge"):
            with pytest.raises(ValueError):
                proxy.gateway_client(endpoint)
        client.assert_not_called()
        endpoint = "https://accor-example.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge"
        proxy.gateway_client(endpoint)
        assert client.call_args.args == ("bedrock-agentcore",)
        assert client.call_args.kwargs["endpoint_url"] == endpoint
        assert client.call_args.kwargs["region_name"] == "eu-north-1"
    finally:
        proxy.gateway_client.cache_clear()


def test_gateway_denial_is_not_retried_directly(proxy, monkeypatch):
    from unittest.mock import Mock
    from botocore.exceptions import ClientError

    monkeypatch.setenv("ACCOR_GATEWAY_ENDPOINT",
                       "https://accor-example.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge")
    gateway = Mock()
    gateway.invoke_agent_runtime.side_effect = ClientError(
        {"Error": {"Code": "AccessDeniedException", "Message": "private service detail"}},
        "InvokeAgentRuntime")
    monkeypatch.setattr(proxy, "gateway_client", lambda endpoint: gateway)
    direct = Mock()
    monkeypatch.setattr(proxy.agent, "invoke_agent_runtime", direct)
    auth = {"authorization": "Basic " + base64.b64encode(b"demo:example").decode()}
    response = request(proxy, f"/cases/{uuid4()}", headers=auth)
    assert response["statusCode"] == 403
    assert "private service detail" not in response["body"]
    direct.assert_not_called()


def test_two_logins_are_distinct_and_machine_cannot_mutate(proxy, monkeypatch):
    first, second = login_cookie(proxy), login_cookie(proxy)
    owners = [proxy.authenticated({"cookies": [cookie]}) for cookie in (first, second)]
    assert owners[0].startswith("browser-") and owners[0] != owners[1]
    auth = {"authorization": "Basic " + base64.b64encode(b"demo:example").decode(),
            "content-type": "application/json"}
    assert request(proxy, f"/cases/{uuid4()}/messages", "POST", auth, "{}")["statusCode"] == 403


def test_audit_correlates_login_and_submission_even_for_blocked_message(proxy, monkeypatch, capsys):
    cookie = login_cookie(proxy)
    login = json.loads(capsys.readouterr().out)
    monkeypatch.setattr(proxy, "invoke_case", lambda *args: {"error": {"status": 403}})
    result = request(proxy, f"/cases/{uuid4()}/messages", "POST", {"content-type": "application/json"},
                     '{"text":"private fixture"}', cookies=[cookie])
    assert result["statusCode"] == 403
    submitted = json.loads(capsys.readouterr().out)
    assert submitted == {**login, "event": "message_submitted"}
    assert login == {"event": "login_success", "session": proxy.session_label(proxy.authenticated({"cookies":[cookie]})), "source":"browser"}
    assert login_cookie(proxy) != cookie
    assert json.loads(capsys.readouterr().out)["session"] != login["session"]


def test_verified_failure_can_be_edited_without_treating_other_503s_as_rejected(proxy, monkeypatch):
    cookie = login_cookie(proxy)
    for reason in ("unverified_reply", "unavailable"):
        monkeypatch.setattr(proxy, "invoke_case", lambda *args: {"error": {"status": 503, "reason": reason}})
        response = request(proxy, f"/cases/{uuid4()}/messages", "POST", {"content-type": "application/json"},
                           '{"text":"fixture"}', cookies=[cookie])
        assert response["statusCode"] == 503
        assert ("X-Concierge-Error" in response["headers"]) == (reason == "unverified_reply")
