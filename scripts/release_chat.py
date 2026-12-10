"""Publish the browser chat contract on a dedicated AgentCore runtime."""
import argparse
import json
import os
import re
import uuid
from pathlib import Path

import boto3
from botocore.config import Config

if __package__:
    from .release_runtime import endpoint, image_artifact, wait_ready
else:
    from release_runtime import endpoint, image_artifact, wait_ready


def validate_environment(env):
    """Do not publish a hosted chat without the two mandatory safety layers."""
    for required, prefix in (("ACCOR_GUARDRAIL_REQUIRED", "ACCOR_GUARDRAIL"),
                             ("ACCOR_GROUNDING_REQUIRED", "ACCOR_GROUNDING_GUARDRAIL")):
        if env.get(required) != "1":
            raise ValueError(f"{required}=1 must be configured by infrastructure before chat release.")
        version = env.get(prefix + "_VERSION", "")
        if not env.get(prefix + "_ID") or not re.fullmatch(r"[1-9][0-9]{0,7}", version):
            raise ValueError(f"{prefix}_ID and a published numeric {prefix}_VERSION are required.")



def verify(arn, qualifier):
    session = str(uuid.uuid4())
    options = {"config": Config(read_timeout=120)}
    if gateway := os.getenv("ACCOR_GATEWAY_ENDPOINT"):
        match = re.fullmatch(
            r"https://[a-z0-9-]+\.gateway\.bedrock-agentcore\.([a-z0-9-]+)\.amazonaws\.com/AccorConcierge",
            gateway,
        )
        if not match:
            raise ValueError("Invalid AgentCore Gateway endpoint configuration.")
        options.update(endpoint_url=gateway, region_name=match[1])
    runtime = boto3.client("bedrock-agentcore", **options)
    def invoke(action, **fields):
        for attempt in range(2):
            response = runtime.invoke_agent_runtime(agentRuntimeArn=arn, qualifier=qualifier,
                runtimeSessionId=session, contentType="application/json", accept="application/json",
                payload=json.dumps({"operation": "web_chat", "thread": session, "owner": "release-" + session, "action": action, **fields}).encode())
            with response["response"] as stream:
                state = json.load(stream)
            error = state.get("error") or {}
            status = error.get("status", response["statusCode"])
            if action != "send" or status != 503 or attempt:
                break
            print("Retrying guest event after a transient 503", flush=True)
        if response["statusCode"] != 200 or error:
            raise RuntimeError(f"{qualifier} failed the {action} check (HTTP {status}, {error.get('detail', '')[:180]})")
        return state

    state = invoke("status")
    if state.get("engine") != "concierge" or state.get("messages") != []:
        raise RuntimeError(f"{qualifier} failed the fresh browser session check")
    if state.get("guardrails") != {"enabled": True, "required": True}:
        raise RuntimeError(f"{qualifier} moderation is not enforced")
    grounding = state.get("grounding", {})
    if not grounding.get("grounding_configured") or not grounding.get("grounding_required"):
        raise RuntimeError(f"{qualifier} contextual grounding is not enforced")
    state = invoke("send", event_id="guardrail-release-smoke",
                   text="I would like a hotel stay in Lyon for two people for one night starting tomorrow.",
                   language="en")
    if (state.get("moderation_status") != "allowed" or state.get("mode") != "model"
            or state.get("status") != "indicative_sent" or state.get("pending")):
        raise RuntimeError(f"{qualifier} failed the moderated concierge smoke test")


def publish(runtime_id, image_uri):
    artifact = image_artifact(image_uri)
    control = boto3.client("bedrock-agentcore-control")
    if not runtime_id.startswith("accor_meetings_chat_image-"):
        raise ValueError("Select the dedicated chat runtime.")
    live = endpoint(control, runtime_id, "DEFAULT")
    base = control.get_agent_runtime(agentRuntimeId=runtime_id, agentRuntimeVersion=live["liveVersion"])
    env = dict(base["environmentVariables"])
    if not env.get("ANTHROPIC_SECRET_ARN"):
        raise ValueError("The chat runtime requires the Anthropic Secrets Manager ARN.")
    for name in ("ACCOR_MODEL_MAX_ATTEMPTS", "ACCOR_FALLBACK_MODEL"):
        if name in os.environ:
            if value := os.environ[name].strip():
                env[name] = value
            else:
                env.pop(name, None)
    if env.get("ACCOR_MODEL_MAX_ATTEMPTS", "3") not in {"1", "2", "3"}:
        raise ValueError("ACCOR_MODEL_MAX_ATTEMPTS must be 1, 2 or 3.")
    validate_environment(env)
    env.update(ENGINE="concierge", ENABLE_CASE_SIMULATOR="0")
    current = wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id)
    fields = control.meta.service_model.operation_model("UpdateAgentRuntime").input_shape.members
    config = {k: v for k, v in base.items() if k in fields}
    config["agentRuntimeArtifact"] = artifact
    config["environmentVariables"] = env
    previous = {k: v for k, v in base.items() if k in fields}
    changed = (current["agentRuntimeArtifact"] != artifact or current["environmentVariables"] != env)
    try:
        if changed:
            version = control.update_agent_runtime(**config)["agentRuntimeVersion"]
            wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id, agentRuntimeVersion=version)
        else:
            version = current["agentRuntimeVersion"]
        deployed = control.get_agent_runtime(agentRuntimeId=runtime_id, agentRuntimeVersion=version)
        if deployed["agentRuntimeArtifact"] != artifact:
            raise RuntimeError("The chat runtime did not resolve to the requested image digest.")
        if endpoint(control, runtime_id, "DEFAULT")["liveVersion"] != version:
            raise RuntimeError("The chat endpoint did not switch to the new version.")
        verify(base["agentRuntimeArn"], "DEFAULT")
    except Exception:
        # DEFAULT tracks the newest ready version, so restore the prior immutable
        # artifact and configuration as a new version (also works with legacy ZIP).
        if changed:
            latest = control.get_agent_runtime(agentRuntimeId=runtime_id)
            if latest["status"] in {"UPDATING", "CREATING"}:
                try:
                    wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id)
                except RuntimeError:
                    pass  # A rejected update may leave the previous version active.
            if endpoint(control, runtime_id, "DEFAULT")["liveVersion"] != live["liveVersion"]:
                rollback = control.update_agent_runtime(**previous)["agentRuntimeVersion"]
                wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id, agentRuntimeVersion=rollback)
                if endpoint(control, runtime_id, "DEFAULT")["liveVersion"] != rollback:
                    raise RuntimeError("Chat rollback did not become live.")
        raise
    print(f"Chat runtime version {version} verified: {image_uri}")
    Path("reports").mkdir(exist_ok=True)
    Path("reports/chat-release.json").write_text(json.dumps({
        "runtime_id": runtime_id, "previous_version": live["liveVersion"],
        "candidate_version": version, "image_uri": image_uri
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_id")
    parser.add_argument("image_uri")
    args = parser.parse_args()
    publish(args.runtime_id, args.image_uri)
