"""Promotion gate. An explicit run makes 16 paid calls to the selected inference provider."""
import hashlib
import json
import os
from pathlib import Path

import boto3

from demo import agent
from evals.qualification_gate import CASE_FILE, baseline_prompt, evaluate, load_cases, verdict
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL


def test_paired_live_qualification_gate(tmp_path):
    engine = os.environ.get("ENGINE") or "bedrock"
    assert engine in {"bedrock", "anthropic"}, "Select ENGINE=bedrock or ENGINE=anthropic."
    region = None
    if engine == "bedrock":
        model = os.environ.get("BEDROCK_MODEL_ID")
        region = boto3.Session().region_name
        assert region, "Configure an AWS region for Bedrock."
        extractor = agent.bedrock
    else:
        model = DEFAULT_ANTHROPIC_MODEL
        extractor = agent.anthropic
    assert model, f"Configure the deployment model identifier for {engine}."
    prompts = {"baseline": baseline_prompt(), "candidate": agent.PROMPT}
    rows = evaluate(load_cases(), prompts, extractor)
    summary = verdict(rows)
    report = {
        "provider": engine, "model_id": model, "bedrock_region": region,
        "prompts_sha256": {k: hashlib.sha256(p.encode()).hexdigest() for k, p in prompts.items()},
        "corpus_sha256": hashlib.sha256(CASE_FILE.read_bytes()).hexdigest(),
        **summary, "results": rows,
    }
    path = Path(os.environ.get("ACCOR_LIVE_REPORT") or tmp_path / "qualification-live.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(f"{engine} qualification report: {path}\n{json.dumps(summary, ensure_ascii=False)}")
    assert summary["passed"], summary
