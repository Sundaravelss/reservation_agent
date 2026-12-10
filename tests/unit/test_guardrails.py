from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from meetings_agent import guardrails


def test_moderation_disabled_for_offline_demo(monkeypatch):
    monkeypatch.delenv("ACCOR_GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("ACCOR_GUARDRAIL_VERSION", raising=False)
    assert guardrails.allows("A hotel in Lyon", source="INPUT")


@pytest.mark.parametrize("action,expected", [("NONE", True), ("GUARDRAIL_INTERVENED", False)])
def test_configured_moderation_checks_text(monkeypatch, action, expected):
    monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "example")
    monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", "1")
    client = Mock()
    client.return_value.apply_guardrail.return_value = {"action": action}
    monkeypatch.setattr("boto3.client", client)
    assert guardrails.allows("fixture", source="OUTPUT") is expected
    assert client.return_value.apply_guardrail.call_args.kwargs["source"] == "OUTPUT"


def test_moderation_service_failure_does_not_allow_content(monkeypatch):
    monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "example")
    monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", "1")
    client = Mock()
    client.return_value.apply_guardrail.side_effect = ClientError({"Error":{"Code":"ThrottlingException"}}, "ApplyGuardrail")
    monkeypatch.setattr("boto3.client", client)
    with pytest.raises(guardrails.GuardrailUnavailable):
        guardrails.allows("fixture", source="INPUT")


def test_required_mode_fails_closed_if_configuration_is_missing(monkeypatch):
    monkeypatch.delenv("ACCOR_GUARDRAIL_ID", raising=False)
    monkeypatch.delenv("ACCOR_GUARDRAIL_VERSION", raising=False)
    monkeypatch.setenv("ACCOR_GUARDRAIL_REQUIRED", "1")
    with pytest.raises(guardrails.GuardrailUnavailable):
        guardrails.status()
    with pytest.raises(guardrails.GuardrailUnavailable):
        guardrails.allows("Hotel in Lyon", source="INPUT")


@pytest.mark.parametrize("version", ["DRAFT", "0", "invalid", ""])
def test_only_published_guardrail_versions_are_accepted(monkeypatch, version):
    monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "example")
    monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", version)
    with pytest.raises(guardrails.GuardrailUnavailable):
        guardrails.configuration()


def test_moderation_supplies_city_context_only_for_exact_catalogue_values(monkeypatch):
    from unittest.mock import patch
    monkeypatch.setenv("ACCOR_GUARDRAIL_ID", "fixture")
    monkeypatch.setenv("ACCOR_GUARDRAIL_VERSION", "1")
    with patch("boto3.client") as client:
        apply = client.return_value.apply_guardrail
        apply.return_value = {"action": "GUARDRAIL_INTERVENED"}
        for message, expected in (("lyon", "Hotel enquiry destination city: Lyon."), ("Lyon plus other text", "Lyon plus other text")):
            assert not guardrails.allows(message, source="INPUT")
            assert apply.call_args.kwargs["content"][0]["text"]["text"] == expected
