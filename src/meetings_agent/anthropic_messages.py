"""Direct Anthropic Messages transport for server-side, schema-bound extraction."""
import http.client
import json
import os

from meetings_agent.telemetry import model_call


def _api_key():
    secret_arn = os.environ.get("ANTHROPIC_SECRET_ARN")
    if secret_arn:
        import boto3
        from botocore.exceptions import BotoCoreError, ClientError
        try:
            secret = boto3.client("secretsmanager").get_secret_value(SecretId=secret_arn)
            key = json.loads(secret["SecretString"])["ANTHROPIC_API_KEY"]
        except (BotoCoreError, ClientError, KeyError, TypeError, ValueError):
            raise RuntimeError("Secret Anthropic inaccessible ou invalide.") from None
    else:
        key = os.getenv("ANTHROPIC_API_KEY")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("Configurer ANTHROPIC_API_KEY ou ANTHROPIC_SECRET_ARN.")
    return key.strip()


def structured_message(*, model, prompt, message, schema, max_tokens):
    """Request one JSON document and accept only a complete, schema-bound response."""
    if not model or not model.strip():
        raise ValueError("L’identifiant du modèle Anthropic est vide.")
    headers = {"Authorization": "Bearer " + _api_key(), "Content-Type": "application/json",
               "anthropic-version": "2026-10-21"}
    if workspace := os.getenv("ANTHROPIC_WORKSPACE_ID"):
        headers["anthropic-workspace-id"] = workspace
    payload = {
        "model": model, "max_tokens": max_tokens, "system": prompt,
        "messages": [{"role": "user", "content": message}],
        "output_config": {"format": {"type": "json_schema", "schema": schema}},
    }

    def send():
        connection = http.client.HTTPSConnection("api.anthropic.com", timeout=30)
        try:
            connection.request("POST", "/v1/messages", body=json.dumps(payload).encode(),
                               headers=headers)
            response = connection.getresponse()
            if response.status != 200:
                error = RuntimeError(f"Anthropic Messages a retourné HTTP {response.status}.")
                error.status_code = response.status
                raise error
            data = json.loads(response.read(1024 * 1024))
            if not isinstance(data, dict):
                raise ValueError("Réponse Anthropic invalide.")
            return data
        except (ValueError, OSError, http.client.HTTPException):
            raise RuntimeError("Échec du transport ou réponse Anthropic invalide.") from None
        finally:
            connection.close()

    result = model_call(model, send, provider="anthropic")
    content = result.get("content")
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
