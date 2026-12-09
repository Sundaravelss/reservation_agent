#!/usr/bin/env bash
# Build single-platform images from the existing locked, validated Linux packages.
# The isolated context cannot copy local secrets or uncommitted unrelated files.
set -euo pipefail
cd "$(dirname "$0")/.."
target="${1:?Specify runtime, web or both}"
build="$(mktemp -d)"
trap 'rm -rf -- "$build"' EXIT

image() {
  local kind="$1"
  mkdir -p "$build/$kind"
  python3 -m zipfile -e "dist/$kind.zip" "$build/$kind"
  if [[ "$kind" = runtime ]]; then
    cp docker/runtime_entrypoint.py "$build/$kind/"
  fi
  if docker buildx version >/dev/null 2>&1; then
    docker buildx build --platform linux/arm64 --provenance=false --sbom=false --load \
      --file "docker/$kind.Dockerfile" --tag "accor-meetings-$kind:local" "$build/$kind"
  else
    # Native ARM64 Docker installations can use the classic builder.
    DOCKER_BUILDKIT=0 docker build --platform linux/arm64 \
      --file "docker/$kind.Dockerfile" --tag "accor-meetings-$kind:local" "$build/$kind"
  fi
  test "$(docker image inspect "accor-meetings-$kind:local" --format '{{.Os}}/{{.Architecture}}')" = linux/arm64
}
case "$target" in
  runtime) bash scripts/package_runtime.sh; image runtime ;;
  web) bash scripts/package_web.sh; image web ;;
  both) bash scripts/package_runtime.sh; bash scripts/package_web.sh; image runtime; image web ;;
  *) exit 2 ;;
esac
