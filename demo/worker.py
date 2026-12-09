"""Lambda invoked by the demo Express workflow. Graph access is read-only."""
import json
import os
import uuid
from urllib.parse import quote
from urllib.request import Request, urlopen

import boto3

from meetings_agent.graph_mail import mailbox_access


def read_mail(message_id):
    mailbox, token = mailbox_access(os.environ["GRAPH_SECRET"])
    mid = quote(message_id, safe="")
    url = f"https://graph.microsoft.com/v1.0/users/{mailbox}/messages/{mid}?$select=subject,body"
    with urlopen(Request(url, headers={"Authorization": "Bearer " + token,
                 "Prefer": 'outlook.body-content-type="text"'}), timeout=8) as response:
        mail = json.load(response)
    return mail["subject"] + "\n" + mail["body"]["content"]


def handler(event, context):
    if event["action"] == "read":
        return {"message": read_mail(event["input"]["message_id"])}
    response = boto3.client("bedrock-agentcore").invoke_agent_runtime(
        agentRuntimeArn=os.environ["RUNTIME_ARN"], qualifier="LIVE", runtimeSessionId=str(uuid.uuid4()),
        contentType="application/json", accept="application/json",
        payload=json.dumps({"message": event["input"]["message"]}).encode())
    return json.load(response["response"])
