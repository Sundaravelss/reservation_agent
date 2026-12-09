"""Lambda invoked by the demo Express workflow. Graph access is read-only."""
import json
import os
import uuid
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import boto3


def read_mail(message_id):
    secret = json.loads(boto3.client("secretsmanager").get_secret_value(
        SecretId=os.environ["GRAPH_SECRET"])["SecretString"])
    tenant = str(uuid.UUID(secret["tenant_id"]))
    form = urlencode({"client_id": secret["client_id"], "client_secret": secret["client_secret"],
                      "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"})
    with urlopen(Request(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                         data=form.encode()), timeout=8) as response:
        token = json.load(response)["access_token"]
    mailbox = quote(secret["mailbox"], safe="")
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
