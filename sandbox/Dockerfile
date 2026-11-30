FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp

RUN apt-get update \
    && apt-get install --yes --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir "pytest==9.1.1" "ruff==0.16.8"

RUN groupadd --gid 65532 sandbox \
    && useradd --uid 65532 --gid sandbox --no-create-home --shell /usr/sbin/nologin sandbox \
    && mkdir -p /opt/sandbox /input/repo \
    && touch /input/patch.diff \
    && chown -R sandbox:sandbox /opt/sandbox /input

COPY --chown=sandbox:sandbox sandbox/runner.py /opt/sandbox/runner.py

USER sandbox:sandbox
WORKDIR /tmp

CMD ["python", "/opt/sandbox/runner.py", "--help"]
