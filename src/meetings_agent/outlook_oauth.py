"""Owner-authorized personal Outlook access. Tokens live in a versioned AWS secret."""
import json
from http.client import HTTPSConnection
from uuid import NAMESPACE_URL, UUID, uuid5

import boto3
import msal
from botocore.exceptions import ClientError
from requests.exceptions import RequestException

AUTHORITY = "https://login.microsoftonline.com/consumers"
SCOPES = ["Mail.Send", "User.Read"]


def _load(secrets, arn, *, initialize=False):
    try:
        version = secrets.get_secret_value(SecretId=arn, VersionStage="AWSCURRENT")
    except ClientError as error:
        if not initialize or error.response["Error"]["Code"] != "ResourceNotFoundException":
            raise
        # The operator precreates the secret. A deterministic seed makes concurrent first setups idempotent.
        secrets.put_secret_value(SecretId=arn, ClientRequestToken=str(uuid5(NAMESPACE_URL, arn + "#empty")),
                                 SecretString="{}")
        version = secrets.get_secret_value(SecretId=arn, VersionStage="AWSCURRENT")
    record = json.loads(version["SecretString"])
    if not isinstance(record, dict) or (record and record.get("mode") != "delegated"):
        raise ValueError("Select an empty secret or the existing delegated Outlook connection.")
    return record, version["VersionId"]


def _save(secrets, arn, old_version, record):
    # A slow refresh cannot overwrite the operator's newer consent or a competing refresh.
    candidate = secrets.put_secret_value(SecretId=arn, SecretString=json.dumps(record),
                                         VersionStages=["OUTLOOK_CANDIDATE"])
    secrets.update_secret_version_stage(SecretId=arn, VersionStage="AWSCURRENT",
                                        MoveToVersionId=candidate["VersionId"], RemoveFromVersionId=old_version)


def _token(result):
    if not result or not result.get("access_token") or result.get("token_type", "").lower() != "bearer":
        raise ValueError("Outlook authorization is unavailable. Reconnect using the private operator command.")
    # MSAL returns cached access tokens only when they cover all requested scopes.
    if result.get("token_source") != "cache":
        granted = {scope.removeprefix("https://graph.microsoft.com/").lower()
                   for scope in result.get("scope", "").split()}
        if not all(scope.lower() in granted for scope in SCOPES):
            raise ValueError("Consent to both Mail.Send and User.Read is required.")
    return result["access_token"]


def _client(client_id, cache):
    return msal.PublicClientApplication(str(UUID(client_id)), authority=AUTHORITY, token_cache=cache,
                                        instance_discovery=False, timeout=12)


def _verify_mailbox(token, expected):
    connection = HTTPSConnection("graph.microsoft.com", timeout=12)
    try:
        connection.request("GET", "/v1.0/me?$select=id,mail,userPrincipalName",
                           headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError("Microsoft Graph could not verify the connected mailbox.")
        profile = json.loads(response.read(65536))
    finally:
        connection.close()
    address = profile.get("mail") or profile.get("userPrincipalName")
    if not profile.get("id") or not isinstance(address, str) or address.casefold() != expected.casefold():
        raise ValueError("The Microsoft account does not match the operator's expected mailbox.")


def authorize(arn, client_id, mailbox, show_code):
    """Called only by the private CLI. Verify the signed-in identity before changing AWSCURRENT."""
    client_id = str(UUID(client_id))
    if not mailbox or "@" not in mailbox or mailbox.strip() != mailbox:
        raise ValueError("Specify the primary email address of the personal Outlook mailbox.")
    secrets = boto3.client("secretsmanager")
    existing, version = _load(secrets, arn, initialize=True)
    if existing and (existing["client_id"] != client_id or existing["mailbox"].casefold() != mailbox.casefold()):
        raise ValueError("This secret already belongs to a different mailbox or application.")
    cache = msal.SerializableTokenCache()
    app = _client(client_id, cache)
    flow = app.initiate_device_flow(scopes=SCOPES)
    if not flow.get("user_code") or not flow.get("verification_uri"):
        raise ValueError("Device authorization could not start. Check the public-client registration.")
    show_code(flow["verification_uri"], flow["user_code"])
    result = app.acquire_token_by_device_flow(flow)
    token = _token(result)
    _verify_mailbox(token, mailbox)
    accounts = app.get_accounts()
    if len(accounts) != 1 or not accounts[0].get("home_account_id"):
        raise ValueError("The owner account could not be identified in the authorization cache.")
    home_id = accounts[0]["home_account_id"]
    if not any(cache.search(msal.TokenCache.CredentialType.REFRESH_TOKEN, query={"home_account_id": home_id})):
        raise ValueError("Offline access was not granted; the connection cannot renew itself.")
    if existing and existing["home_account_id"] != home_id:
        raise ValueError("The Microsoft account identity differs from the original owner.")
    _save(secrets, arn, version, {"mode": "delegated", "client_id": client_id, "mailbox": mailbox,
                                 "home_account_id": home_id, "cache": cache.serialize()})


def access(arn, *, expected_client=None, expected_mailbox=None, verify=False):
    """Select the bound account and refresh silently. No browser or user challenge can start here."""
    secrets = boto3.client("secretsmanager")
    record, version = _load(secrets, arn)
    if not record or (expected_client and record["client_id"] != str(UUID(expected_client))) or (
            expected_mailbox and expected_mailbox.casefold() != record["mailbox"].casefold()):
        raise ValueError("The configured Outlook connection does not match the expected owner or application.")
    cache = msal.SerializableTokenCache()
    cache.deserialize(record["cache"])
    try:
        app = _client(record["client_id"], cache)
        accounts = [a for a in app.get_accounts() if a.get("home_account_id") == record["home_account_id"]]
        if len(accounts) != 1:
            raise ValueError("The owner account is missing from the Outlook connection.")
        token = _token(app.acquire_token_silent_with_error(SCOPES, account=accounts[0], force_refresh=verify))
    except RequestException:
        raise ValueError("Microsoft authentication is temporarily unavailable.") from None
    if verify:
        _verify_mailbox(token, record["mailbox"])
    if cache.has_state_changed:
        _save(secrets, arn, version, {**record, "cache": cache.serialize()})
    return token
