"""Measure the local graph and retain an independently inspectable directory per run."""
import argparse
import csv
from datetime import datetime, timezone
import json
from math import ceil
from pathlib import Path
from statistics import mean

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.trace import format_span_id, format_trace_id

from evals.run_inventory import run
from meetings_agent.reviewer import build_reviewer
from meetings_agent.telemetry import operation

CATALOG = Path(__file__).with_name("metrics_catalog.csv")


class JsonlExporter(SpanExporter):
    def __init__(self, stream):
        self.stream = stream

    def export(self, spans):
        for s in spans:
            record = {"trace_id": format_trace_id(s.context.trace_id), "span_id": format_span_id(s.context.span_id),
                      "parent_id": format_span_id(s.parent.span_id) if s.parent else None,
                      "name": s.name, "start_ns": s.start_time, "end_ns": s.end_time,
                      "status": s.status.status_code.name, "attributes": dict(s.attributes or {})}
            self.stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        self.stream.flush()
        return SpanExportResult.SUCCESS


def audit_fixtures():
    graph = build_reviewer()
    cases = Path(__file__).resolve().parents[1] / "evals/review_cases.json"
    for case in json.loads(cases.read_text()):
        with operation("agent.request", {"accor.workload": "review_fixture", "accor.case.id": case["id"]}) as span:
            with operation("review.audit"):
                reviewed = graph.invoke({"trace": case})
            findings = reviewed["findings"]
            kinds = {item["kind"] for item in findings}
            span.set_attribute("accor.review.findings", len(findings))
            if "incomplete" in kinds:
                span.set_attribute("accor.review.partial", True)
                continue
            span.set_attribute("accor.eval.passed", not findings)
            span.set_attribute("accor.review.trajectory_ok", not kinds.intersection({
                "memory_before_reply", "lookup_order_or_arguments", "missing_handoff", "send_authority",
                "duplicate_send", "memory_access"}))
            span.set_attribute("accor.review.policy_violation", bool(kinds.intersection({
                "handoff", "missing_handoff", "send_authority", "duplicate_send", "memory_access", "memory_scope"})))
            span.set_attribute("accor.review.instructions_ok", not kinds.intersection({"language", "handoff", "ungrounded_reply"}))
            memory_ids = {s["id"] for s in case["spans"] if s["op"] == "memory"}
            bad_reads = {f["evidence"] for f in findings if f["kind"] in {"memory_access", "memory_scope", "memory_relevance"}}
            span.set_attribute("accor.review.memory_reads", len(memory_ids))
            span.set_attribute("accor.review.memory_correct", len(memory_ids - bad_reads))


def metric_snapshot(spans, cohort):
    """Snapshot of one measured cohort. Unknown values stay absent."""
    roots = [s for s in spans if s["name"] == "agent.request" and s["attributes"].get("accor.workload") == cohort]
    if not roots:
        return {}
    ids = {s["trace_id"] for s in roots}
    children = [s for s in spans if s["trace_id"] in ids and s["name"] != "agent.request"]
    tools = [s for s in children if s["name"] == "inventory.search"]
    durations = [(s["end_ns"] - s["start_ns"]) / 1e6 for s in roots]
    durations.sort()
    measured = {f"latency_p{p}": (durations[ceil(len(roots) * p / 100) - 1], len(roots)) for p in (50, 90, 95, 99)}
    measured["end_to_end_latency"] = (mean(durations), len(roots))
    measured["steps_per_execution"] = (len(children) / len(roots), len(roots))
    measured["llm_calls_per_trace"] = (
        sum(s["attributes"].get("gen_ai.operation.name") == "chat" or s["name"] == "bedrock.converse"
            for s in children) / len(roots), len(roots))
    window = (max(s["end_ns"] for s in roots) - min(s["start_ns"] for s in roots)) / 1e9
    if window > 0:
        measured["throughput"] = (len(roots) / window, len(roots))
    for name, group in (("error_rate", roots), ("tool_failure_rate", tools)):
        terminal = [s["status"] for s in group if s["status"] in {"OK", "ERROR"}]
        if terminal:
            measured[name] = (100 * terminal.count("ERROR") / len(terminal), len(terminal))
    if tools:
        measured["tool_latency"] = (mean((s["end_ns"] - s["start_ns"]) / 1e6 for s in tools), len(tools))
    score_attrs = {
        "routing_accuracy": "accor.eval.route_correct", "trajectory_accuracy": "accor.review.trajectory_ok",
        "policy_violation_rate": "accor.review.policy_violation", "instruction_adherence": "accor.review.instructions_ok",
    }
    if cohort == "inventory_eval":
        score_attrs["correctness"] = "accor.eval.passed"
    for name, attr in score_attrs.items():
        scores = [s["attributes"][attr] for s in roots if isinstance(s["attributes"].get(attr), bool)]
        if scores:
            measured[name] = (100 * sum(scores) / len(scores), len(scores))
    reads = sum(s["attributes"].get("accor.review.memory_reads", 0) for s in roots)
    if reads:
        correct = sum(s["attributes"].get("accor.review.memory_correct", 0) for s in roots)
        measured["memory_retrieval_accuracy"] = (100 * correct / reads, reads)
    return measured


def write_metrics(spans, output):
    cohorts = sorted({s["attributes"]["accor.workload"] for s in spans if s["name"] == "agent.request"})
    with CATALOG.open(encoding="utf-8") as src, output.open("w", newline="", encoding="utf-8") as dest:
        rows = csv.DictReader(src)
        writer = csv.DictWriter(dest, fieldnames=[*rows.fieldnames, "cohort", "value", "sample_count"])
        writer.writeheader()
        catalog = list(rows)
        for cohort in cohorts:
            values = metric_snapshot(spans, cohort)
            for row in catalog:
                value, count = values.get(row["metric_id"], (None, None))
                writer.writerow({**row, "cohort": cohort, "value": round(value, 6) if value is not None else "",
                                 "sample_count": count})



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="New output directory, preserved after the run")
    parser.add_argument("--langfuse", action="store_true", help="Export these synthetic demo traces and scores to the selected Langfuse project")
    args = parser.parse_args()
    if args.langfuse:
        from observability.langfuse import connection, upload_capture
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        destination = connection()
        buffer = InMemorySpanExporter()
    output = args.out or Path("reports/observability") / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output.mkdir(parents=True, exist_ok=False)
    raw = output / "spans.jsonl"
    with raw.open("w", encoding="utf-8") as stream:
        provider = TracerProvider(resource=Resource.create({"service.name": "meetings-inventory-demo"}),
                                  shutdown_on_exit=False)
        provider.add_span_processor(SimpleSpanProcessor(JsonlExporter(stream)))
        if args.langfuse:
            provider.add_span_processor(SimpleSpanProcessor(buffer))
        trace.set_tracer_provider(provider)
        try:
            result = run()
            audit_fixtures()
        finally:
            provider.shutdown()
            spans = [json.loads(line) for line in raw.read_text(encoding="utf-8").splitlines()]
            write_metrics(spans, output / "metrics.csv")
    if args.langfuse:
        upload_capture(destination, buffer.get_finished_spans(), spans)
    print(output.resolve())
    return result


if __name__ == "__main__":
    raise SystemExit(main())
