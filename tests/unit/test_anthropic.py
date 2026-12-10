import json
from unittest.mock import Mock, patch

import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from demo import agent
from meetings_agent import anthropic_messages, telemetry
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL

MESSAGE = "Un séminaire à Lyon pour 25 personnes le 12 mars 2027."
FACTS = {"ville": "Lyon", "date": "12 mars 2027", "effectif": "25 personnes",
         "multi": False, "hors_sujet": False}


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("ENGINE", "anthropic")
    monkeypatch.delenv("ACCOR_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("ACCOR_MODEL_MAX_ATTEMPTS", raising=False)
    monkeypatch.setattr(anthropic_messages.time, "sleep", Mock())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-only")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_SECRET_ARN", raising=False)
    monkeypatch.delenv("ANTHROPIC_WORKSPACE_ID", raising=False)
    monkeypatch.setattr(anthropic_messages, "_secret_cache", None)
    monkeypatch.setattr(anthropic_messages, "_connections", anthropic_messages.threading.local())
    connection = Mock()
    monkeypatch.setattr(anthropic_messages.http.client, "HTTPSConnection", connection)
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({
        "stop_reason": "end_turn", "content": [{"type": "thinking"}, {"type": "text", "text": json.dumps(FACTS)}],
        "usage": {"input_tokens": 9, "cache_read_input_tokens": 2, "output_tokens": 5},
    }).encode()
    return connection


def test_anthropic_uses_the_graph_and_sanitized_generation_metrics(api, monkeypatch):
    provider = TracerProvider(shutdown_on_exit=False)
    spans = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(spans))
    monkeypatch.setattr(telemetry, "tracer", provider.get_tracer("test"))
    result = agent.handle({"message": MESSAGE})
    assert result["engine"] == "anthropic" and result["route"] == "hôtel" and result["facts"] == FACTS
    api.assert_called_once_with("api.anthropic.com", timeout=20)
    args, kwargs = api.return_value.request.call_args
    assert args == ("POST", "/v1/messages")
    assert kwargs["headers"]["Authorization"] == "Bearer fake-only"
    payload = json.loads(kwargs["body"])
    assert payload["model"] == DEFAULT_ANTHROPIC_MODEL and payload["system"] == agent.PROMPT
    assert payload["messages"] == [{"role": "user", "content": MESSAGE}]
    assert payload["output_config"]["format"] == {"type": "json_schema", "schema": agent.QUALIFICATION_SCHEMA}
    assert "tools" not in payload and "anthropic-workspace-id" not in kwargs["headers"]
    span, = spans.get_finished_spans()
    assert span.name == "anthropic.messages"
    assert span.attributes["gen_ai.provider.name"] == "anthropic"
    assert span.attributes["langfuse.observation.type"] == "generation"
    assert span.attributes["gen_ai.usage.input_tokens"] == 11
    assert span.attributes["gen_ai.usage.output_tokens"] == 5
    assert span.attributes["gen_ai.usage.cache_read.input_tokens"] == 2
    assert span.attributes["accor.request.payload_bytes"] == len(kwargs["body"])
    assert span.attributes["gen_ai.request.max_tokens"] == payload["max_tokens"]
    assert span.attributes["accor.response.payload_bytes"] == len(api.return_value.getresponse.return_value.read.return_value)
    assert MESSAGE not in span.to_json() and "fake-only" not in span.to_json()
    provider.shutdown()


