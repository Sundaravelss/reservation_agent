"""All cloud responses are mocked. No AWS credentials or paid requests."""
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from demo import concierge_model
from meetings_agent.grounding import allows_response, configuration_status, trusted_source
from meetings_agent.guardrails import GuardrailUnavailable


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    monkeypatch.delenv("ACCOR_GROUNDING_REQUIRED", raising=False)
    for prefix in ("ACCOR_GROUNDING", "ACCOR_REASONING"):
        for suffix in ("_GUARDRAIL_ID", "_GUARDRAIL_VERSION", "_REGION"):
            monkeypatch.delenv(prefix + suffix, raising=False)


def enable(monkeypatch, prefix):
    monkeypatch.setenv(prefix + "_GUARDRAIL_ID", "arn:aws:bedrock:eu-west-3:123456789012:guardrail/example")
    monkeypatch.setenv(prefix + "_GUARDRAIL_VERSION", "1")


def output(*, score=0.9, action="NONE"):
    return {"action": action, "assessments": [{
        "contextualGroundingPolicy": {"filters": [
            {"type": "GROUNDING", "score": score, "threshold": 0.7, "action": "NONE"},
            {"type": "RELEVANCE", "score": 0.9, "threshold": 0.7, "action": "NONE"},
        ]}
    }]}


def test_disabled_without_config():
    assert allows_response("answer", message="question", facts={}, language="en")


def test_qualifiers_service_uses_authoritative_facts(monkeypatch):
    enable(monkeypatch, "ACCOR_GROUNDING")
    client = Mock()
    client.return_value.apply_guardrail.return_value = output()
    monkeypatch.setattr("boto3.client", client)
    facts = {"context": {"city": "Lyon", "date_evidence": "sensitive raw evidence",
                         "history": "other private data"}, "grounding": "Trusted Lyon fixture"}
    assert allows_response("answer", message="question", facts=facts, language="en")
    assert "sensitive raw evidence" not in trusted_source(facts)
    assert "other private data" not in trusted_source(facts)
    kwargs = client.return_value.apply_guardrail.call_args.kwargs
    assert kwargs["source"] == "OUTPUT" and kwargs["guardrailVersion"] == "1"
    blocks = [entry["text"] for entry in kwargs["content"]]
    assert [entry["qualifiers"] for entry in blocks] == [["grounding_source"], ["query"], ["guard_content"]]
    assert "Trusted Lyon fixture" in blocks[0]["text"] and "Lyon" in blocks[0]["text"]
    assert client.call_args.kwargs["region_name"] == "eu-west-3"


@pytest.mark.parametrize("result", [output(score=0.4), output(action="GUARDRAIL_INTERVENED")])
def test_grounding_intervention_or_low_score_rejects(monkeypatch, result):
    enable(monkeypatch, "ACCOR_GROUNDING")
    client = Mock()
    client.return_value.apply_guardrail.return_value = result
    monkeypatch.setattr("boto3.client", client)
    assert not allows_response("answer", message="question", facts={}, language="en")


def test_missing_assessment_not_treated_as_pass(monkeypatch):
    enable(monkeypatch, "ACCOR_GROUNDING")
    client = Mock()
    client.return_value.apply_guardrail.return_value = {"action": "NONE"}
    monkeypatch.setattr("boto3.client", client)
    with pytest.raises(GuardrailUnavailable):
        allows_response("answer", message="question", facts={}, language="en")


def test_incomplete_or_draft_configuration_fails_closed(monkeypatch):
    monkeypatch.setenv("ACCOR_GROUNDING_GUARDRAIL_ID", "example")
    with pytest.raises(GuardrailUnavailable):
        allows_response("answer", message="question", facts={}, language="en")
    monkeypatch.setenv("ACCOR_GROUNDING_GUARDRAIL_VERSION", "DRAFT")
    with pytest.raises(GuardrailUnavailable):
        allows_response("answer", message="question", facts={}, language="en")


def test_service_failure_does_not_return_unchecked_output(monkeypatch):
    enable(monkeypatch, "ACCOR_GROUNDING")
    client = Mock()
    client.return_value.apply_guardrail.side_effect = ClientError(
        {"Error": {"Code": "ThrottlingException"}}, "ApplyGuardrail")
    monkeypatch.setattr("boto3.client", client)
    with pytest.raises(GuardrailUnavailable):
        allows_response("answer", message="question", facts={}, language="en")


