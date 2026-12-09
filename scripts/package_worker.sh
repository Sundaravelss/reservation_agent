#!/usr/bin/env bash
# Build the Lambda worker for Python 3.13 on Linux ARM64.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
build="$(mktemp -d dist/.worker-XXXXXXXX)"
trap 'rm -rf -- "$build"' EXIT

uv export --locked --only-group worker --no-emit-project --output-file "$build/requirements.txt" >/dev/null
uv pip install --target "$build/package" --python-version 3.13 \
  --python-platform aarch64-manylinux_2_28 --only-binary=:all: --require-hashes \
  -r "$build/requirements.txt"
mkdir -p "$build/package/meetings_agent"
cp src/meetings_agent/{__init__,graph_mail}.py "$build/package/meetings_agent/"
cp demo/worker.py "$build/package/worker.py"

python3 - "$build" <<'PY'
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

build = Path(sys.argv[1])
root = build / "package"
out = build / "worker.zip"
with ZipFile(out, "w") as archive:
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if not path.is_file() or relative.parts[0] == "bin" or "__pycache__" in relative.parts:
            continue
        # Fixed metadata keeps repeat builds from publishing identical code as a new version.
        info = ZipInfo(relative.as_posix())
        info.create_system = 3
        info.external_attr = 0o100644 << 16
        archive.writestr(info, path.read_bytes(), compress_type=ZIP_DEFLATED)
    if "worker.py" not in archive.namelist() or "botocore/__init__.py" not in archive.namelist():
        raise ValueError("Incomplete worker package")
out.replace(Path("dist/worker.zip"))
PY
