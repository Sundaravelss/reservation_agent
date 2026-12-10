"""Direct Anthropic Messages transport for server-side, schema-bound extraction."""
import http.client
import json
import os
import random
import threading
import time

from opentelemetry import trace

from meetings_agent.config import DEFAULT_ANTHROPIC_FALLBACK_MODEL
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


def _connection(timeout):
    cached = getattr(_connections, "idle", None)
    _connections.idle = None
    if cached:
        connection, expires = cached
        if time.monotonic() < expires:
            connection.timeout = timeout
            if connection.sock is not None:
                connection.sock.settimeout(timeout)
            return connection
        connection.close()
    return http.client.HTTPSConnection("api.anthropic.com", timeout=timeout)


# Only developer-authored diagnostics may join the system instructions on retry.
REPAIR_REASONS = frozenset({
    "Unsupported or unevidenced change", "Commercial action lacks guest evidence",
    "Review decision disagrees with workflow state", "Inconsistent commercial action",
    "Invalid stay interval", "Invalid tool request", "Unavailable or overridden preference",
    "Reply asks for a known or unsupported field", "Unsupported price or commercial claim",
    "Repeated question", "Reply failed grounding checks", "Accepted draft offer requires the specific proposed action",
    "An offered option must be identified in the reply", "Reply references unknown or repeated options",
})


class InvalidModelOutput(ValueError):
    """The provider returned an unusable answer; a fresh generation may recover."""


class _ModelUnavailable(RuntimeError):
    """The configured Messages endpoint could not find this model."""


class _TransientProviderError(RuntimeError):
    retry_after = 0.0


def structured_message(*, model, prompt, message, schema, max_tokens, tool_name=None, validate=None):
    """Bound retries to inference only. Tool execution lives outside this function."""
    if not model or not model.strip():
        raise ValueError("L’identifiant du modèle Anthropic est vide.")
    attempts = os.getenv("ACCOR_MODEL_MAX_ATTEMPTS", "3")
    if attempts not in {"1", "2", "3"}:
        raise ValueError("ACCOR_MODEL_MAX_ATTEMPTS must be 1, 2 or 3.")
    attempts = int(attempts)
    alternate = os.getenv("ACCOR_FALLBACK_MODEL", DEFAULT_ANTHROPIC_FALLBACK_MODEL).strip()
    if alternate.casefold() == "none":
        alternate = ""
    instructions = prompt
    deadline = time.monotonic() + 45
    selected = model
    for attempt in range(attempts):
        if alternate and attempt > 0 and attempt == attempts - 1:
            selected = alternate
        try:
            document = _request(model=selected, prompt=instructions, message=message, schema=schema,
                                max_tokens=max_tokens, tool_name=tool_name,
                                timeout=min(20, max(0.1, deadline - time.monotonic())))
            if validate is not None:
                try:
                    validate(document)
                except (KeyError, TypeError, ValueError) as invalid:
                    reason = str(invalid)
                    if reason not in REPAIR_REASONS:
                        reason = "Structured fields failed validation"
                    raise InvalidModelOutput(reason) from None
            return document
        except _ModelUnavailable:
            if not alternate or selected == alternate or attempt + 1 == attempts or time.monotonic() >= deadline:
                raise
            selected = alternate
        except (_TransientProviderError, InvalidModelOutput) as error:
            if attempt + 1 == attempts:
                raise
            if isinstance(error, InvalidModelOutput):
                reason = str(error) if str(error) in REPAIR_REASONS else "Structured fields failed validation"
                instructions = f"{prompt}\n\nRetry feedback: {reason}. Re-evaluate the original evidence and return a corrected result."
            delay = max(getattr(error, "retry_after", 0), random.uniform(0.2, 0.5) * 2 ** attempt)
            if time.monotonic() + delay + 1 >= deadline:
                raise
            time.sleep(delay)


def _request(*, model, prompt, message, schema, max_tokens, tool_name, timeout):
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
        connection = _connection(timeout)
        reusable = False
        try:
            connection.request("POST", "/v1/messages", body=body, headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                if response.status == 401:
                    _invalidate_key(key)
                error_type = RuntimeError
                if response.status == 404:
                    error_type = _ModelUnavailable
                elif response.status in {408, 409, 429, 500, 502, 503, 504, 529}:
                    error_type = _TransientProviderError
                error = error_type(f"Anthropic Messages a retourné HTTP {response.status}.")
                if isinstance(error, _TransientProviderError):
                    retry_after = response.getheader("Retry-After")
                    if isinstance(retry_after, str) and retry_after.isdecimal():
                        error.retry_after = int(retry_after)
                error.status_code = response.status
                raise error
            raw = response.read(MAX_RESPONSE_BYTES + 1)
            span.set_attribute("accor.response.payload_bytes", len(raw))
            if len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("Réponse Anthropic trop volumineuse.")
            data = json.loads(raw)
            if not isinstance(data, dict) or not isinstance(data.get("usage", {}), dict):
                raise ValueError("Réponse Anthropic invalide.")
            reusable = response.isclosed() and not response.will_close
            return data
        except (ValueError, OSError, http.client.HTTPException):
            raise _TransientProviderError("Échec du transport ou réponse Anthropic invalide.") from None
        finally:
            if reusable:
                _connections.idle = (connection, time.monotonic() + CONNECTION_IDLE_TTL)
            else:
                connection.close()

    result = model_call(model, send, provider="anthropic", request_bytes=len(body), max_tokens=max_tokens)
    if result.get("stop_reason") == "refusal":
        raise ValueError("Requête Anthropic refusée.")
    content = result.get("content")
    if tool_name:
        calls = [block for block in (content if isinstance(content, list) else []) if isinstance(block, dict)
                 and block.get("type") == "tool_use" and block.get("name") == tool_name]
        if result.get("stop_reason") != "tool_use" or len(calls) != 1:
            raise InvalidModelOutput("Appel de fonction Anthropic incomplet.")
        document = calls[0].get("input")
        if not isinstance(document, dict) or set(document) != set(schema["required"]):
            raise InvalidModelOutput("Champs de l’appel Anthropic invalides.")
        return document
    if result.get("stop_reason") != "end_turn" or not isinstance(content, list):
        raise InvalidModelOutput("Réponse structurée Anthropic incomplète.")
    # Thinking blocks may precede the JSON. Do not retain or export them.
    texts = [block.get("text") for block in content if isinstance(block, dict) and block.get("type") == "text"]
    if len(texts) != 1 or not isinstance(texts[0], str):
        raise InvalidModelOutput("Réponse structurée Anthropic invalide.")
    try:
        document = json.loads(texts[0])
    except ValueError:
        raise InvalidModelOutput("JSON structuré Anthropic invalide.") from None
    if not isinstance(document, dict) or set(document) != set(schema["required"]):
        raise InvalidModelOutput("Champs de la réponse structurée Anthropic invalides.")
    return document
