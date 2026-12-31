# Built from the repository root: docker build -f services/control/Dockerfile .
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

FROM python:3.14.11-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
COPY pyproject.toml uv.lock ./
COPY packages/shared packages/shared
COPY services services
RUN uv sync --locked --no-dev --no-editable --package llm-control

# The image that runs: Python and the installed code only. No compilers, no uv, no pip.
FROM python:3.14.11-slim@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
RUN python -m pip uninstall --yes --quiet pip  && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
COPY --from=build /app/.venv /app/.venv
# The database changes, and an empty folder for the first-start secrets owned by the service user.
COPY database/migrations /app/database/migrations
RUN mkdir /secrets && chown 10001:10001 /secrets
# The folders of the secret store and the audit fingerprints, owned by the service user so a new volume starts
# with the right owner.
RUN mkdir -p /var/lib/llm-vault /var/lib/llm-audit && chown 10001:10001 /var/lib/llm-vault /var/lib/llm-audit
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001
