"""Client-credential authentication for the configured Microsoft Graph mailbox."""
import json
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import UUID

import boto3


def mailbox_access(secret_arn):
    secret = json.loads(boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)["SecretString"])
    tenant = str(UUID(secret["tenant_id"]))
    form = urlencode({"client_id": secret["client_id"], "client_secret": secret["client_secret"],
                      "scope": "https://graph.microsoft.com/.default", "grant_type": "client_credentials"})
    with urlopen(Request(f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
                         data=form.encode()), timeout=8) as response:
        token = json.load(response)["access_token"]
    mailbox = quote(secret["mailbox"], safe="")
    return mailbox, token