def test_stored_secret_wins_and_custom_eval_prompt_is_supported(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_SECRET_ARN", "arn:fixture-only")
    monkeypatch.setenv("ANTHROPIC_WORKSPACE_ID", "wrkspc_example")
    with patch("boto3.client") as client:
        client.return_value.get_secret_value.return_value = {
            "SecretString": json.dumps({"ANTHROPIC_API_KEY": "stored-fixture"})}
        assert agent.anthropic(MESSAGE, "consigne évaluée") == FACTS
        client.assert_called_once_with("secretsmanager")
        client.return_value.get_secret_value.assert_called_once_with(SecretId="arn:fixture-only")
    request = api.return_value.request.call_args.kwargs
    assert request["headers"]["Authorization"] == "Bearer stored-fixture"
    assert request["headers"]["anthropic-workspace-id"] == "wrkspc_example"
    assert json.loads(request["body"])["system"] == "consigne évaluée"


def test_invalid_secret_never_falls_back_to_the_local_key(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_SECRET_ARN", "arn:fixture-only")
    with patch("boto3.client") as client:
        client.return_value.get_secret_value.return_value = {"SecretString": "invalid-private-content"}
        with pytest.raises(RuntimeError, match="Secret Anthropic") as raised:
            agent.anthropic(MESSAGE)
    assert "private" not in str(raised.value)
    api.assert_not_called()


@pytest.mark.parametrize("reason,blocks", [
    ("refusal", []), ("max_tokens", [{"type": "text", "text": json.dumps(FACTS)}]),
    ("end_turn", [{"type": "text", "text": "invalid-private-json"}]),
    ("end_turn", [{"type": "text", "text": json.dumps(FACTS)}] * 2),
    ("end_turn", [{"type": "text", "text": "{}"}]),
])
def test_malformed_refused_or_truncated_output_is_rejected(api, reason, blocks):
    api.return_value.getresponse.return_value.read.return_value = json.dumps({
        "stop_reason": reason, "content": blocks}).encode()
    with pytest.raises(ValueError, match="Anthropic"):
        agent.handle({"message": MESSAGE})


def test_grounding_still_runs_on_structured_json(api):
    api.return_value.getresponse.return_value.read.return_value = json.dumps({
        "stop_reason": "end_turn", "content": [
            {"type": "text", "text": json.dumps({**FACTS, "ville": "Paris"})}],
    }).encode()
    result = agent.handle({"message": MESSAGE})
    assert result["route"] == "préciser" and result["facts"]["ville"] == ""


def test_http_error_preserves_status_without_logging_response(api):
    response = api.return_value.getresponse.return_value
    response.status = 429
    response.read.return_value = b"private-request-content"
    with pytest.raises(RuntimeError, match="HTTP 429") as raised:
        agent.anthropic(MESSAGE)
    assert "private" not in str(raised.value)
    response.read.assert_not_called()
    assert api.return_value.close.call_count == 3


def test_missing_api_key_fails_before_network(api, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        agent.anthropic(MESSAGE)
    api.assert_not_called()


@pytest.mark.parametrize("model_args,expected", [([], DEFAULT_ANTHROPIC_MODEL), (["test-reviewer"], "test-reviewer")])
def test_reviewer_uses_redacted_evidence_and_only_returns_a_draft(api, monkeypatch, capsys, model_args, expected):
    import sys
    from evals.review_turn import main

    reply = {"draft": "Faire relire le routage et tester une demande de remise.", "evidence_ids": ["p"]}
    api.return_value.getresponse.return_value.read.return_value = json.dumps({
        "stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps(reply)}],
    }).encode()
    monkeypatch.setattr(sys, "argv", ["review", "--case", "en-mixed-failure", "--anthropic-model", *model_args])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["proposal"] == {"status": "needs_review", "model": expected, **reply}
    data = json.loads(api.return_value.request.call_args.kwargs["body"])
    assert set(data["output_config"]["format"]["schema"]["required"]) == {"draft", "evidence_ids"}
    assert data["model"] == expected
    packet = json.loads(data["messages"][0]["content"])
    assert packet["findings"] == result["findings"]
    assert "customer" not in packet and "subject" not in packet
    assert all("text" not in span and "records" not in span for span in packet["spans"])
    assert packet["feedback"] == [{"id": "hotel-17", "reason": "missed_handoff"}]


def test_reviewer_rejects_an_invented_span(api):
    from pathlib import Path
    from meetings_agent.reviewer import inspect_turn, propose_anthropic

    case = json.loads((Path(__file__).resolve().parents[2] / "evals/review_cases.json").read_text())[0]
    api.return_value.getresponse.return_value.read.return_value = json.dumps({
        "stop_reason": "end_turn", "content": [{"type": "text",
            "text": json.dumps({"draft": "Proposition à relire.", "evidence_ids": ["inconnu"]})}],
    }).encode()
    with pytest.raises(ValueError, match="référence inconnue"):
        propose_anthropic("test-model", case, inspect_turn(case))


def test_explicit_memory_tool_call_uses_typed_arguments(api):
    from demo import concierge_model
    response = api.return_value.getresponse.return_value
    update = {key: None for key in concierge_model.UPDATE_FIELDS}
    update.update(date_status="set", date="2026-12-25", departure="2026-12-27",
                  date_evidence="decembr 25-27 2026")
    response.read.return_value = json.dumps({"stop_reason": "tool_use", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": "update_enquiry", "input": {
            "query": "stay 2026-12-25 to 2026-12-27", "updates": update}}]}).encode()
    result = concierge_model.interpret("decembr 25-27 2026", history=[], language="en",
        facts={"context":{"service":"stay"}}, today="2026-12-09")
    payload = json.loads(api.return_value.request.call_args.kwargs["body"])
    assert payload["tool_choice"] == {"type": "auto"}
    assert payload["tools"][0]["name"] == "update_enquiry"
    assert result["updates"]["date"] == "2026-12-25" and result["updates"]["nights"] == 2


