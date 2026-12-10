#!/usr/bin/env bash
# Package the project-root AgentCore direct-code runtime for Python 3.12 ARM64.
set -euo pipefail
build="$(mktemp -d)"
trap 'rm -rf -- "$build"' EXIT
uv export --locked --no-dev --no-emit-project --extra runtime --output-file "$build/requirements.txt" >/dev/null
uv pip install --target "$build/package" --python-version 3.12 \
  --python-platform aarch64-manylinux_2_28 --only-binary=:all: --require-hashes \
  -r "$build/requirements.txt"
mkdir -p "$build/package/meetings_agent/data" "$build/package/demo"
cp src/meetings_agent/*.py "$build/package/meetings_agent/"
cp src/meetings_agent/data/*.json "$build/package/meetings_agent/data/"
cp demo/simulation_turn.py demo/semantic_turn.py demo/concierge_planner.py demo/concierge_tools.py demo/chat_actions.py demo/concierge_model.py demo/agent.py demo/local_graph.py demo/local_flow.py "$build/package/demo/"
cp demo/agent.py demo/runtime.py "$build/package/"
mkdir -p dist
python3 - "$build/package" <<'PY'
from pathlib import Path
import sys
import zipfile

root = Path(sys.argv[1])
with zipfile.ZipFile("dist/runtime.zip", "w", zipfile.ZIP_DEFLATED) as bundle:
    for path in sorted(root.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            if ".so" in path.suffixes:
                with path.open("rb") as binary:
                    header = binary.read(20)
                if header[:6] != b"\x7fELF\x02\x01" or int.from_bytes(header[18:20], "little") != 183:
                    raise ValueError(f"{path.name} is not a 64-bit ARM Linux library")
            bundle.write(path, path.relative_to(root))
    required = {
        "runtime.py", "agent.py", "demo/agent.py", "demo/local_flow.py", "demo/local_graph.py",
        "demo/simulation_turn.py", "demo/semantic_turn.py", "demo/concierge_planner.py", "demo/concierge_tools.py",
        "demo/chat_actions.py", "demo/concierge_model.py", "meetings_agent/config.py", "meetings_agent/guardrails.py", "meetings_agent/grounding.py", "meetings_agent/data/inventaire.json", "langgraph/checkpoint/sqlite/__init__.py",
        "sqlite_vec/vec0.so",
    }
    missing = required.difference(bundle.namelist())
    if missing:
        raise ValueError(f"Missing runtime files: {sorted(missing)}")
    if sum(info.file_size for info in bundle.infolist()) > 750 * 1024**2:
        raise ValueError("Package exceeds the uncompressed AgentCore limit")
if Path("dist/runtime.zip").stat().st_size > 250 * 1024**2:
    raise ValueError("Package exceeds the compressed AgentCore limit")
PY
