"""Independent Bedrock grounding and optional Automated Reasoning checks.

The model can write the prose; the application controls authoritative facts.
Never pass prior assistant responses, raw date evidence, or a whole catalogue
as the grounding source.
"""
import json
import os
import re

from .guardrails import GuardrailUnavailable
from .telemetry import operation


POLICY = (
    "This is a fictional hotel demonstration. Availability and prices are indicative only. "
    "An offer from the demo inventory is not a confirmed reservation, payment, cancellation, "
    "modification, guaranteed rate or completed external action. Commercial commitments require "
    "staff review; the concierge cannot execute a reservation or payment. "
    "A reservation lookup may report a previously recorded fictional booking status. It never creates or changes a booking. "
    "An unverified reference means the demo could not verify the supplied reference. "
    "A public property listing does not establish availability. "
    "The concierge can help with hotels, meeting and event planning, dining, spa, and reservation enquiries."
)
REASONING_REGIONS = {"us-east-1", "us-west-2", "us-east-2", "eu-central-1",
                     "eu-west-3", "eu-west-1", "ap-southeast-2"}
CONTEXT_FIELDS = {
    "service", "city", "ville", "date", "arrival", "departure", "nights", "guests",
    "effectif", "time", "start", "end", "debut", "fin", "layout", "disposition",
    "occupancy", "group", "budget_eur", "asked", "cities", "criteria", "event_format",
}


def trusted_source(facts):
    """Use only the current deterministic card; ignore conversation text and evidence."""
    context = facts.get("context") or {}
    payload = {
        "enquiry": {key: value for key, value in context.items() if key in CONTEXT_FIELDS},
        "current_offers": facts.get("offers", []),
        "selected_offer": facts.get("selected_offer"),
        "availability_result": facts.get("availability", {}),
        "workflow_status": facts.get("status", ""),
        "current_tool_summary": facts.get("grounding", ""),
    }
    return POLICY + "\n" + json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _configuration(prefix):
    identifier = os.getenv(prefix + "_GUARDRAIL_ID")
    version = os.getenv(prefix + "_GUARDRAIL_VERSION")
    region = os.getenv(prefix + "_REGION")
    if not identifier and not version and not region:
        return None
    # Never attach a mutable DRAFT or silently ignore a partially configured guardrail.
    if not identifier or not version or not re.fullmatch(r"[1-9][0-9]*", version):
        raise GuardrailUnavailable("Grounding or reasoning configuration is incomplete.")
    if identifier.startswith("arn:"):
        parts = identifier.split(":")
        if len(parts) != 6 or parts[2] != "bedrock" or not parts[3] or not parts[5].startswith("guardrail/"):
            raise GuardrailUnavailable("Invalid guardrail ARN.")
        arn_region = parts[3]
        if region and region != arn_region:
            raise GuardrailUnavailable("Guardrail region does not match its ARN.")
        region = arn_region
    if prefix == "ACCOR_REASONING" and region not in REASONING_REGIONS:
        raise GuardrailUnavailable("Automated Reasoning requires a supported Region.")
    return identifier, version, region


def _configs():
    required = os.getenv("ACCOR_GROUNDING_REQUIRED", "0")
    if required not in {"0", "1"}:
        raise GuardrailUnavailable("Invalid grounding requirement flag.")
    grounding = _configuration("ACCOR_GROUNDING")
    reasoning = _configuration("ACCOR_REASONING")
    if required == "1" and not grounding:
        raise GuardrailUnavailable("Mandatory grounding configuration is absent.")
    return grounding, reasoning, required == "1"


def configuration_status():
    """Report local configuration only, without disclosing ARNs or invoking AWS."""
    grounding, reasoning, required = _configs()
    return {"grounding_configured": grounding is not None, "grounding_required": required,
            "reasoning_configured": reasoning is not None, "reasoning_languages": ["en"]}


def _block(text, qualifier):
    return {"text": {"text": text, "qualifiers": [qualifier]}}


