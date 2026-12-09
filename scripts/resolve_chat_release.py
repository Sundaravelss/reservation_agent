"""Resolve the existing legacy Lambda artifact from successful stack evidence."""
import json
import os
import re

import boto3
from botocore.exceptions import ClientError


def legacy_code(events, function):
    for event in events:
        if (event.get("LogicalResourceId") != "Proxy"
                or event.get("PhysicalResourceId") != function
                or event.get("ResourceStatus") not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "IMPORT_COMPLETE"}):
            continue
        # Never guess an older package if the latest successful event has no code.
        properties = json.loads(event.get("ResourceProperties") or "{}")
        code = properties.get("Code", {})
        bucket, key = code.get("S3Bucket"), code.get("S3Key")
        if isinstance(bucket, str) and isinstance(key, str) and bucket and key:
            return bucket, key
        break
    raise RuntimeError("Cannot verify the last successful ZIP artifact from stack events. Set the verified legacy bucket and key.")


def resolve(cfn, lambda_client, account, region, env):
    function = "accor-meetings-chat-web"
    stack_name = function
    result = {}
    try:
        lambda_client.get_function_url_config(FunctionName=function)
    except lambda_client.exceptions.ResourceNotFoundException:
        return result
    stack = cfn.describe_stacks(StackName=stack_name)["Stacks"][0]
    if stack["StackStatus"] not in {"CREATE_COMPLETE", "UPDATE_COMPLETE", "UPDATE_ROLLBACK_COMPLETE"}:
        raise RuntimeError("Wait until the existing stack is stable.")
    parameters = {item["ParameterKey"]: item["ParameterValue"] for item in stack.get("Parameters", [])}
    runtime = parameters.get("RuntimeArn", "")
    match = re.fullmatch(r"arn:aws:bedrock-agentcore:" + re.escape(region) + ":" + account + r":runtime/(accor_meetings_chat_image-[A-Za-z0-9]{10})", runtime)
    if not env.get("CHAT_RUNTIME_ID"):
        if not match:
            raise RuntimeError("Cannot verify the chat runtime from the existing stack.")
        result["CHAT_RUNTIME_ID"] = match[1]
    result["KEEP_LEGACY_WEB"] = "true"
    bucket, key = env.get("LEGACY_WEB_CODE_BUCKET"), env.get("LEGACY_WEB_CODE_KEY")
    if not bucket or not key:
        bucket, key = legacy_code(
            (event for page in cfn.get_paginator("describe_stack_events").paginate(StackName=stack_name)
             for event in page["StackEvents"]), function)
    if bucket != f"accor-meetings-artifacts-{account}-{region}" or not key.startswith("chat-web/"):
        raise RuntimeError("Legacy Lambda artifact is outside the authorized release bucket/prefix.")
    result.update(LEGACY_WEB_CODE_BUCKET=bucket, LEGACY_WEB_CODE_KEY=key)
    return result


def main():
    region = os.environ["AWS_REGION"]
    account = boto3.client("sts").get_caller_identity()["Account"]
    values = resolve(boto3.client("cloudformation"), boto3.client("lambda"), account, region, os.environ)
    with open(os.environ["GITHUB_ENV"], "a") as output:
        for name, value in values.items():
            if "\n" in value or "\r" in value:
                raise ValueError("Invalid release metadata")
            print(f"{name}={value}", file=output)
    print("Existing stack release metadata resolved; legacy URL retained." if values else "No legacy Lambda URL found.")


if __name__ == "__main__":
    main()