def test_reuses_complete_connection_and_refreshes_expired_key(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_SECRET_ARN", "arn:cache-only")
    response = api.return_value.getresponse.return_value
    response.will_close = False
    response.isclosed.return_value = True
    with patch("boto3.client") as client, patch.object(anthropic_messages.time, "monotonic", return_value=100) as clock:
        get = client.return_value.get_secret_value
        get.return_value = {"SecretString": json.dumps({"ANTHROPIC_API_KEY": "old-key"})}
        assert agent.anthropic(MESSAGE) == FACTS
        assert agent.anthropic(MESSAGE) == FACTS
        assert api.call_count == 1 and get.call_count == 1
        assert api.return_value.request.call_count == 2
        clock.return_value += anthropic_messages.SECRET_TTL + 1
        get.return_value = {"SecretString": json.dumps({"ANTHROPIC_API_KEY": "new-key"})}
        assert agent.anthropic(MESSAGE) == FACTS
        assert get.call_count == 2 and api.call_count == 2
        assert api.return_value.request.call_args.kwargs["headers"]["Authorization"] == "Bearer new-key"


def test_auth_failure_invalidates_cache_and_does_not_replay(api, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_SECRET_ARN", "arn:cache-only")
    response = api.return_value.getresponse.return_value
    response.status = 401
    with patch("boto3.client") as client:
        get = client.return_value.get_secret_value
        get.return_value = {"SecretString": json.dumps({"ANTHROPIC_API_KEY": "old-key"})}
        with pytest.raises(RuntimeError, match="HTTP 401"):
            agent.anthropic(MESSAGE)
        assert api.return_value.request.call_count == 1
        get.return_value = {"SecretString": json.dumps({"ANTHROPIC_API_KEY": "new-key"})}
        response.status = 200
        assert agent.anthropic(MESSAGE) == FACTS
        assert get.call_count == 2 and api.return_value.request.call_count == 2
        assert api.return_value.request.call_args.kwargs["headers"]["Authorization"] == "Bearer new-key"


def test_primary_retry_and_alternate_share_budget(api, monkeypatch):
    monkeypatch.setenv("ACCOR_FALLBACK_MODEL", "configured-alternate")
    good = api.return_value.getresponse.return_value
    busy = Mock(status=529)
    busy.getheader.return_value = None
    invalid = Mock(status=200)
    invalid.read.return_value = b"invalid"
    api.return_value.getresponse.side_effect = [busy, invalid, good]
    assert agent.anthropic(MESSAGE) == FACTS
    calls = [json.loads(c.kwargs["body"]) for c in api.return_value.request.call_args_list]
    assert [c.pop("model") for c in calls] == [DEFAULT_ANTHROPIC_MODEL] * 2 + ["configured-alternate"]
    assert calls[0] == calls[1] == calls[2]


def test_transport_timeout_then_configured_alternate_with_two_attempts(api, monkeypatch):
    monkeypatch.setenv("ACCOR_MODEL_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("ACCOR_FALLBACK_MODEL", "configured-alternate")
    good = api.return_value.getresponse.return_value
    api.return_value.getresponse.side_effect = [TimeoutError(), good]
    assert agent.anthropic(MESSAGE) == FACTS
    calls = [json.loads(c.kwargs["body"]) for c in api.return_value.request.call_args_list]
    assert [c["model"] for c in calls] == [DEFAULT_ANTHROPIC_MODEL, "configured-alternate"]


def test_can_disable_retries_and_respect_rate_limit_wait(api, monkeypatch):
    response = api.return_value.getresponse.return_value
    response.status = 429
    for attempts, retry_after in [("1", None), ("3", "180")]:
        api.return_value.request.reset_mock()
        monkeypatch.setenv("ACCOR_MODEL_MAX_ATTEMPTS", attempts)
        response.getheader.return_value = retry_after
        with pytest.raises(RuntimeError, match="HTTP 429"):
            agent.anthropic(MESSAGE)
        assert api.return_value.request.call_count == 1


def test_refusal_cannot_be_bypassed_with_another_model(api, monkeypatch):
    monkeypatch.setenv("ACCOR_FALLBACK_MODEL", "configured-alternate")
    api.return_value.getresponse.return_value.read.return_value = b'{"stop_reason":"refusal"}'
    with pytest.raises(ValueError, match="refus"):
        agent.anthropic(MESSAGE)
    assert api.return_value.request.call_count == 1


def test_semantic_validation_uses_same_retry_budget(api):
    validator = Mock(side_effect=[ValueError("Invalid decision"), None])
    result = anthropic_messages.structured_message(model=DEFAULT_ANTHROPIC_MODEL,
        prompt=agent.PROMPT, message=MESSAGE, schema=agent.QUALIFICATION_SCHEMA, max_tokens=500,
        validate=validator)
    assert result == FACTS and validator.call_count == 2 and api.return_value.request.call_count == 2


def test_unavailable_model_switches_without_replaying_missing_model(api, monkeypatch):
    monkeypatch.setenv("ACCOR_FALLBACK_MODEL", "configured-alternate")
    good = api.return_value.getresponse.return_value
    api.return_value.getresponse.side_effect = [Mock(status=404), good]
    assert agent.anthropic(MESSAGE) == FACTS
    assert [json.loads(c.kwargs["body"])["model"] for c in api.return_value.request.call_args_list] == [
        DEFAULT_ANTHROPIC_MODEL, "configured-alternate"]


def test_default_alternate_and_safe_repair_feedback(api):
    from meetings_agent.config import DEFAULT_ANTHROPIC_FALLBACK_MODEL

    validator = Mock(side_effect=[ValueError("private arbitrary text"),
                                  ValueError("Unsupported price or commercial claim"), None])
    result = anthropic_messages.structured_message(model=DEFAULT_ANTHROPIC_MODEL,
        prompt=agent.PROMPT, message=MESSAGE, schema=agent.QUALIFICATION_SCHEMA, max_tokens=500,
        validate=validator)
    assert result == FACTS
    calls = [json.loads(c.kwargs["body"]) for c in api.return_value.request.call_args_list]
    assert [c["model"] for c in calls] == [DEFAULT_ANTHROPIC_MODEL] * 2 + [DEFAULT_ANTHROPIC_FALLBACK_MODEL]
    assert calls[0]["system"] == agent.PROMPT
    assert "Structured fields failed validation" in calls[1]["system"]
    assert "Unsupported price or commercial claim" in calls[2]["system"]
    assert all("private arbitrary text" not in c["system"] for c in calls)


@pytest.mark.parametrize("disabled", ["", "none"])
def test_alternate_can_be_disabled(api, monkeypatch, disabled):
    monkeypatch.setenv("ACCOR_FALLBACK_MODEL", disabled)
    api.return_value.getresponse.return_value.status = 503
    with pytest.raises(RuntimeError, match="503"):
        agent.anthropic(MESSAGE)
    assert [json.loads(c.kwargs["body"])["model"] for c in api.return_value.request.call_args_list] == [
        DEFAULT_ANTHROPIC_MODEL] * 3
