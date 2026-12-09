"""Publish the browser chat contract on a dedicated AgentCore runtime."""
import argparse
import hashlib
import json
import uuid
from pathlib import Path

import boto3
from botocore.config import Config

from release_runtime import endpoint, wait_ready


def verify(arn, qualifier):
    session = str(uuid.uuid4())
    runtime = boto3.client("bedrock-agentcore", config=Config(read_timeout=120))
    response = runtime.invoke_agent_runtime(agentRuntimeArn=arn, qualifier=qualifier,
        runtimeSessionId=session, contentType="application/json", accept="application/json",
        payload=json.dumps({"operation": "web_chat", "thread": session, "action": "status"}).encode())
    state = json.load(response["response"])
    if response["statusCode"] != 200 or state.get("engine") != "concierge" or state.get("messages") != []:
        raise RuntimeError(f"{qualifier} failed the fresh browser session check")


def publish(runtime_id, bucket):
    control = boto3.client("bedrock-agentcore-control")
    if not runtime_id.startswith("accor_meetings_chat-"):
        raise ValueError("Select the dedicated chat runtime.")
    live = endpoint(control, runtime_id, "DEFAULT")
    base = control.get_agent_runtime(agentRuntimeId=runtime_id, agentRuntimeVersion=live["liveVersion"])
    env = dict(base["environmentVariables"])
    if not env.get("ANTHROPIC_SECRET_ARN"):
        raise ValueError("The chat runtime requires the Anthropic Secrets Manager ARN.")
    env.update(ENGINE="concierge", ENABLE_CASE_SIMULATOR="0", ACCOR_LOCAL_DB="/tmp/accor-agentcore-chat.sqlite")
    artifact = Path("dist/runtime.zip")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    key = f"meetings-agent/chat/{digest}.zip"
    current = wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id)
    code = current["agentRuntimeArtifact"].get("codeConfiguration", {}).get("code", {}).get("s3", {})
    if code.get("bucket") == bucket and code.get("prefix") == key and current["environmentVariables"] == env:
        version = current["agentRuntimeVersion"]
    else:
        s3 = boto3.client("s3")
        if s3.get_bucket_versioning(Bucket=bucket).get("Status") != "Enabled":
            raise ValueError("The artifact bucket must use versioning.")
        with artifact.open("rb") as f:
            uploaded = s3.put_object(Bucket=bucket, Key=key, Body=f, ChecksumAlgorithm="SHA256")
        fields = control.meta.service_model.operation_model("UpdateAgentRuntime").input_shape.members
        config = {k: v for k, v in base.items() if k in fields}
        config["environmentVariables"] = env
        config["agentRuntimeArtifact"] = {"codeConfiguration": {
            "code": {"s3": {"bucket": bucket, "prefix": key, "versionId": uploaded["VersionId"]}},
            "runtime": "PYTHON_3_12", "entryPoint": ["runtime.py"]}}
        version = control.update_agent_runtime(**config)["agentRuntimeVersion"]
        print(f"Waiting for chat runtime version {version}", flush=True)
        wait_ready(control.get_agent_runtime, agentRuntimeId=runtime_id, agentRuntimeVersion=version)
    if endpoint(control, runtime_id, "DEFAULT")["liveVersion"] != version:
        raise RuntimeError("The chat endpoint did not switch to the new version.")
    verify(base["agentRuntimeArn"], "DEFAULT")
    print(f"Chat runtime version {version} verified.")



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime_id")
    parser.add_argument("artifact_bucket")
    args = parser.parse_args()
    publish(args.runtime_id, args.artifact_bucket)
