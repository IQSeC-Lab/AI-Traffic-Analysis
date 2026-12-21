# Image for the 5-Multi-Agent collector: Python 3.11 with MARBLE's packages,
# tcpdump, and the Docker CLI (the database category starts PostgreSQL with
# docker compose). The code itself is not copied in: scripts/docker_collect.sh
# mounts the 5-Multi-Agent folder at the same path, so outputs land on the host.
FROM python:3.11-slim-bookworm

RUN apt-get update \
 && apt-get install -y --no-install-recommends tcpdump openssl socat sudo procps ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=docker:cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker/compose-bin:latest /docker-compose /usr/local/libexec/docker/cli-plugins/docker-compose

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r /tmp/requirements.txt

COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LITELLM_LOCAL_MODEL_COST_MAP=True MARBLE_IN_DOCKER=1
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
