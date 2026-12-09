"""Direct Anthropic Messages transport for server-side, schema-bound extraction."""
import http.client
import json
import os
import threading
import time

from opentelemetry import trace

from meetings_agent.telemetry import model_call


_secret_cache = None
_secret_lock = threading.Lock()
_connections = threading.local()
SECRET_TTL = 60
CONNECTION_IDLE_TTL = 20
MAX_RESPONSE_BYTES = 1024 * 1024


def _api_key():
    global _secret_cache
    secret_arn = os.environ.get("ANTHROPIC_SECRET_ARN")
    if secret_arn:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
        # Cache one configured secret per process, not per turn or model call.
        with _secret_lock:
            if _secret_cache and _secret_cache[0] == secret_arn and time.monotonic() < _secret_cache[1]:
                return _secret_cache[2]
            try:
                secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)
                key = json.loads(secret["SecretString"])["ANTHROPIC_API_KEY"]
            except (BotoCoreError, ClientError, KeyError, TypeError, ValueError):
                raise RuntimeError("Secret Anthropic inaccessible ou invalide.") from None
            if not isinstance(key, str) or not key.strip():
                raise RuntimeError("Secret Anthropic inaccessible ou invalide.")
            key = key.strip()
            _secret_cache = (secret_arn, time.monotonic() + SECRET_TTL, key)
            return key
    key = os.getenv("ANTHROPIC_API_KEY")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Configurer ANTHROPIC_API_KEY ou ANTHROPIC_SECRET_ARN.")
    return key.strip()


def _invalidate_key(key):
    global _secret_cache
    with _secret_lock:
        if _secret_cache and _secret_cache[2] == key:
            _secret_cache = None


def _connection():
    cached = getattr(_connections, "idle", None)
    _connections.idle = None
    if cached:
        connection, expires = cached
        if time.monotonic() < expires:
            return connection
        connection.close()
    return http.client.HTTPSConnection("api.anthropic.com", timeout=30)


def structured_message(*, model, prompt, message, schema, max_tokens, tool_name=None):
    """Request one JSON document and accept only a complete, schema-bound response."""
    if not model or not model.strip():
        raise ValueError("L’identifiant du modèle Anthropic est vide.")
    key = _api_key()
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json",
               "anthropic-version": "2026-10-21"}
    if workspace := os.getenv("ANTHROPIC_WORKSPACE_ID"):
        headers["anthropic-workspace-id"] = workspace
    payload = {
        "model": model, "max_tokens": max_tokens, "system": prompt,
        "messages": [{"role": "user", "content": message}],
        "output_config": {"format": {"type": "json_schema", "schema": schema}},
    }

    if tool_name:
        payload.pop("output_config")
        payload["tools"] = [{"name": tool_name, "description": "Record validated enquiry updates from the conversation.", "input_schema": schema}]
        payload["tool_choice"] = {"type": "auto"}

    # Compact wire JSON avoids whitespace/ASCII escapes without changing supplied facts.
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    def send():
        span = trace.get_current_span()
        connection = _connection()
        reusable = False
        try:
            connection.request("POST", "/v1/messages", body=body, headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                if response.status == 401:
                    _invalidate_key(key)
                error = RuntimeError(f"Anthropic Messages a retourné HTTP {response.status}.")
                error.status_code = response.status
                raise error
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            span.set_attribute("accor.response.payload_bytes", len(raw))
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("Réponse Anthropic trop volumineuse.")
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("Réponse Anthropic invalide.")
            reusable = response.isclosed() and not response.will_close
            return data
        except (ValueError, OSError, http.client.HTTPException):
            # Never replay a POST automatically after an ambiguous transport failure.
            raise RuntimeError("Échec du transport ou réponse Anthropic invalide.") from None
        finally:
            if reusable:
                _connections.idle = (connection, time.monotonic() + CONNECTION_IDLE_TTL)
            else:
                connection.close()

    result = model_call(model, send, provider="anthropic", request_bytes=len(body), max_tokens=max_tokens)
    content = result.get("content")
    if tool_name:
        calls = [block for block in (content or []) if isinstance(block, dict)
                 and block.get("type") == "tool_use" and block.get("name") == tool_name]
        if result.get("stop_reason") != "tool_use" or len(calls) != 1:
            raise ValueError("Appel de fonction Anthropic incomplet.")
        document = calls[0].get("input")
        if not isinstance(document, dict) or set(document) != set(schema["required"]):
            raise ValueError("Champs de l’appel Anthropic invalides.")
        return document
    if result.get("stop_reason") != "end_turn" or not isinstance(content, list):
        raise ValueError("Réponse structurée Anthropic incomplète.")
    # Thinking blocks may precede the JSON. Do not retain or export them.
    texts = [block.get("text") for block in content if isinstance(block, dict) and block.get("type") == "text"]
    if len(texts) != 1 or not isinstance(texts[0], str):
        raise ValueError("Réponse structurée Anthropic invalide.")
    try:
        document = json.loads(texts[0])
    except ValueError:
        raise ValueError("JSON structuré Anthropic invalide.") from None
    if not isinstance(document, dict) or set(document) != set(schema["required"]):
        raise ValueError("Champs de la réponse structurée Anthropic invalides.")
    return document
