#!/usr/bin/env bash
# Run on ARM Linux (or working ARM64 emulation). No credentials or cloud calls.
set -euo pipefail
runtime="accor-meetings-runtime-test-$$"
web="accor-meetings-web-test-$$"
trap 'docker rm -f "$runtime" "$web" >/dev/null 2>&1 || true' EXIT
docker run --rm --entrypoint python accor-meetings-runtime:local -c 'from runtime import app; from demo.local_flow import run; assert app'
docker run --detach --name "$runtime" --env AWS_EC2_METADATA_DISABLED=true --env ENGINE=simulation --env ENABLE_CASE_SIMULATOR=1 --env OTEL_TRACES_EXPORTER=none --env OTEL_METRICS_EXPORTER=none --env OTEL_LOGS_EXPORTER=none --publish 127.0.0.1::8080 accor-meetings-runtime:local
port="$(docker port "$runtime" 8080/tcp | head -1 | cut -d: -f2)"
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$port/ping"; then break; fi
  sleep 1
done
curl -fsS "http://127.0.0.1:$port/ping" | python3 -c 'import json,sys; assert json.load(sys.stdin)["status"] == "Healthy"'
curl -fsS -X POST "http://127.0.0.1:$port/invocations" -H 'Content-Type: application/json' \
  -d '{"operation":"demo_case","thread":"image-smoke","action":"send","event_id":"smoke-1","text":"Séminaire à Lyon. Pouvez-vous accorder une remise ?","language":"fr"}' \
  | python3 -c 'import json,sys; result=json.load(sys.stdin); assert result["pending"] and result["revision"] == 1 and not result["mailbox"]'


if [[ "${1:-both}" = runtime ]]; then exit 0; fi

docker run --rm --entrypoint python accor-meetings-web:local -c '
import os
os.environ["AWS_DEFAULT_REGION"]="eu-north-1"
os.environ["AWS_EC2_METADATA_DISABLED"]="true"
from web_proxy import handler
assert callable(handler)
'
docker run --detach --name "$web" --env AWS_DEFAULT_REGION=eu-north-1 --env AWS_EC2_METADATA_DISABLED=true --publish 127.0.0.1::8080 accor-meetings-web:local
port="$(docker port "$web" 8080/tcp | head -1 | cut -d: -f2)"
for i in $(seq 1 30); do
  if curl -fsS -X POST "http://127.0.0.1:$port/2015-03-31/functions/function/invocations" -H 'Content-Type: application/json' \
      -d '{"rawPath":"/","headers":{"accept":"text/html"},"requestContext":{"http":{"method":"GET"}}}' > /tmp/accor-web-image-smoke-$$.json; then
    break
  fi
  sleep 1
done
python3 - /tmp/accor-web-image-smoke-$$.json <<'PYTEST'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
try:
    state = json.loads(p.read_text())
    assert state["statusCode"] == 401 and "/login" in state["body"]
finally:
    p.unlink(missing_ok=True)
PYTEST
