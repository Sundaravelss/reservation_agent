"""Receive basic Graph notifications and process queued references for one mailbox."""
import base64
import hashlib
import hmac
import json
import os
from urllib.parse import quote
from urllib.request import Request, urlopen
from uuid import UUID, uuid5, NAMESPACE_URL

import boto3

from meetings_agent.graph_mail import mailbox_access


def notification(event):
    if not os.environ.get("GRAPH_QUEUE_URL"):
        return 404, "Mailbox intake is disabled."
    query = event.get("queryStringParameters") or {}
    if "validationToken" in query:
        token = query["validationToken"]
        if not isinstance(token, str) or len(token) > 4096:
            return 400, "Invalid challenge."
        return 200, token
    body = event.get("body") or ""
    if len(body) > 256000:
        return 413, "Notification too large."
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body, validate=True)
    data = json.loads(body)
    events = data.get("value") if isinstance(data, dict) else None
    if not isinstance(events, list) or not 1 <= len(events) <= 1000:
        return 400, "Invalid notification batch."
    settings = json.loads(boto3.client("secretsmanager").get_secret_value(
        SecretId=os.environ["GRAPH_INTAKE_SECRET"])["SecretString"])
    client_state = settings["client_state"].encode()
    if len(client_state) < 32:
        raise ValueError("Invalid intake configuration")
    user = str(UUID(settings["mailbox_id"]))
    tenant = str(UUID(settings["tenant_id"]))
    refs = []
    for item in events:
        if not isinstance(item, dict):
            return 400, "Invalid notification."
        state = item.get("clientState")
        if not isinstance(state, str) or not hmac.compare_digest(state.encode(), client_state):
            return 403, "Invalid subscription."
        resource = item.get("resourceData")
        mid = resource.get("id") if isinstance(resource, dict) else None
        if not isinstance(mid, str) or not 1 <= len(mid) <= 2048:
            return 400, "Missing message reference."
        prefix, _, suffix = str(item.get("resource")).rpartition("/")
        if (item.get("changeType") != "created" or str(item.get("tenantId", "")).lower() != tenant
                or prefix.lower() != f"users/{user}/messages" or suffix != mid):
            return 403, "Unexpected mailbox event."
        refs.append(mid)
    queue = boto3.client("sqs")
    for start in range(0, len(refs), 10):
        result = queue.send_message_batch(QueueUrl=os.environ["GRAPH_QUEUE_URL"], Entries=[
            {"Id": str(i), "MessageBody": mid} for i, mid in enumerate(refs[start:start + 10])])
        if result.get("Failed"):
            return 503, "Retry delivery."
    return 202, ""


def consume(record, invoke):
    mid = record["body"]
    mailbox, token = mailbox_access(os.environ["GRAPH_READ_SECRET"])
    url = (f"https://graph.microsoft.com/v1.0/users/{mailbox}/messages/{quote(mid, safe='')}"
           "?$select=subject,body,conversationId")
    req = Request(url, headers={"Authorization": "Bearer " + token,
                                "Prefer": 'outlook.body-content-type="text"'})
    with urlopen(req, timeout=8) as response:
        mail = json.load(response)
    thread = str(uuid5(NAMESPACE_URL, f"outlook/{mailbox}/{mail['conversationId']}"))
    state = invoke(thread, "send", {"event_id": hashlib.sha256(mid.encode()).hexdigest(),
                                    "text": mail["subject"] + "\n" + mail["body"]["content"]})
    if "error" in state:
        raise RuntimeError("Queued message could not be processed")
