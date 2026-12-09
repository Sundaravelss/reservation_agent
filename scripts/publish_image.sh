#!/usr/bin/env bash
# Print only the immutable image URI to stdout; credentials stay in temporary Docker config.
set -euo pipefail
kind="${1:?Specify runtime or web}"
case "$kind" in runtime|web) ;; *) exit 2 ;; esac
region="${AWS_REGION:?Set AWS_REGION}"
tag="${GITHUB_SHA:?Set GITHUB_SHA}-${GITHUB_RUN_ID:?Set GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT:?Set GITHUB_RUN_ATTEMPT}"
account="$(aws sts get-caller-identity --query Account --output text)"
registry="$account.dkr.ecr.$region.amazonaws.com"
repository="accor-meetings-runtime"
if [[ "$kind" = web ]]; then repository="accor-meetings-chat-web"; fi
export DOCKER_CONFIG="$(mktemp -d)"
trap 'rm -rf -- "$DOCKER_CONFIG"' EXIT
aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "$registry" >&2
docker tag "accor-meetings-$kind:local" "$registry/$repository:$tag"
docker push "$registry/$repository:$tag" >&2
digest="$(aws ecr describe-images --region "$region" --repository-name "$repository" --image-ids "imageTag=$tag" --query 'imageDetails[0].imageDigest' --output text)"
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
printf '%s/%s@%s\n' "$registry" "$repository" "$digest"
