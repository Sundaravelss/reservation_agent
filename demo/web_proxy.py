"""Authenticated, same-origin Lambda Function URL for the AgentCore chat demo."""
import base64
import binascii
import hashlib
import hmac
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path
from http.cookies import SimpleCookie, CookieError
from urllib.parse import parse_qs
from uuid import UUID, uuid4

from demo import graph_intake

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ReadTimeoutError

WEB = Path(__file__).with_name("web")
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/static/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
    "/static/style.css": ("style.css", "text/css; charset=utf-8"),
    "/static/gathering.jpg": ("gathering.jpg", "image/jpeg"),
}
ACTIONS = {"messages": "send", "suggestions": "suggestions", "approve": "approve",
           "refuse": "refuse", "followup": "followup"}
agent = boto3.client("bedrock-agentcore", config=Config(
    connect_timeout=3, read_timeout=145, retries={"total_max_attempts": 1}))
secrets = boto3.client("secretsmanager", config=Config(connect_timeout=3, read_timeout=5))
auth_cache = (0.0, "")
session_cache = (0.0, "")
GUEST_GATEWAY_ACTIONS = frozenset({"send", "status", "suggestions"})


@lru_cache(maxsize=1)
def gateway_client(endpoint):
    """Only send signed requests to the configured AgentCore Gateway target."""
    match = re.fullmatch(
        r"https://[a-z0-9-]+\.gateway\.bedrock-agentcore\.([a-z0-9-]+)\.amazonaws\.com/AccorConcierge",
        endpoint,
    )
    if not match:
        raise ValueError("Invalid AgentCore Gateway endpoint configuration.")
    return boto3.client("bedrock-agentcore", endpoint_url=endpoint, region_name=match[1],
                        config=Config(connect_timeout=3, read_timeout=145, retries={"total_max_attempts": 1}))


# Function URLs remap WWW-Authenticate. Browsers sign in using a first-party form.
LOGIN_PAGE = """<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta charset="utf-8"><title>Accor Concierge</title><style>
body{font:1rem system-ui;background:#f8f6f0;color:#14183c;margin:12vh auto;padding:1.5rem;max-width:22rem}
h1{font:2.1rem Georgia,serif;margin:.7rem 0}p{color:#4b4d60;line-height:1.55}.mark{width:44px;height:auto}
label,input,button{display:block;width:100%;box-sizing:border-box}label{margin-top:1rem}
input,button{font:inherit;padding:.75rem;margin:.4rem 0}button{background:#191d42;color:white;border:0;margin-top:1.3rem}
</style><main><img class="mark" src="/static/accor-emblem.svg" width="49" height="52" alt="">
<h1>Accor Concierge</h1><p>Independent interview demo. Use the demo login only.</p><form action="/login" method="post">
<label>Demo username<input name="username" value="demo" autocomplete="username" required></label>
<label>Demo password<input name="password" type="password" autocomplete="current-password" required></label>
<button>Sign in</button></form></main></html>"""


def login_token():
    global auth_cache
    if time.monotonic() >= auth_cache[0]:
        secret = json.loads(secrets.get_secret_value(SecretId=os.environ["AUTH_SECRET"])["SecretString"])
        expected = base64.b64encode((secret["username"] + ":" + secret["password"]).encode()).decode("ascii")
        auth_cache = (time.monotonic() + 60, expected)
    return auth_cache[1]


def session_key():
    global session_cache
    if time.monotonic() >= session_cache[0]:
        # The demo password is shared with users, so it cannot sign session identities.
        key = secrets.get_secret_value(SecretId=os.environ["SESSION_SECRET"])["SecretString"]
        if not isinstance(key, str) or len(key) < 32:
            raise ValueError("Invalid session configuration.")
        session_cache = (time.monotonic() + 60, key)
    return session_cache[1]


def session_cookie(expires, subject=None):
    subject = subject or uuid4().hex
    value = f"{expires}.{subject}"
    signature = hmac.digest(session_key().encode(), value.encode(), "sha256").hex()
    return f"{value}.{signature}"


def session_label(principal):
    return hashlib.sha256(principal.encode()).hexdigest()[:12]


def activity(event, principal, name):
    source = "release-check" if event.get("headers", {}).get("user-agent") == "AccorReleaseSmoke/1" else "browser"
    print(json.dumps({"event": name, "session": session_label(principal), "source": source}))


def authenticated(event):
    cookies = SimpleCookie()
    try:
        cookies.load("; ".join(event.get("cookies", [])))
    except CookieError:
        return None
    if "chat_session" in cookies:
        value = cookies["chat_session"].value
        if re.fullmatch(r"[0-9]{10}\.[0-9a-f]{32}\.[0-9a-f]{64}", value):
            expires, subject, _ = value.split(".")
            if time.time() < int(expires) and hmac.compare_digest(value, session_cookie(int(expires), subject)):
                return "browser-" + subject
        return None
    scheme, _, token = event.get("headers", {}).get("authorization", "").partition(" ")
    if scheme.lower() == "basic" and 0 < len(token) <= 1024:
        if hmac.compare_digest(token.encode(), login_token().encode()):
            # The shared Basic credential is for machine health checks only.
            return "machine"
    return None


def reply(status, body, content_type="application/json", headers=None, encoded=False):
    return {"statusCode": status, "isBase64Encoded": encoded,
            "headers": {"content-type": content_type, "cache-control": "no-store",
                        "x-content-type-options": "nosniff", "referrer-policy": "no-referrer",
                        "x-frame-options": "DENY", **(headers or {})},
            "body": json.dumps(body, ensure_ascii=False) if content_type == "application/json" else body}


