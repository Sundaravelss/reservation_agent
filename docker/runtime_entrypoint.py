"""Initialize AWS OTLP transport, without automatic content-capturing integrations."""
import os
from importlib.metadata import entry_points

# The app already emits sanitized spans. Preserve HTTP server tracing only.
os.environ["OTEL_PYTHON_DISABLED_INSTRUMENTATIONS"] = ",".join(
    entry.name for entry in entry_points(group="opentelemetry_instrumentor")
    if entry.name != "fastapi"
)
from opentelemetry.instrumentation.auto_instrumentation import run

# opentelemetry-instrument normally uses a package-generated executable whose
# shebang refers to the build machine; invoke its Python entry point instead.
import sys
sys.argv[1:] = ["python", "runtime.py"]
run()
