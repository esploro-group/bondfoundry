#!/usr/bin/env bash
# Start each image as UID 1000 (Docker, compose and the Kubernetes manifests) and as an
# arbitrary UID in group 0 (OpenShift), with a read-only root filesystem, no capabilities and
# no privilege escalation, and wait for HTTP. Also fails if any image's default user is root.
# Usage: scripts/smoke/images.sh [tag]
# Build first:
#   docker compose build
#   docker buildx build --builder default -f Dockerfile.mcp -t ghcr.io/esploro-group/bondfoundry-mcp:dev .
#   docker buildx build --builder default -f Dockerfile.worker --build-arg ENGINE_IMAGE=ghcr.io/esploro-group/bondfoundry-engine:dev \
#     -t ghcr.io/esploro-group/bondfoundry-worker:dev .
set -euo pipefail

tag="${1:-dev}"
registry="ghcr.io/esploro-group"
name="bondfoundry-image-smoke"
trap 'docker rm -fv "$name" >/dev/null 2>&1 || true' EXIT

# Fails unless the image's configured user is a fixed, non-zero numeric UID.
check_user() {
  local image="$registry/bondfoundry-$1:$tag" user
  user="$(docker image inspect --format '{{.Config.User}}' "$image")"
  if [[ ! "$user" =~ ^[0-9]+(:[0-9]+)?$ ]] || [[ "$user" =~ ^0+(:|$) ]]; then
    echo "FAIL $image default user is '${user:-root}', want a non-root numeric UID" >&2
    return 1
  fi
  echo "ok   $image default user $user"
}

# check <image> <port> <path> [docker run options...] [-- command args...]
check() {
  local component="$1" port="$2" path="$3" image="$registry/bondfoundry-$1:$tag" user
  shift 3
  local opts=() args=()
  while (($#)); do
    if [[ "$1" == "--" ]]; then
      shift
      args=("$@")
      break
    fi
    opts+=("$1")
    shift
  done
  check_user "$component"
  for user in 1000 1000660000:0; do
    docker run -d --name "$name" --read-only --tmpfs /tmp --cap-drop ALL \
      --security-opt no-new-privileges:true --user "$user" \
      -p "127.0.0.1::$port" "${opts[@]}" "$image" "${args[@]}" >/dev/null
    local url
    url="http://$(docker port "$name" "$port/tcp")$path"
    if ! curl -fsS --retry 30 --retry-delay 1 --retry-all-errors -o /dev/null "$url" 2>/dev/null; then
      echo "FAIL $image as $user did not answer on $path" >&2
      docker logs "$name" >&2
      return 1
    fi
    docker rm -fv "$name" >/dev/null
    echo "ok   $image as $user"
  done
}

check engine 8000 /healthz
# The session database lives in /app/data, which a deployment mounts as a volume.
check agent 9000 /healthz -v /app/data
# nginx resolves the agent's host name when it starts.
check web 8080 / --add-host agent:127.0.0.1
check mcp 8765 /healthz -- --mode desk --transport streamable-http --host 0.0.0.0
# The worker needs the control plane to do anything, so only its user is checked.
check_user worker
