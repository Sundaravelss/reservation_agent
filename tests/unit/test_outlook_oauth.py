import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from meetings_agent import outlook_oauth as oauth


CLIENT = "597b8b32-c68e-46ae-8fa5-41dadf63df31"
OWNER = "person@example.invalid"
ACCOUNT = {"home_account_id": "personal-account"}
BASE = {"mode": "delegated", "client_id": CLIENT, "mailbox": OWNER, **ACCOUNT, "cache": "old-cache"}
TOKEN = {"access_token": "fixture", "token_type": "Bearer", "scope": "Mail.Send User.Read"}


@pytest.fixture
def setup_clients(monkeypatch):
    secrets = Mock()
    monkeypatch.setattr(oauth.boto3, "client", lambda service: secrets)
    secrets.get_secret_value.return_value = {"SecretString": json.dumps(BASE), "VersionId": "old"}
    secrets.put_secret_value.return_value = {"VersionId": "new"}
    app = Mock()
    app.get_accounts.return_value = [ACCOUNT]
    app.acquire_token_silent_with_error.return_value = TOKEN
    app.initiate_device_flow.return_value = {"verification_uri": "https://example.invalid", "user_code": "code"}
    app.acquire_token_by_device_flow.return_value = TOKEN
    cache = Mock(has_state_changed=True)
    cache.serialize.return_value = "rotated-cache"
    cache.search.return_value = [{"credential_type": "RefreshToken"}]
    monkeypatch.setattr(oauth.msal, "SerializableTokenCache", lambda: cache)
    monkeypatch.setattr(oauth, "_client", lambda client_id, token_cache: app)
    profile = Mock()
    monkeypatch.setattr(oauth, "_verify_mailbox", profile)
    return SimpleNamespace(secrets=secrets, app=app, cache=cache, profile=profile)


def test_device_setup_binds_verified_account_and_persists_cache(setup_clients):
    c = setup_clients
    c.secrets.get_secret_value.return_value = {"SecretString": "{}", "VersionId": "old"}
    show = Mock()
    oauth.authorize("arn", CLIENT, OWNER, show)
    show.assert_called_once_with("https://example.invalid", "code")
    c.profile.assert_called_once_with("fixture", OWNER)
    saved = c.secrets.put_secret_value.call_args.kwargs
    assert saved["VersionStages"] == ["OUTLOOK_CANDIDATE"]
    assert json.loads(saved["SecretString"]) == {**BASE, "cache": "rotated-cache"}
    c.secrets.update_secret_version_stage.assert_called_once_with(SecretId="arn", VersionStage="AWSCURRENT",
                                                                 MoveToVersionId="new", RemoveFromVersionId="old")


@pytest.mark.parametrize("failure", ["different_owner", "different_client", "account_replaced", "no_refresh", "no_send_scope"])
def test_failed_owner_binding_never_changes_secret(setup_clients, failure):
    c = setup_clients
    if failure == "different_owner":
        c.profile.side_effect = ValueError()
    if failure == "account_replaced":
        c.app.get_accounts.return_value = [{"home_account_id": "replacement"}]
    if failure == "no_refresh":
        c.cache.search.return_value = []
    if failure == "no_send_scope":
        c.app.acquire_token_by_device_flow.return_value = {**TOKEN, "scope": "User.Read"}
    with pytest.raises(ValueError):
        oauth.authorize("arn", CLIENT if failure != "different_client" else "00000000-0000-4000-8000-000000000001",
                        OWNER, Mock())
    c.secrets.put_secret_value.assert_not_called()


def test_health_check_refreshes_and_verifies_profile_before_cache_rotation(setup_clients):
    c = setup_clients
    assert oauth.access("arn", expected_client=CLIENT, expected_mailbox=OWNER, verify=True) == "fixture"
    c.app.acquire_token_silent_with_error.assert_called_once_with(oauth.SCOPES, account=ACCOUNT, force_refresh=True)
    c.profile.assert_called_once_with("fixture", OWNER)
    c.secrets.update_secret_version_stage.assert_called_once()
    c.app.initiate_device_flow.assert_not_called()


def test_cached_runtime_token_never_starts_setup_or_writes_secret(setup_clients):
    c = setup_clients
    c.cache.has_state_changed = False
    c.app.acquire_token_silent_with_error.return_value = {"access_token": "fixture", "token_type": "Bearer", "token_source": "cache"}
    assert oauth.access("arn") == "fixture"
    c.app.initiate_device_flow.assert_not_called()
    c.secrets.put_secret_value.assert_not_called()


def test_reconsent_and_cache_races_stop_before_send(setup_clients):
    c = setup_clients
    c.app.acquire_token_silent_with_error.return_value = {"error": "interaction_required"}
    with pytest.raises(ValueError):
        oauth.access("arn")
    c.secrets.put_secret_value.assert_not_called()
    c.app.acquire_token_silent_with_error.return_value = TOKEN
    c.secrets.update_secret_version_stage.side_effect = ClientError({"Error": {"Code": "InvalidRequestException"}}, "UpdateSecretVersionStage")
    with pytest.raises(ClientError):
        oauth.access("arn")


def test_graph_identity_verification_is_read_only_and_checks_primary_address(monkeypatch):
    conn = Mock()
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = json.dumps({"id": "p1", "mail": OWNER}).encode()
    verify = oauth._verify_mailbox
    monkeypatch.setattr(oauth, "HTTPSConnection", lambda host, timeout: conn)
    verify("fixture", OWNER.upper())
    with pytest.raises(ValueError):
        verify("fixture", "another@example.invalid")
    assert [call.args[0] for call in conn.request.call_args_list] == ["GET", "GET"]


def test_delegated_delivery_uses_me_instead_of_application_credentials(monkeypatch):
    from meetings_agent import email_delivery as mail

    conn = Mock()
    conn.getresponse.return_value.status = 202
    monkeypatch.setattr(mail, "HTTPSConnection", lambda host, timeout: conn)
    monkeypatch.setenv("GRAPH_SEND_AUTH_MODE", "delegated")
    monkeypatch.setenv("GRAPH_SEND_SECRET_ARN", "arn")
    monkeypatch.setattr(mail, "_table", Mock)
    monkeypatch.setattr(mail, "mailbox_access", lambda *a: pytest.fail("Must not use application mailbox credentials"))
    monkeypatch.setattr(oauth, "access", lambda arn: "fixture")
    assert mail.submit("thread", 1, "allowlisted@example.invalid", "Approved")["status"] == "accepted_by_graph"
    assert conn.request.call_args.args[:2] == ("POST", "/v1.0/me/sendMail")
