import csv
import json
import sqlite3
import subprocess
import sys
import pytest

from observability.record import record


def test_capture_records_actual_otel_children_and_missing_values(tmp_path):
    output = tmp_path / "capture"
    subprocess.run([sys.executable, "-m", "observability.capture", "--out", str(output)], check=True)
    with (output / "metrics.csv").open() as stream:
        values = {(r["cohort"],r["metric_id"]):r["value"] for r in csv.DictReader(stream)}
    assert float(values["inventory_eval", "routing_accuracy"]) == 100
    assert values["inventory_eval", "input_tokens"] == ""
    assert float(values["review_fixture", "memory_retrieval_accuracy"]) == 50
    records = [json.loads(line) for line in (output / "spans.jsonl").read_text().splitlines()]
    roots = {s["span_id"] for s in records if s["name"] == "agent.request"}
    assert len(roots) == 16
    assert all(s["parent_id"] in roots for s in records if s["name"] != "agent.request")
    assert len({(s["trace_id"],s["span_id"]) for s in records}) == 44
    assert {p.name for p in output.iterdir()} == {"spans.jsonl", "metrics.csv"}


def test_external_measurement_requires_evidence_and_resists_double_counting(tmp_path):
    db = tmp_path / "ledger.sqlite"
    args = dict(metric="conversion_rate", source="fixture-v1", cohort="test", start="2026-12-01T00:00:00Z",
                end="2026-12-02T00:00:00Z", value=25.0, samples=4)
    record(db, **args)
    with pytest.raises(sqlite3.IntegrityError):
        record(db, **args)
    with pytest.raises(ValueError):
        record(db, **(args | {"metric":"customer_satisfaction","samples":0}))
    with pytest.raises(ValueError):
        record(db, **(args | {"metric":"revenue_generated"}))


def test_model_usage_records_only_returned_counters_and_redacts_errors(monkeypatch):
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from meetings_agent import telemetry

    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(telemetry, "tracer", provider.get_tracer("test"))
    telemetry.model_call("test-model", lambda: {
        "usage": {"inputTokens": 10, "outputTokens": 0}, "ResponseMetadata": {"RetryAttempts": 1}},
        request_bytes=123, max_tokens=256)
    def fail():
        raise TimeoutError("sensitive customer content")
    with pytest.raises(TimeoutError):
        telemetry.model_call("test-model", fail)
    success, failed = exporter.get_finished_spans()
    assert success.attributes["gen_ai.usage.output_tokens"] == 0
    assert "gen_ai.usage.cache_read.input_tokens" not in success.attributes
    assert success.attributes["accor.retry_count"] == 1
    assert success.attributes["accor.request.payload_bytes"] == 123
    assert success.attributes["gen_ai.request.max_tokens"] == 256
    assert failed.status.status_code.name == "ERROR"
    assert failed.attributes["error.type"] == "TimeoutError"
    assert "sensitive customer content" not in failed.to_json()
    provider.shutdown()


def test_langfuse_secret_never_blocks_request_on_unavailable_export(monkeypatch, capsys):
    from meetings_agent import telemetry

    monkeypatch.setenv("ACCOR_LANGFUSE_SECRET_ARN", "fixture-secret")
    def unavailable(_):
        raise RuntimeError("private credential")
    monkeypatch.setattr(telemetry, "langfuse_destination", unavailable)
    telemetry.configure_runtime_export()
    assert "RuntimeError" in capsys.readouterr().out
    assert telemetry.model_call("test", lambda: {"usage": {}}) == {"usage": {}}


def test_langfuse_secret_uses_https_and_auth_header(monkeypatch):
    import boto3
    from meetings_agent import telemetry

    values = {"base_url": "https://langfuse.invalid", "public_key": "pk", "secret_key": "sk"}
    class Secrets:
        def get_secret_value(self, **kwargs):
            return {"SecretString": json.dumps(values)}
    monkeypatch.setattr(boto3, "client", lambda *a, **kw: Secrets())
    endpoint, headers = telemetry.langfuse_destination("fixture")
    assert endpoint == "https://langfuse.invalid/api/public/otel/v1/traces"
    assert headers["Authorization"] == "Basic cGs6c2s="
    values["base_url"] = "http://langfuse.invalid"
    with pytest.raises(ValueError):
        telemetry.langfuse_destination("fixture")
