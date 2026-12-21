#!/usr/bin/env bash
# Runs inside the marble-capture container.
# With Docker Desktop (macOS) the container has its own network, so the
# host's 127.0.0.1 is not the container's. MARBLE's database category talks
# to PostgreSQL, Prometheus and the exporters on localhost; forward those
# ports to the host, where docker compose publishes them.
set -euo pipefail
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
if [[ "${MARBLE_HOST_GATEWAY:-}" != "" ]]; then
    for port in 5432 9090 9100 9187; do
        socat "TCP-LISTEN:$port,fork,reuseaddr,bind=127.0.0.1" "TCP:$MARBLE_HOST_GATEWAY:$port" >/dev/null 2>&1 &
    done
fi
exec "$@"
