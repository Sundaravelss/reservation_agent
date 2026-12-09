#!/usr/bin/env bash
# Reuse the locked ARM64 AWS SDK bundle built for the Lambda worker.
set -euo pipefail
cd "$(dirname "$0")/.."
bash scripts/package_worker.sh
python3 - <<'PY'
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
with ZipFile("dist/worker.zip") as worker, ZipFile("dist/web.zip", "w", ZIP_DEFLATED) as web:
    for file in worker.infolist():
        if file.filename != "worker.py":
            web.writestr(file, worker.read(file))
    web.write("demo/web_proxy.py", "web_proxy.py")
    web.write("demo/graph_intake.py", "demo/graph_intake.py")
    for path in sorted(Path("demo/web").iterdir()):
        if path.is_file():
            web.write(path, f"web/{path.name}")
PY
