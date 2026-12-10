"""Optional, provider-independent Bedrock content checks for the concierge."""
import logging
import os
import re

from .telemetry import operation


class GuardrailUnavailable(RuntimeError):
    pass


def configuration():
    """Validate configuration without contacting AWS or exposing identifiers."""
    identifier = os.getenv("ACCOR_GUARDRAIL_ID", "").strip()
    version = os.getenv("ACCOR_GUARDRAIL_VERSION", "").strip()
    required = os.getenv("ACCOR_GUARDRAIL_REQUIRED", "0")
    if required not in {"0", "1"}:
        raise GuardrailUnavailable("Moderation requirement must be 0 or 1.")
    if not identifier and not version and required == "0":
        # The offline demonstration has no AWS dependency.
        return None
    if not identifier or not re.fullmatch(r"[1-9][0-9]{0,7}", version):
        raise GuardrailUnavailable("A published moderation guardrail version is required.")
    return identifier, version


def status():
    return {"enabled": configuration() is not None,
            "required": os.getenv("ACCOR_GUARDRAIL_REQUIRED", "0") == "1"}


def allows(text, *, source):
    configured = configuration()
    if not configured:
        return True
    identifier, version = configured
    if source not in {"INPUT", "OUTPUT"} or not isinstance(text, str):
        raise GuardrailUnavailable("Invalid moderation request.")
    if not text.strip():
        return True
    if source == "INPUT":
        from .catalogue import CITIES
        city = next((name for name in CITIES if name.casefold() == text.strip().casefold()), None)
        if city:
            text = f"Hotel enquiry destination city: {city}."
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    from botocore.config import Config
    try:
        with operation("guardrail.check", {"accor.guardrail.source": source}) as span:
            result = boto3.client("bedrock-runtime", config=Config(
                connect_timeout=3, read_timeout=10, retries={"total_max_attempts": 1})).apply_guardrail(
                guardrailIdentifier=identifier, guardrailVersion=version,
                source=source, content=[{"text": {"text": text, "qualifiers": ["guard_content"]}}])
            action = result.get("action")
            if action not in {"NONE", "GUARDRAIL_INTERVENED"}:
                raise GuardrailUnavailable("Moderation returned an unknown decision.")
            span.set_attribute("accor.guardrail.decision", action)
            if action == "GUARDRAIL_INTERVENED":
                policies = sorted({key for assessment in result.get("assessments", []) for key in assessment
                                   if key in {"contentPolicy", "topicPolicy", "wordPolicy", "sensitiveInformationPolicy"}})
                logging.getLogger(__name__).info("Moderation intervention source=%s assessed_policies=%s", source, policies)
            return action == "NONE"
    except (BotoCoreError, ClientError):
        raise GuardrailUnavailable("Moderation service is temporarily unavailable.") from None
