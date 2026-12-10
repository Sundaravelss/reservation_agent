"""Start the loopback chat and export live spans when the demo project is configured."""
from pathlib import Path
import os
import shlex

import uvicorn

from meetings_agent.telemetry import configure_runtime_export


def main():
    langfuse_keys = {"LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"}
    chat_keys = {"ENGINE", "ANTHROPIC_API_KEY", "ANTHROPIC_SECRET_ARN", "ANTHROPIC_WORKSPACE_ID",
                 "ACCOR_MODEL_MAX_ATTEMPTS", "ACCOR_FALLBACK_MODEL", "AWS_DEFAULT_REGION", "AWS_PROFILE"}
    path = Path(".env")
    if path.is_file():
        for line in path.read_text().splitlines():
            name, _, value = line.removeprefix("export ").partition("=")
            name = name.strip()
            if name in langfuse_keys | chat_keys and name not in os.environ:
                parts = shlex.split(value, comments=True)
                if len(parts) == 1:
                    os.environ[name] = parts[0]
    configured = os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_SECRET_ARN")
    engine = os.environ.setdefault("ENGINE", "concierge" if configured else "simulation")
    if engine not in {"concierge", "simulation", "anthropic", "bedrock"}:
        raise SystemExit("Select a supported ENGINE: concierge, simulation, anthropic or bedrock.")
    print(f"Starting the meetings chat with ENGINE={engine}.", flush=True)
    if engine != "simulation" and all(os.getenv(key) for key in langfuse_keys):
        from observability.langfuse import connection
        base, headers = connection()
        configure_runtime_export(endpoint=base + "/api/public/otel/v1/traces",
                                 headers={**headers, "x-langfuse-ingestion-version": "4"})
    uvicorn.run("demo.local_api:app", host="127.0.0.1", port=int(os.getenv("PORT", "8095")))


if __name__ == "__main__":
    main()
