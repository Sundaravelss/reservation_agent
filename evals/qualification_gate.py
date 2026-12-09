"""Paired prompt regression checks for the qualification graph, using synthetic data."""
import hashlib
import json
from pathlib import Path

from demo import agent

DATA = Path(__file__).resolve().parent
BASELINE_FILE = DATA / "qualification_baseline_v1.txt"
BASELINE_SHA256 = "d54693484ca222f70cd5e398882873300f486e7c4d1ca722eb5c21894c7fbb12"
CASE_FILE = DATA / "qualification_gate_v1.json"


def baseline_prompt():
    contents = BASELINE_FILE.read_bytes()
    if hashlib.sha256(contents).hexdigest() != BASELINE_SHA256:
        raise ValueError("Frozen baseline v1 has changed. Create a new reviewed baseline version.")
    return contents.decode().rstrip("\n")


def check_case(case, raw, result):
    fields = {*agent.FIELDS, "multi", "hors_sujet"}
    checks = {
        "schema": isinstance(raw, dict) and set(raw) == fields
        and all(isinstance(raw[k], str) for k in agent.FIELDS)
        and all(type(raw[k]) is bool for k in ("multi", "hors_sujet")),
        "route": result["route"] == case["route"],
        "draft": bool(result["draft"].strip()) and all(
            part.casefold() in result["draft"].casefold() for part in case.get("draft_contains", [])
        ),
    }
    for key in agent.FIELDS:
        value = raw.get(key)
        checks[f"source:{key}"] = isinstance(value, str) and (value == "" or value in case["message"])
    for key, expected in case["facts"].items():
        value = result["facts"][key]
        checks[f"fact:{key}"] = value in expected if isinstance(expected, list) else value is expected
    return checks


def evaluate(cases, prompts, extractor):
    rows = []
    for case in cases:
        for index in range(case["repeat"]):
            outputs = {}
            versions = ("baseline", "candidate") if len(rows) % 2 == 0 else ("candidate", "baseline")
            for version in versions:
                try:
                    raw = extractor(case["message"], prompts[version])
                    result = agent.build(lambda _: raw).invoke({"message": case["message"]})
                    checks = check_case(case, raw, result)
                    outputs[version] = {
                        "raw": raw, "route": result["route"], "draft": result["draft"],
                        "checks": {"valid_output": True, **checks},
                    }
                except (ValueError, KeyError, TypeError) as error:
                    outputs[version] = {
                        "error": type(error).__name__, "checks": {"valid_output": False},
                    }
            rows.append({"case": case["id"], "repeat": index + 1, **outputs})
    return rows


def verdict(rows):
    failures = []
    regressions = []
    totals = {"baseline": 0, "candidate": 0}
    for row in rows:
        for version in totals:
            totals[version] += int(all(row[version]["checks"].values()))
        for check, ok in row["candidate"]["checks"].items():
            if not ok:
                label = f"{row['case']}[{row['repeat']}]/{check}"
                failures.append(label)
                if row["baseline"]["checks"].get(check):
                    regressions.append(label)
    return {"passing_runs": totals, "paired_runs": len(rows),
            "candidate_failures": failures, "regressions": regressions,
            "passed": bool(rows) and not failures}


def load_cases():
    corpus = json.loads(CASE_FILE.read_text())
    cases = corpus["cases"]
    if corpus["version"] != 1 or len(cases) != 6 or sum(c["repeat"] for c in cases) != 8:
        raise ValueError("Unexpected qualification gate corpus or repetition count")
    return cases
