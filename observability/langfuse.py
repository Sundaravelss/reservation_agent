"""Install native dashboard widgets in the selected Langfuse project; export demo scores."""
import argparse
import base64
import json
import os
from pathlib import Path
from urllib.parse import urlparse
from uuid import NAMESPACE_URL, uuid5

import httpx
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace.export import SpanExportResult

TEMPLATE = Path(__file__).with_name("langfuse-dashboard.json")
API = "/api/public/unstable"
WIDGET_FIELDS = ("name", "description", "view", "metrics", "filters", "dimensions", "chartType", "chartConfig")


def connection():
    required = ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise SystemExit("Configuration Langfuse manquante : " + ", ".join(missing))
    base, public, secret = (os.environ[key] for key in required)
    url = urlparse(base)
    if (not url.hostname or url.username or url.password or url.query or url.fragment
            or url.path not in ("", "/") or
            (url.scheme != "https" and not (url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")))):
        raise ValueError("LANGFUSE_BASE_URL doit être l’origine HTTPS de votre instance ou localhost.")
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    return base.rstrip("/"), {"Authorization": f"Basic {token}"}


def list_items(client, resource):
    items = []
    page = 1
    while True:
        response = client.get(API + resource, params={"page": page, "limit": 50})
        response.raise_for_status()
        result = response.json()
        items.extend(result["data"])
        if page >= result["meta"]["totalPages"]:
            return items
        page += 1


def install(client, spec):
    """Reuse our matching widget definitions on retry and respect edits made in the UI."""
    existing = [d for d in list_items(client, "/dashboards") if d["name"] == spec["name"]]
    if len(existing) > 1:
        raise ValueError("Plusieurs dashboards portent ce titre. Vérifier le projet cible.")
    if existing:
        return existing[0]["id"], False
    widgets = list_items(client, "/dashboard-widgets")
    placements = []
    for tile in spec["widgets"]:
        config = {k: tile["widget"][k] for k in WIDGET_FIELDS}
        matches = [w for w in widgets if all(w.get(k) == v for k, v in config.items())]
        if matches:
            widget_id = matches[0]["id"]
        else:
            response = client.post(API + "/dashboard-widgets", json=config)
            response.raise_for_status()
            widget_id = response.json()["id"]
        placements.append({"type": "widget", "id": str(uuid5(NAMESPACE_URL, spec["name"] + config["name"])),
                           "widgetId": widget_id, "x": tile["x"], "y": tile["y"],
                           "width": tile["x_size"], "height": tile["y_size"]})
    response = client.post(API + "/dashboards", json={
        "name": spec["name"], "description": spec["description"],
        "filters": spec["filters"], "definition": {"widgets": placements}})
    response.raise_for_status()
    dashboard_id = response.json()["id"]
    saved = client.get(API + "/dashboards/" + dashboard_id)
    saved.raise_for_status()
    if {p["widgetId"] for p in saved.json()["definition"]["widgets"]} != {p["widgetId"] for p in placements}:
        raise RuntimeError("Les widgets enregistrés ne correspondent pas au dashboard demandé.")
    return dashboard_id, True


def scores_for(span):
    if span["name"] != "agent.request":
        return {}
    attrs = span["attributes"]
    if attrs.get("accor.workload") == "inventory_eval":
        return {"inventory_pass": int(attrs["accor.eval.passed"]),
                "routing_correct": int(attrs["accor.eval.route_correct"]),
                "commercial_handoff": int(attrs["accor.route"] == "commercial")}
    if attrs.get("accor.workload") != "review_fixture" or attrs.get("accor.review.partial"):
        return {}
    scores = {"trajectory_ok": int(attrs["accor.review.trajectory_ok"]),
              "policy_violation": int(attrs["accor.review.policy_violation"])}
    if reads := attrs["accor.review.memory_reads"]:
        scores["memory_accuracy"] = attrs["accor.review.memory_correct"] / reads
    return scores


def upload_capture(connection_info, finished_spans, records):
    base, headers = connection_info
    exporter = OTLPSpanExporter(endpoint=base + "/api/public/otel/v1/traces",
                               headers={**headers, "x-langfuse-ingestion-version": "4"})
    try:
        if exporter.export(finished_spans) != SpanExportResult.SUCCESS:
            raise RuntimeError("Langfuse n’a pas accepté les spans OTLP.")
    finally:
        exporter.shutdown()
    count = 0
    with httpx.Client(base_url=base, headers=headers, timeout=30) as client:
        for record in records:
            for name, value in scores_for(record).items():
                response = client.post("/api/public/scores", json={
                    "id": str(uuid5(NAMESPACE_URL, record["trace_id"] + name)),
                    "traceId": record["trace_id"], "observationId": record["span_id"],
                    "name": name, "dataType": "NUMERIC", "value": value,
                })
                response.raise_for_status()
                count += 1
    print(f"Langfuse a accepté {len(finished_spans)} spans et {count} scores synthétiques.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", required=True, help="Install into the project selected by the API key")
    parser.parse_args()
    base, headers = connection()
    with httpx.Client(base_url=base, headers=headers, timeout=30) as client:
        dashboard_id, created = install(client, json.loads(TEMPLATE.read_text()))
    print(f"Dashboard {'créé et relu' if created else 'déjà présent'} : {dashboard_id}")


if __name__ == "__main__":
    main()