def invoke_case(thread, action, fields):
    endpoint = os.getenv("ACCOR_GATEWAY_ENDPOINT")
    client = agent
    if endpoint:
        # The public demo login does not authenticate commercial reviewers.
        # Never send privileged operations from this IAM principal.
        if action not in GUEST_GATEWAY_ACTIONS:
            raise PermissionError("A separate authenticated reviewer is required.")
        client = gateway_client(endpoint)
    result = client.invoke_agent_runtime(
        agentRuntimeArn=os.environ["RUNTIME_ARN"], qualifier="DEFAULT", runtimeSessionId=thread,
        contentType="application/json", accept="application/json",
        payload=json.dumps({**fields, "operation": "web_chat", "thread": thread, "action": action}).encode())
    stream = result["response"]
    try:
        state = json.load(stream)
    finally:
        stream.close()
    if endpoint and isinstance(state, dict) and "error" not in state:
        # A guest must not receive internal commercial review/email metadata.
        state = {key: value for key, value in state.items()
                 if key not in {"email_recipients", "email_delivery", "review_team", "trace_id"}}
        state.update(email_enabled=False, reviewer_enabled=False)
        if state.get("pending") or state.get("status") == "refused":
            state.pop("draft", None)
    return state


def handler(event, context):
    if "Records" in event:
        for record in event["Records"]:
            if record.get("eventSource") != "aws:sqs":
                raise ValueError("Unexpected event source")
            graph_intake.consume(record, invoke_case)
        return None
    headers = event.get("headers") or {}
    path = event.get("rawPath", "")
    method = event["requestContext"]["http"]["method"]
    try:
        if method == "POST" and path == "/graph/notifications":
            status, body = graph_intake.notification(event)
            return reply(status, body, "text/plain; charset=utf-8")
        if method == "POST" and path == "/login":
            if headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
                return reply(415, {"detail": "Form encoding required."})
            body = event.get("body") or ""
            if len(body) > 1024:
                return reply(413, {"detail": "Login too large."})
            if event.get("isBase64Encoded"):
                body = base64.b64decode(body, validate=True).decode()
            fields = parse_qs(body, max_num_fields=2)
            username = fields.get("username", [""])[0]
            password = fields.get("password", [""])[0]
            token = base64.b64encode((username + ":" + password).encode()).decode()
            if hmac.compare_digest(token, login_token()):
                cookie = session_cookie(int(time.time()) + 3600)
                activity(event, "browser-" + cookie.split(".")[1], "login_success")
                response = reply(303, "", "text/plain", headers={"location": "/"})
                response["cookies"] = [f"chat_session={cookie}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=3600"]
                return response
            return reply(401, LOGIN_PAGE.replace("<form ", "<p>Incorrect username or password.</p><form "), "text/html; charset=utf-8")
        if method == "GET" and path == "/static/accor-emblem.svg":
            return reply(200, (WEB / "accor-emblem.svg").read_text(), "image/svg+xml")
        principal = authenticated(event)
        if not principal:
            if path == "/" and "text/html" in headers.get("accept", ""):
                return reply(401, LOGIN_PAGE, "text/html; charset=utf-8")
            return reply(401, {"detail": "Demo credentials required."},
                         headers={"www-authenticate": 'Basic realm="Meetings demo", charset="UTF-8"'})
        if path in ASSETS and method == "GET":
            filename, content_type = ASSETS[path]
            return reply(200, base64.b64encode((WEB / filename).read_bytes()).decode(),
                         content_type, encoded=True)
        match = re.fullmatch(r"/cases/([0-9a-fA-F-]{36})(?:/(messages|suggestions|approve|refuse|followup))?", path)
        if not match:
            return reply(404, {"detail": "Unknown route."})
        thread = str(UUID(match[1]))
        action = ACTIONS[match[2]] if match[2] else "status"
        if principal == "machine" and action != "status":
            return reply(403, {"detail": "Sign in with a browser session to change a case."})
        if method != ("GET" if action == "status" else "POST"):
            return reply(405, {"detail": "Method not allowed."})
        fields = {}
        if method == "POST":
            if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
                return reply(415, {"detail": "JSON required."})
            body = event.get("body") or ""
            if len(body) > 100_000:
                return reply(413, {"detail": "Message too large."})
            if event.get("isBase64Encoded"):
                body = base64.b64decode(body, validate=True)
            fields = json.loads(body)
            if not isinstance(fields, dict) or {"operation", "thread", "action", "owner"} & fields.keys():
                return reply(422, {"detail": "Invalid request fields."})
        if action == "send":
            activity(event, principal, "message_submitted")
        state = invoke_case(thread, action, {**fields, "owner": principal})
        if isinstance(state, dict) and isinstance(state.get("error"), dict):
            error = state["error"]
            status = error.get("status")
            return reply(status if status in {400, 403, 404, 409, 422, 429, 502, 503, 504} else 502,
                         {"detail": error.get("detail", "Agent request failed.")},
                         headers={"X-Concierge-Error": "unverified_reply"} if error.get("reason") == "unverified_reply" else {})
        if principal.startswith("browser-"):
            state["browser_session"] = session_label(principal)
        return reply(200, state)
    except PermissionError:
        return reply(403, {"detail": "A separate authenticated reviewer is required for this action."})
    except (ValueError, UnicodeError, binascii.Error):
        return reply(422, {"detail": "Invalid request."})
    except ReadTimeoutError:
        return reply(504, {"detail": "The agent timed out. Refresh the case before retrying."})
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code")
        print("AWS request failed", code)
        if code in {"AccessDeniedException", "ForbiddenException"}:
            return reply(403, {"detail": "This action is not authorized."})
        return reply(429 if code == "ThrottlingException" else 502, {"detail": "Agent service unavailable."})
    except BotoCoreError as error:
        print("AWS connection failed", type(error).__name__)
        return reply(502, {"detail": "Agent service unavailable."})
