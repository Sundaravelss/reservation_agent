"""Application spans shared by the demo and the runtime. Never attach message bodies."""
from contextlib import contextmanager
import base64
import json
import os
from urllib.parse import urlparse

from opentelemetry import trace
from opentelemetry.trace import StatusCode

tracer = trace.get_tracer("meetings_agent")


@contextmanager
def operation(name, attributes=None):
    types = {"agent.request": "agent", "bedrock.converse": "generation",
             "anthropic.messages": "generation", "inventory.search": "tool",
             "policy.decide": "guardrail", "guardrail.check": "guardrail", "review.audit": "evaluator"}
    attributes = {"langfuse.observation.type": types.get(name, "span"), **(attributes or {})}
    if "accor.workload" in attributes:
        attributes["langfuse.observation.metadata.workload"] = attributes["accor.workload"]
    with tracer.start_as_current_span(
        name, attributes=attributes, record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            yield span
        except Exception as exc:
            span.set_attribute("error.type", type(exc).__name__)
            span.set_status(StatusCode.ERROR)
            raise
        else:
            span.set_status(StatusCode.OK)


def model_call(model_id, converse, *, provider="aws.bedrock", request_bytes=None, max_tokens=None):
    """Time one logical SDK call, including SDK retries. Report only returned usage."""
    span_name = {"aws.bedrock": "bedrock.converse", "anthropic": "anthropic.messages"}[provider]
    with operation(span_name, {"gen_ai.provider.name": provider,
                   "gen_ai.operation.name": "chat", "gen_ai.request.model": model_id}) as span:
        if type(request_bytes) is int and request_bytes >= 0:
            span.set_attribute("accor.request.payload_bytes", request_bytes)
        if type(max_tokens) is int and max_tokens > 0:
            span.set_attribute("gen_ai.request.max_tokens", max_tokens)
        try:
            response = converse()
        except Exception as error:
            metadata = getattr(error, "response", {}).get("ResponseMetadata", {})
            status = metadata.get("HTTPStatusCode", getattr(error, "status_code", None))
            if type(status) is int:
                span.set_attribute("http.response.status_code", status)
            if "RetryAttempts" in metadata:
                span.set_attribute("accor.retry_count", metadata["RetryAttempts"])
            raise
        usage = response.get("usage", {})
        counters = (
            ("inputTokens", "gen_ai.usage.input_tokens"),
            ("outputTokens", "gen_ai.usage.output_tokens"),
            ("cacheReadInputTokens", "gen_ai.usage.cache_read.input_tokens"),
            ("cacheWriteInputTokens", "accor.usage.cache_write_tokens"),
        )
        if provider == "anthropic":
            counters = (
                ("input_tokens", "gen_ai.usage.input_tokens"),
                ("output_tokens", "gen_ai.usage.output_tokens"),
                ("cache_read_input_tokens", "gen_ai.usage.cache_read.input_tokens"),
                ("cache_creation_input_tokens", "accor.usage.cache_write_tokens"),
            )
            # Anthropic reports uncached input separately. OTel input includes cache usage.
            if type(usage.get("input_tokens")) is int:
                total_input = sum(usage[k] for k in ("input_tokens", "cache_read_input_tokens",
                                  "cache_creation_input_tokens") if type(usage.get(k)) is int)
                usage = {**usage, "input_tokens": total_input}
        for key, attr in counters:
            if type(usage.get(key)) is int:
                span.set_attribute(attr, usage[key])
        retries = response.get("ResponseMetadata", {}).get("RetryAttempts")
        if type(retries) is int:
            span.set_attribute("accor.retry_count", retries)
        return response


def preview(span, direction, values):
    """Callers supply structured demo facts, never guest message bodies."""
    span.set_attribute("langfuse.observation." + direction, json.dumps(values, ensure_ascii=False))


def langfuse_destination(secret_arn):
    """Return HTTPS OTLP endpoint and server-side headers; never export secret values."""
    import boto3
    from botocore.config import Config

    client = boto3.client("secretsmanager", config=Config(
        connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 1}))
    values = json.loads(client.get_secret_value(SecretId=secret_arn)["SecretString"])
    base, public, secret = (values[k] for k in ("base_url", "public_key", "secret_key"))
    if not all(isinstance(v, str) and v.strip() for v in (base, public, secret)):
        raise ValueError("Invalid Langfuse configuration")
    url = urlparse(base)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or url.query or url.fragment or url.path not in ("", "/")):
        raise ValueError("Langfuse requires an HTTPS origin")
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    return base.rstrip("/") + "/api/public/otel/v1/traces", {
        "Authorization": f"Basic {token}", "x-langfuse-ingestion-version": "4"}


def configure_runtime_export(*, endpoint=None, headers=None):
    """Export in the background. An existing SDK provider retains its AWS processors."""
    secret_arn = os.getenv("ACCOR_LANGFUSE_SECRET_ARN")
    try:
        if secret_arn:
            endpoint, headers = langfuse_destination(secret_arn)
        elif not endpoint and not os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
            return
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        current = trace.get_tracer_provider()
        if isinstance(current, trace.ProxyTracerProvider):
            provider = TracerProvider(resource=Resource.create({
                "service.name": os.getenv("OTEL_SERVICE_NAME", "meetings-events-agent")}))
            provider.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint, headers=headers, timeout=3)))
            trace.set_tracer_provider(provider)
        elif secret_arn and isinstance(current, TracerProvider):
            # An explicitly configured secondary destination can coexist with ADOT.
            current.add_span_processor(BatchSpanProcessor(
                OTLPSpanExporter(endpoint=endpoint, headers=headers, timeout=3)))
    except Exception as error:
        # Observability is best effort; do not prevent a case from being processed.
        print("Telemetry configuration unavailable:", type(error).__name__)
