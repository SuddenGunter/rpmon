# syntax=docker/dockerfile:1
# Multi-arch image (linux/amd64 for the laptop, linux/arm64 for a Raspberry Pi 4).

# Download the model on the build host's arch: no emulation needed for it.
FROM --platform=$BUILDPLATFORM docker.io/curlimages/curl:8.11.1 AS model
COPY scripts/fetch_model.sh /fetch_model.sh
RUN sh /fetch_model.sh /tmp/models

FROM docker.io/library/python:3.13-slim-bookworm AS base
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt
COPY README.md LICENSE ./
COPY rpmon ./rpmon
COPY --from=model /tmp/models/yamnet.tflite ./models/yamnet.tflite

# Runs the test suite: docker build --target test -t rpmon:test . && docker run --rm rpmon:test
FROM base AS test
RUN pip install -e '.[dev]'
COPY tests ./tests
CMD ["pytest", "-q"]

FROM base AS runtime
RUN pip install . \
    && useradd --system --uid 10001 --home-dir /app rpmon
USER rpmon
# Prometheus /metrics
EXPOSE 9999
ENV RPMON_MODEL=/app/models/yamnet.tflite
ENTRYPOINT ["rpmon"]
