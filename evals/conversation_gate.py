"""State-based concierge acceptance gate; live inference is explicitly opt-in."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from demo.local_flow import run
from demo.concierge_planner import PLAN_PROMPT, WRITE_PROMPT, PLAN_SCHEMA, REPLY_SCHEMA
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL

CASE_FILE = Path(__file__).with_name("conversation_cases.json")
MISSING = object()


def field(state, path):
    for key in path.split("."):
        if isinstance(state, dict) and key in state:
            state = state[key]
        elif isinstance(state, list) and key.isdigit() and int(key) < len(state):
            state = state[int(key)]
        else:
            return MISSING
    return state


def repeats_known_date(text, facts, *, message=""):
    ctx = facts.get("context") or facts
    if not ctx.get("date") and not re.search(r"\b(?:memory|remember|mémoire|souviens|souvenez)\b", message, re.I):
        return False
    return bool(re.search(
        r"\b(?:what|which|quels?|quelles?)\s+(?:event |arrival |check.in |les? )?dates?\b|"
        r"\b(?:provide|specify|confirm|share|préciser|indiquer|donner|confirmer)\s+(?:your|the|vos|les|la)\s+dates?\b|"
        r"\b(?:when (?:would|will|is)|à quelle date)\b",
        text, re.I))


def failures(turn, state, *, live=False):
    errors = []
    for path, expected in turn.get("expect", {}).items():
        if field(state, path) != expected:
            errors.append(f"unexpected {path}")
    for path in turn.get("absent", []):
        if field(state, path) is not MISSING:
            errors.append(f"unexpected presence of {path}")
    offers = state.get("offers", [])
    if len(offers) < turn.get("min_offers", 0) or len(offers) > turn.get("max_offers", float("inf")):
        errors.append("offer count")
    for item in turn.get("draft_contains", []):
        if item not in state.get("draft", ""):
            errors.append("missing expected draft evidence")
    context = state.get("concierge_context") or state.get("facts", {})
    if context.get("asked") in turn.get("not_asked", []):
        errors.append("asked for a known field")
    if "date" in turn.get("not_asked", []) and repeats_known_date(state.get("draft", ""), {"context": context}):
        errors.append("repeated date question")
    if live and state.get("mode") != "model":
        errors.append("provider fallback")
    return errors


def model_metrics(spans):
    calls = [span for span in spans if span.name in {"anthropic.messages", "bedrock.converse"}]
    def total(attribute):
        values = [span.attributes.get(attribute) for span in calls]
        return sum(values) if values and all(type(v) is int for v in values) else None
    return {"model_calls": len(calls),
            "model_latency_s": round(sum(span.end_time - span.start_time for span in calls) / 1e9, 3),
            "request_bytes": total("accor.request.payload_bytes"),
            "input_tokens": total("gen_ai.usage.input_tokens"),
            "output_tokens": total("gen_ai.usage.output_tokens")}


def evaluate(case, clock, *, live=False, exporter=None):
    rows = []
    with TemporaryDirectory() as directory:
        db = Path(directory) / "conversation.sqlite"
        for number, turn in enumerate(case["turns"], 1):
            if exporter is not None:
                exporter.clear()
            started = perf_counter()
            try:
                state = run(db, case["id"], "send", event_id=str(number),
                            text=turn["message"], now=clock, include_messages=True)
                errors = failures(turn, state, live=live)
            except Exception as error:
                # Reports contain no raw prompts, tool arguments or provider error bodies.
                errors = ["execution error: " + type(error).__name__]
            rows.append({"case": case["id"], "turn": number, "passed": not errors,
                         "failures": errors, "latency_s": round(perf_counter() - started, 3),
                         **(model_metrics(exporter.get_finished_spans()) if exporter is not None else {})})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use configured Claude API; incurs inference charges.")
    parser.add_argument("--case", action="append", help="Only evaluate named cases.")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    os.environ["ENGINE"] = "concierge" if args.live else "simulation"
    corpus = json.loads(CASE_FILE.read_text())
    cases = [case for case in corpus["cases"] if (args.live or not case.get("model_only"))
             and (not args.case or case["id"] in args.case)]
    if not cases:
        parser.error("No matching cases.")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    from meetings_agent import telemetry
    provider = TracerProvider(shutdown_on_exit=False)
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    telemetry.tracer = provider.get_tracer("conversation_gate")
    try:
        rows = [dict(row, repetition=iteration + 1) for iteration in range(args.repeat)
                for case in cases for row in evaluate(case, datetime.fromisoformat(corpus["clock"]),
                                                       live=args.live, exporter=exporter)]
    finally:
        provider.shutdown()
    report = {"engine": os.environ["ENGINE"], "cases": len(cases), "turns": len(rows),
              "corpus_sha256": sha256(CASE_FILE.read_bytes()).hexdigest(),
              "model_id": DEFAULT_ANTHROPIC_MODEL if args.live else None,
              "prompt_schema_sha256": (sha256((PLAN_PROMPT + WRITE_PROMPT +
                  json.dumps([PLAN_SCHEMA, REPLY_SCHEMA], sort_keys=True)).encode()).hexdigest() if args.live else None),
              "failed": sum(not row["passed"] for row in rows), "results": rows}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))
    return int(bool(report["failed"]))


if __name__ == "__main__":
    raise SystemExit(main())
