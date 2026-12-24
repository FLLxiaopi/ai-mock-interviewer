# Rootless container with tini as PID 1 to cleanly reap lazy MCP & sandbox child processes.
FROM python:3.12-slim

ARG INSTALL_SERVER=0
ARG HARNESS_REF=v0.2.0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends tini git \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin appuser

WORKDIR /app

COPY pyproject.toml README.md LICENSE ./
COPY src ./src
COPY tests ./tests

RUN pip install --no-cache-dir "git+https://github.com/FLLxiaopi/py-agent-harness.git@${HARNESS_REF}" \
    && if [ "$INSTALL_SERVER" = "1" ]; then \
         pip install --no-cache-dir --no-deps . && pip install --no-cache-dir ".[server]"; \
       else \
         pip install --no-cache-dir --no-deps .; \
       fi \
    && chown -R appuser:appuser /app

USER appuser

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["python", "-m", "ai_mock_interviewer.cli", "--mode", "eval"]
