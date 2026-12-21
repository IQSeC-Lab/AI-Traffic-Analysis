#!/usr/bin/env bash
# Runs the collector (scripts/capture_marble_incremental.py) inside Docker,
# so tcpdump runs as root in the container: no sudo, no Python setup on the host.
# Takes the same options as the collector, e.g.
#   bash scripts/docker_collect.sh --out-root captures_marble_smoke --categories bargaining --task-ids 6 --reps 1
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
IMAGE=marble-capture

if ! command -v docker >/dev/null 2>&1; then
    echo "Docker is not installed (the 'docker' command was not found). Install Docker Desktop (macOS) or Docker Engine (Linux)." >&2
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running, or your user may not use it. Start Docker Desktop (macOS) or 'sudo systemctl start docker' (Linux), then check with: docker info" >&2
    exit 1
fi

if docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "Checking the $IMAGE image is up to date..."
    build_out=(--quiet)
else
    echo "Building the $IMAGE image (only the first time; it takes several minutes)..."
    build_out=()
fi
if ! docker build "${build_out[@]}" -t "$IMAGE" -f "$HERE/docker/Dockerfile" "$HERE" >/dev/null; then
    echo "docker build failed. To see why, run from 5-Multi-Agent:" >&2
    echo "  docker build -t $IMAGE -f docker/Dockerfile ." >&2
    exit 1
fi

proxy_port=11443
args=("$@")
for ((i = 0; i < ${#args[@]}; i++)); do
    case "${args[$i]}" in
        --proxy-port) proxy_port="${args[$((i + 1))]:-$proxy_port}" ;;
        --proxy-port=*) proxy_port="${args[$i]#--proxy-port=}" ;;
    esac
done
name="marble-capture-$proxy_port"

run_opts=(--rm --init --name "$name"
    -v "$HERE:$HERE" -w "$HERE"
    -v /var/run/docker.sock:/var/run/docker.sock
    -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" -e MARBLE_LLM_API_KEY)
if [[ "$(uname -s)" == "Linux" ]]; then
    # Same network as the host: the model server on 127.0.0.1 is reachable as is.
    run_opts+=(--network host)
else
    # Docker Desktop: the container reaches the host as host.docker.internal.
    run_opts+=(-e MARBLE_HOST_GATEWAY=host.docker.internal)
fi
if [[ -t 0 && -t 1 ]]; then
    run_opts+=(-it)
fi

exec docker run "${run_opts[@]}" "$IMAGE" python scripts/capture_marble_incremental.py "$@"
