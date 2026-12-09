"""Verify the deployed Express workflow using a synthetic qualification request."""
import json
import os
import sys

import boto3
from botocore.config import Config


def smoke_flow(arn, engine):
    client = boto3.client("stepfunctions", config=Config(
        read_timeout=180, retries={"total_max_attempts": 1}))
    response = client.start_sync_execution(
        stateMachineArn=arn,
        input=json.dumps({"message": "Séminaire à Lyon pour 25 personnes le 12 mars 2027."}),
    )
    if response["status"] != "SUCCEEDED":
        raise RuntimeError(f"Express smoke failed: {response['status']} ({response.get('error', 'unknown')})")
    result = json.loads(response["output"])
    facts = result.get("facts", {})
    if (result.get("engine") != engine or result.get("route") != "hôtel"
            or "Lyon" not in facts.get("ville", "") or "25" not in facts.get("effectif", "")
            or "12 mars" not in facts.get("date", "")):
        raise RuntimeError("Express smoke failed the qualification contract")
    print(f"Verified Express qualification through Lambda and LIVE ({engine}).")


if __name__ == "__main__":
    smoke_flow(sys.argv[1], os.environ.get("ENGINE") or "bedrock")
