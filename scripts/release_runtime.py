"""Release the private Python 3.12 ARM64 demo; see the workflow configuration."""
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path

import boto3
from botocore.config import Config
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL

if __package__:
    from .smoke_flow import smoke_flow
else:
    from smoke_flow import smoke_flow


def image_artifact(uri):
    """Accept only private ECR release digests, never a mutable image tag."""
    if not re.fullmatch(r"[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/accor-meetings-runtime@sha256:[a-f0-9]{64}", uri):
        raise ValueError("Select an immutable ECR runtime image digest.")
    return {"containerConfiguration": {"containerUri": uri}}


def wait_ready(get, **params):
    for _ in range(120):
        result = get(**params)
        status = result["status"]
        if status == "READY":
            return result
        if status not in {"CREATING", "UPDATING"}:
            raise RuntimeError(f"{get.__name__} returned status {status}")
        time.sleep(5)
    raise TimeoutError(f"{get.__name__} did not become ready in ten minutes")


def endpoint(control, runtime_id, name):
    return wait_ready(control.get_agent_runtime_endpoint, agentRuntimeId=runtime_id, endpointName=name)


def move(control, runtime_id, name, version):
    control.update_agent_runtime_endpoint(agentRuntimeId=runtime_id, endpointName=name, agentRuntimeVersion=version)
    if endpoint(control, runtime_id, name)["liveVersion"] != version:
        raise RuntimeError(f"{name} did not switch to {version}")


def model_environment():
    engine = os.environ.get("ENGINE") or "bedrock"
    if engine == "bedrock":
        required = ("BEDROCK_MODEL_ID",)
    elif engine == "anthropic":
        required = ("ANTHROPIC_SECRET_ARN",)
    else:
        raise ValueError("Select ENGINE=bedrock or ENGINE=anthropic for deployment")
    for key in required:
        if not os.getenv(key, "").strip():
            raise ValueError(f"{key} is required for {engine} deployment")
    config = {"ENGINE": engine, **{key: os.environ[key] for key in required}}
    if engine == "anthropic" and os.getenv("ANTHROPIC_WORKSPACE_ID"):
        config["ANTHROPIC_WORKSPACE_ID"] = os.environ["ANTHROPIC_WORKSPACE_ID"]
    return config


def smoke(arn, name, expected_engine=None):
    message = "Bonjour, nous organisons un séminaire à Lyon pour 25 personnes le 12 mars 2027."
    runtime = boto3.client("bedrock-agentcore", config=Config(read_timeout=120))
    response = runtime.invoke_agent_runtime(
        agentRuntimeArn=arn, qualifier=name, runtimeSessionId=str(uuid.uuid4()),
        contentType="application/json", accept="application/json",
        payload=json.dumps({"message": message}).encode(),
    )
    result = json.load(response["response"])
    if (response["statusCode"] != 200 or result.get("route") != "hôtel"
            or result.get("engine") not in {"bedrock", "anthropic"}
            or (expected_engine is not None and result["engine"] != expected_engine)):
        raise RuntimeError(f"{name} failed the live qualification smoke test")
    facts = result["facts"]
    if "Lyon" not in facts["ville"] or "25" not in facts["effectif"] or "12 mars" not in facts["date"]:
        raise RuntimeError(f"{name} failed the grounding smoke test")


def smoke_case(arn, name):
    """Keep the same AgentCore session across the synthetic commercial interruption."""
    runtime = boto3.client("bedrock-agentcore", config=Config(read_timeout=120))
    session = str(uuid.uuid4())

    def turn(action, **args):
        body = {"operation": "demo_case", "thread": f"release-{session}", "action": action, **args}
        response = runtime.invoke_agent_runtime(
            agentRuntimeArn=arn, qualifier=name, runtimeSessionId=session,
            contentType="application/json", accept="application/json", payload=json.dumps(body).encode())
        if response["statusCode"] != 200:
            raise RuntimeError(f"{name} synthetic case failed during {action}")
        return json.load(response["response"])

    held = turn("send", event_id="mail-1", text="Séminaire à Lyon. Pouvez-vous accorder une remise ?")
    if not held["pending"] or held["mailbox"]:
        raise RuntimeError(f"{name} sent a commercial reply before approval")
    approved = turn("approve", revision=held["revision"])
    repeated = turn("approve", revision=held["revision"])
    if approved["status"] != "approved" or len(approved["mailbox"]) != 1 or repeated["mailbox"] != approved["mailbox"]:
        raise RuntimeError(f"{name} failed the commercial resumption or double-click check")


