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
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-only")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    monkeypatch.delenv("ANTHROPIC_SECRET_ARN", raising=False)
    monkeypatch.delenv("ANTHROPIC_WORKSPACE_ID", raising=False)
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
    api.assert_called_once_with("api.anthropic.com", timeout=30)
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
    api.return_value.close.assert_called_once()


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
