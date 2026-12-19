FROM --platform=$BUILDPLATFORM ghcr.io/astral-sh/uv:0.14 AS uv

# Dependencies are pure Python, so build the venv natively and copy it into each target platform.
FROM --platform=$BUILDPLATFORM python:3.10-alpine AS build

COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 UV_PYTHON_DOWNLOADS=never

WORKDIR /opt/mqtt-exporter
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

FROM python:3.10-alpine

WORKDIR /opt/mqtt-exporter
COPY --from=build /opt/mqtt-exporter/.venv .venv
COPY exporter.py ./
COPY mqtt_exporter mqtt_exporter

EXPOSE 9000

CMD [ "/opt/mqtt-exporter/.venv/bin/python", "/opt/mqtt-exporter/exporter.py" ]
