"""Record one operator-confirmed Graph send per case revision, including uncertain outcomes."""
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
import json
import os
import re
import time
from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError

from meetings_agent.graph_mail import mailbox_access


def recipients():
    """A missing or malformed operator configuration disables delivery."""
    if (os.getenv("GRAPH_SEND_AUTH_MODE", "application") not in {"application", "delegated"}
            or not os.getenv("GRAPH_SEND_SECRET_ARN") or not os.getenv("GRAPH_DELIVERY_TABLE")):
        return []
    addresses = [s.strip() for s in os.getenv("GRAPH_ALLOWED_RECIPIENTS", "").split(",")]
    if not all(len(s) <= 254 and re.fullmatch(r"[A-Za-z0-9._+%-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", s)
               for s in addresses):
        return []
    return list(dict.fromkeys(addresses))


def _key(thread, revision):
    return {"delivery_id": sha256(f"{thread}:{revision}".encode()).hexdigest()}


def _table():
    return boto3.resource("dynamodb").Table(os.environ["GRAPH_DELIVERY_TABLE"])


def _view(record):
    if not record:
        return None
    status = record["outcome"]
    if status == "in_progress" and time.time() - int(record["started"]) > 120:
        # A terminated process may have reached Graph. Never take over an expired claim.
        status = "unknown"
    return {"status": status, "revision": int(record["revision"]), "recipient": record["recipient"]}


def lookup(thread, revision):
    return _view(_table().get_item(Key=_key(thread, revision), ConsistentRead=True).get("Item"))


def _send(mailbox, token, recipient, text):
    # One direct HTTPS POST, without redirects or transport retries.
    connection = HTTPSConnection("graph.microsoft.com", timeout=12)
    try:
        subject = "Accor Concierge | Your enquiry"
        header = re.match(r"^(?:Subject|Objet) *: *([^\r\n]+)\r?\n\r?\n", text, re.I)
        if header and header[1].strip() and text[header.end():].strip():
            subject, text = header[1].strip(), text[header.end():]
        body = {"message": {"subject": subject,
                "body": {"contentType": "Text", "content": text},
                "toRecipients": [{"emailAddress": {"address": recipient}}]}, "saveToSentItems": True}
        path = "/v1.0/me/sendMail" if mailbox is None else f"/v1.0/users/{mailbox}/sendMail"
        connection.request("POST", path, json.dumps(body).encode(),
                           {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
        status = connection.getresponse().status
    finally:
        connection.close()
    if status == 202:
        return "accepted_by_graph"
    if status in {400, 401, 403, 404, 413, 415, 422, 429}:
        return "rejected"
    return "unknown"


def submit(thread, revision, recipient, text):
    table, key = _table(), _key(thread, revision)
    fingerprint = sha256(json.dumps([recipient, text], ensure_ascii=False).encode()).hexdigest()
    item = {**key, "revision": revision, "recipient": recipient, "fingerprint": fingerprint,
            "outcome": "in_progress", "attempt": str(uuid4()), "started": int(time.time())}
    try:
        table.put_item(Item=item, ConditionExpression=(
            "attribute_not_exists(delivery_id) OR (#outcome = :rejected AND fingerprint = :fingerprint)"),
            ExpressionAttributeNames={"#outcome": "outcome"}, ExpressionAttributeValues={":rejected": "rejected", ":fingerprint": fingerprint})
    except ClientError as error:
        if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key=key, ConsistentRead=True)["Item"]
        if existing["fingerprint"] != fingerprint:
            raise ValueError("This revision already has a different confirmed email.") from None
        return _view(existing)

    try:
        mode = os.getenv("GRAPH_SEND_AUTH_MODE", "application")
        if mode == "delegated":
            from meetings_agent.outlook_oauth import access
            mailbox, token = None, access(os.environ["GRAPH_SEND_SECRET_ARN"])
        elif mode == "application":
            mailbox, token = mailbox_access(os.environ["GRAPH_SEND_SECRET_ARN"])
        else:
            raise ValueError("Unknown Graph send authorization mode.")
    except (OSError, HTTPException, ValueError, KeyError, BotoCoreError, ClientError):
        outcome = "rejected"  # No send request has been made.
    else:
        try:
            outcome = _send(mailbox, token, recipient, text)
        except (OSError, HTTPException):
            outcome = "unknown"
    table.update_item(Key=key, UpdateExpression="SET #outcome = :outcome",
                      ConditionExpression="#attempt = :attempt",
                      ExpressionAttributeNames={"#attempt": "attempt", "#outcome": "outcome"},
                      ExpressionAttributeValues={":outcome": outcome, ":attempt": item["attempt"]})
    return _view({**item, "outcome": outcome})
