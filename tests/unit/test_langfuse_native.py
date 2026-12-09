"""Contract checks for the native dashboard and synthetic OTLP upload."""
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

from observability.langfuse import install, TEMPLATE


def test_native_dashboard_is_created_once():
    spec = json.loads(TEMPLATE.read_text())
    widgets = []
    boards = []

    def endpoint(request):
        path = request.url.path.removeprefix("/api/public/unstable/")
        if request.method == "GET" and path in ("dashboard-widgets", "dashboards"):
            data = widgets if path == "dashboard-widgets" else boards
            return httpx.Response(200, json={"data": data, "meta": {"totalPages": 1}})
        if request.method == "GET" and path == "dashboards/d1":
            return httpx.Response(200, json=boards[0])
        body = json.loads(request.content)
        if path == "dashboard-widgets":
            body["id"] = f"w{len(widgets)}"
            widgets.append(body)
        else:
            assert path == "dashboards"
            body["id"] = "d1"
            boards.append(body)
        return httpx.Response(201, json=body)

    with httpx.Client(base_url="https://project.invalid", transport=httpx.MockTransport(endpoint)) as client:
        assert install(client, spec) == ("d1", True)
        assert install(client, spec) == ("d1", False)
    assert len(boards) == 1
    assert len(widgets) == len(spec["widgets"])
    assert {i["widgetId"] for i in boards[0]["definition"]["widgets"]} == {w["id"] for w in widgets}


def test_native_capture_posts_spans_and_linked_scores(tmp_path):
    spans, scores = [], []

    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self):
            assert self.headers["Authorization"].startswith("Basic ")
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if self.path == "/api/public/otel/v1/traces":
                req = ExportTraceServiceRequest.FromString(body)
                for resource in req.resource_spans:
                    for scope in resource.scope_spans:
                        spans.extend(scope.spans)
                payload = b""
            else:
                assert self.path == "/api/public/scores"
                scores.append(json.loads(body))
                payload = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            subprocess.run([sys.executable, "-m", "observability.capture", "--out", str(tmp_path / "run"), "--langfuse"],
                           env={**os.environ, "LANGFUSE_BASE_URL": f"http://127.0.0.1:{server.server_port}",
                                "LANGFUSE_PUBLIC_KEY": "fixture-pk", "LANGFUSE_SECRET_KEY": "fixture-sk"},
                           check=True, timeout=30)
        finally:
            server.shutdown()
    assert len(spans) == 44
    assert len(scores) == 44
    roots = {(s.trace_id.hex(), s.span_id.hex()) for s in spans if s.name == "agent.request"}
    workloads = {a.value.string_value for s in spans if s.name == "agent.request"
                 for a in s.attributes if a.key == "langfuse.observation.metadata.workload"}
    assert workloads == {"inventory_eval", "review_fixture"}
    assert all((s["traceId"], s["observationId"]) in roots for s in scores)
    assert len({s["id"] for s in scores}) == len(scores)
    assert {s["name"] for s in scores} == {"inventory_pass", "routing_correct", "commercial_handoff",
                                            "trajectory_ok", "policy_violation", "memory_accuracy"}