def _apply(configuration, content, stage):
    import boto3
    from botocore.config import Config
    from botocore.exceptions import BotoCoreError, ClientError

    identifier, version, region = configuration
    try:
        with operation("guardrail.check", {"accor.guardrail.source": "OUTPUT",
                                            "accor.guardrail.stage": stage}) as span:
            options = {"config": Config(connect_timeout=3, read_timeout=10,
                                        retries={"total_max_attempts": 1})}
            if region:
                options["region_name"] = region
            result = boto3.client("bedrock-runtime", **options).apply_guardrail(
                guardrailIdentifier=identifier, guardrailVersion=version,
                source="OUTPUT", content=content)
            action = result.get("action")
            if action not in {"NONE", "GUARDRAIL_INTERVENED"}:
                raise GuardrailUnavailable("Guardrail returned an unknown decision.")
            span.set_attribute("accor.guardrail.decision", action)
            return result
    except (BotoCoreError, ClientError):
        raise GuardrailUnavailable("Grounding or reasoning checks are unavailable.") from None


def _grounded(result):
    if result["action"] != "NONE":
        return False
    filters = [item for assessment in result.get("assessments", [])
               for item in assessment.get("contextualGroundingPolicy", {}).get("filters", [])]
    if not {"GROUNDING", "RELEVANCE"} <= {item.get("type") for item in filters}:
        raise GuardrailUnavailable("Expected grounding and relevance assessments were not returned.")
    for item in filters:
        score, threshold, action = item.get("score"), item.get("threshold"), item.get("action")
        if (type(score) not in (int, float) or type(threshold) not in (int, float)
                or not 0 <= score <= 1 or not 0 < threshold <= 1
                or action not in {"NONE", "BLOCKED"}):
            raise GuardrailUnavailable("A grounding assessment was invalid.")
        if action == "BLOCKED" or item.get("detected") or score < threshold:
            return False
    return True


def _reasoned(result):
    if result["action"] != "NONE":
        return False
    findings = [finding for assessment in result.get("assessments", [])
                for finding in assessment.get("automatedReasoningPolicy", {}).get("findings", [])]
    if not findings:
        raise GuardrailUnavailable("Expected Automated Reasoning findings were not returned.")
    for finding in findings:
        # An overall valid result does not prove untranslated claims. Explicitly
        # reject ambiguity, satisfiable-only, missing and untranslated claims.
        if set(finding) != {"valid"}:
            return False
        translation = finding["valid"].get("translation", {})
        if (not translation.get("claims") or translation.get("untranslatedPremises")
                or translation.get("untranslatedClaims")):
            return False
    return True


def allows_response(text, *, message, facts, language):
    """Check model-generated output; a refusal causes bounded regeneration.

    Both checks are disabled only when their configuration is entirely absent.
    A configured unavailable or malformed service raises instead of approving
    unvalidated generated text. AR is English-only; deterministic policy
    checks and contextual grounding continue for French responses.
    """
    grounding, reasoning, _ = _configs()
    if not grounding and not reasoning:
        return True
    source = trusted_source(facts)
    if grounding:
        # A follow-up such as "lyon" supplies a field of an ongoing enquiry.
        # Give the relevance check the same structured enquiry as the planner.
        enquiry = {key: value for key, value in (facts.get("context") or {}).items() if key in CONTEXT_FIELDS}
        query = message
        if previous := facts.get("previous_guest_query"):
            query = f"Previous guest request: {previous}\nLatest guest message: {message}"
            if enquiry:
                query += "\nCurrent enquiry: " + json.dumps(enquiry, ensure_ascii=False)
        elif enquiry:
            query = json.dumps({"guest_message": message, "current_enquiry": enquiry}, ensure_ascii=False)
        result = _apply(grounding, [
            _block(source, "grounding_source"),
            _block(query, "query"),
            _block(text, "guard_content"),
        ], "contextual_grounding")
        if not _grounded(result):
            return False
    # AWS Automated Reasoning currently supports English (US) only.
    if reasoning and language == "en":
        result = _apply(reasoning, [
            _block(source + "\nLatest guest request: " + message, "query"),
            _block(text, "guard_content"),
        ], "automated_reasoning")
        if not _reasoned(result):
            return False
    return True