@pytest.mark.parametrize("finding,allowed", [
    ({"valid": {"translation": {"claims": ["x"]}}}, True),
    ({"valid": {"translation": {"claims": ["x"], "untranslatedClaims": ["y"]}}}, False),
    ({"invalid": {}}, False), ({"satisfiable": {}}, False), ({"translationAmbiguous": {}}, False),
    ({"noTranslations": {}}, False), ({"tooComplex": {}}, False), ({"impossible": {}}, False),
])
def test_automated_reasoning_findings_have_to_be_valid(monkeypatch, finding, allowed):
    enable(monkeypatch, "ACCOR_REASONING")
    client = Mock()
    client.return_value.apply_guardrail.return_value = {
        "action": "NONE", "assessments": [{"automatedReasoningPolicy": {"findings": [finding]}}]}
    monkeypatch.setattr("boto3.client", client)
    assert allows_response("answer", message="question", facts={}, language="en") is allowed
    assert allows_response("réponse", message="question", facts={}, language="fr")
    assert client.return_value.apply_guardrail.call_count == 1


def test_non_grounded_generated_prose_regenerates_then_uses_tool_summary(monkeypatch):
    monkeypatch.setattr(concierge_model, "structured_message", Mock(return_value={
        "kind": "answer", "text": "The sample menu is €39.", "asked_fields": []}))
    cloud = Mock(return_value=False)
    monkeypatch.setattr(concierge_model, "allows_response", cloud)
    source = "Bistrot des Quais — 39 €"
    assert concierge_model.reply("Table for two?", history=[], language="en",
                                 facts={"grounding": source}) == source
    assert cloud.call_count == 2


def test_local_business_rule_blocks_fabricated_confirmation_before_cloud(monkeypatch):
    monkeypatch.setattr(concierge_model, "structured_message", Mock(return_value={
        "kind": "answer", "text": "Your reservation is confirmed.", "asked_fields": []}))
    cloud = Mock(return_value=True)
    monkeypatch.setattr(concierge_model, "allows_response", cloud)
    assert concierge_model.reply("Book?", history=[], language="en",
                                 facts={"grounding": "Staff review required."}) == "Staff review required."
    cloud.assert_not_called()



def test_mandatory_grounding_requires_complete_configuration(monkeypatch):
    monkeypatch.setenv("ACCOR_GROUNDING_REQUIRED", "1")
    with pytest.raises(GuardrailUnavailable):
        configuration_status()
    with pytest.raises(GuardrailUnavailable):
        allows_response("answer", message="question", facts={}, language="en")
    enable(monkeypatch, "ACCOR_GROUNDING")
    assert configuration_status() == {
        "grounding_configured": True, "grounding_required": True,
        "reasoning_configured": False, "reasoning_languages": ["en"],
    }


def test_reasoning_requires_supported_region(monkeypatch):
    enable(monkeypatch, "ACCOR_REASONING")
    monkeypatch.setenv("ACCOR_REASONING_GUARDRAIL_ID",
                        "arn:aws:bedrock:eu-north-1:123456789012:guardrail/example")
    with pytest.raises(GuardrailUnavailable):
        configuration_status()



def test_catalogue_only_price_not_treated_as_current_quote(monkeypatch):
    # EUR 135 exists in the Bordeaux catalogue, but only the EUR 39
    # restaurant result is authoritative for this enquiry.
    monkeypatch.setattr(concierge_model, "structured_message", Mock(return_value={
        "kind": "answer", "text": "The current table is €135.", "asked_fields": []}))
    cloud = Mock(return_value=True)
    monkeypatch.setattr(concierge_model, "allows_response", cloud)
    source = "Bistrot des Quais — 39 €"
    facts = {"context": {"city": "Bordeaux"}, "grounding": source}
    assert concierge_model.reply("What is the price?", history=[], language="en", facts=facts) == source
    cloud.assert_not_called()


def test_policy_draft_matches_installed_aws_api_shape():
    """Local shape validation: AWS policy compilation/testing remains a staging task."""
    from pathlib import Path
    import json
    import re

    import botocore.session
    from botocore.validate import validate_parameters

    policy = json.loads((Path(__file__).resolve().parents[2] / "docs/evaluation"
                         / "automated-reasoning-policy-draft.json").read_text())
    operation = botocore.session.get_session().get_service_model("bedrock").operation_model(
        "CreateAutomatedReasoningPolicy")
    validate_parameters({"name": "accor-demo-policy-draft", "policyDefinition": policy},
                        operation.input_shape)
    names = {variable["name"] for variable in policy["variables"]}
    assert all(re.fullmatch(r"[A-Z][0-9A-Z]{11}", rule["id"]) for rule in policy["rules"])
    assert len({rule["id"] for rule in policy["rules"]}) == len(policy["rules"])
    for rule in policy["rules"]:
        assert set(re.findall(r"[A-Za-z][A-Za-z0-9_]*", rule["expression"])) - {"not"} <= names