def stage(control, runtime_id):
    model_config = model_environment()
    simulator = os.getenv("ENABLE_CASE_SIMULATOR") or "0"
    if simulator not in {"0", "1"}:
        raise ValueError("ENABLE_CASE_SIMULATOR must be 0 or 1")
    live = endpoint(control, runtime_id, "LIVE")
    endpoint(control, runtime_id, "STAGING")  # Fail before uploading if provisioning is incomplete.
    current = wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id)
    if current.get("authorizerConfiguration") or current.get("protocolConfiguration", {}).get("serverProtocol", "HTTP") != "HTTP":
        raise ValueError("This release requires the dedicated IAM-authenticated HTTP demo runtime")

    image_uri = os.environ["RUNTIME_IMAGE_URI"]
    artifact = image_artifact(image_uri)
    inputs = control.meta.service_model.operation_model("UpdateAgentRuntime").input_shape.members
    config = {k: current[k] for k in inputs if k in current}
    config["agentRuntimeArtifact"] = artifact
    # Strip legacy model overrides when replacing the previous runtime environment.
    managed = {"ENGINE", "BEDROCK_MODEL_ID", "ANTHROPIC_MODEL", "ANTHROPIC_API_KEY",
               "ANTHROPIC_SECRET_ARN", "ANTHROPIC_WORKSPACE_ID"}
    config["environmentVariables"] = {
        **{k: v for k, v in current.get("environmentVariables", {}).items() if k not in managed},
        **model_config, "ENABLE_CASE_SIMULATOR": simulator,
        "AGENT_OBSERVABILITY_ENABLED": "true", "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT": "true",
    }
    if "LANGFUSE_SECRET_ARN" in os.environ:
        config["environmentVariables"].pop("ACCOR_LANGFUSE_SECRET_ARN", None)
        if os.environ["LANGFUSE_SECRET_ARN"]:
            config["environmentVariables"]["ACCOR_LANGFUSE_SECRET_ARN"] = os.environ["LANGFUSE_SECRET_ARN"]
    changed = control.update_agent_runtime(**config)
    candidate = changed["agentRuntimeVersion"]
    ready = wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id, agentRuntimeVersion=candidate)
    if ready["agentRuntimeArtifact"] != artifact:
        raise RuntimeError("The staged runtime did not resolve to the requested image digest.")
    move(control, runtime_id, "STAGING", candidate)
    smoke(changed["agentRuntimeArn"], "STAGING", model_config["ENGINE"])
    if simulator == "1":
        smoke_case(changed["agentRuntimeArn"], "STAGING")
    evidence = {"arn": changed["agentRuntimeArn"], "candidate": candidate, "previous": live["liveVersion"],
                "image_uri": image_uri, "sha256": image_uri.rsplit("@sha256:", 1)[1],
                "git_sha": os.environ["GITHUB_SHA"], "engine": model_config["ENGINE"], "case_simulator": simulator,
                "model": DEFAULT_ANTHROPIC_MODEL if model_config["ENGINE"] == "anthropic" else model_config["BEDROCK_MODEL_ID"]}
    Path("reports/candidate.json").write_text(json.dumps(evidence, indent=2))
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        for field in ("arn", "candidate", "previous", "engine"):
            print(f"{field}={evidence[field]}", file=out)


def promote(control, runtime_id):
    candidate, previous = os.environ["CANDIDATE_VERSION"], os.environ["PREVIOUS_VERSION"]
    staging = endpoint(control, runtime_id, "STAGING")
    arn = os.environ["CANDIDATE_ARN"]
    if staging["agentRuntimeArn"] != arn or staging["liveVersion"] != candidate:
        raise ValueError("The staging candidate changed; start a fresh release")
    if endpoint(control, runtime_id, "LIVE")["liveVersion"] != previous:
        raise ValueError("The live endpoint changed; start a fresh release")
    try:
        move(control, runtime_id, "LIVE", candidate)
        engine = os.getenv("CANDIDATE_ENGINE") or "bedrock"
        smoke(arn, "LIVE", engine)
        if os.getenv("FLOW_ARN"):
            smoke_flow(os.environ["FLOW_ARN"], engine)
    except Exception:
        # A failed request can still have moved the endpoint. Recover the exact prior version.
        current = control.get_agent_runtime_endpoint(agentRuntimeId=runtime_id, endpointName="LIVE")
        if candidate in (current.get("targetVersion"), current.get("liveVersion")):
            if current["status"] in {"UPDATING", "CREATING"}:
                current = endpoint(control, runtime_id, "LIVE")
            move(control, runtime_id, "LIVE", previous)
            smoke(arn, "LIVE")
        raise
    print(f"LIVE verified at {candidate}; previous LIVE version was {previous}.")


if __name__ == "__main__":
    commands = {"stage": stage, "promote": promote}
    commands[sys.argv[1]](boto3.client("bedrock-agentcore-control"), os.environ["AGENTCORE_RUNTIME_ID"])
