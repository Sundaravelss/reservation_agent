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
    monkeypatch.setenv("RUNTIME_ARN", "test-runtime")
    from demo import web_proxy

    monkeypatch.setattr(web_proxy, "auth_cache", (0.0, ""))
    monkeypatch.setattr(web_proxy.secrets, "get_secret_value", lambda **kwargs: {
        "SecretString": '{"username":"demo","password":"example"}'})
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


def test_paid_agent_requires_login_and_uses_dedicated_session(proxy, monkeypatch):
    calls = []

    def invoke(**kwargs):
        calls.append(kwargs)
        return {"response": io.BytesIO(b'{"error":{"status":409,"detail":"Conflict"}}')}

    monkeypatch.setattr(proxy.agent, "invoke_agent_runtime", invoke)
    thread = str(uuid4())
    path = "/cases/" + thread + "/approve"
    assert request(proxy, path, "POST", body="{}")["statusCode"] == 401
    auth = {"authorization": "Basic " + base64.b64encode(b"demo:example").decode(),
            "content-type": "application/json"}
    assert request(proxy, path, "POST", auth, '{"thread":"other"}')["statusCode"] == 422
    assert calls == []
    result = request(proxy, path, "POST", auth, '{"revision":1}')
    assert result["statusCode"] == 409
    call, = calls
    assert call["qualifier"] == "DEFAULT" and call["agentRuntimeArn"] == "test-runtime"
    assert call["runtimeSessionId"] == thread
    assert json.loads(call["payload"]) == {"operation": "web_chat", "thread": thread, "action": "approve", "revision": 1}
