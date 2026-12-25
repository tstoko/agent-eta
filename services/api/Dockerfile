# Base images are pinned by digest, so that a rebuild uses the same ones. Update tags and digests
# together and deliberately; see docs/self-hosting.md.
FROM node:24-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS dashboard
WORKDIR /build
# Every workspace is named in the lock file, so npm needs all of their manifests.
COPY package.json package-lock.json tsconfig.base.json LICENSE NOTICE ./
COPY packages/local_predictor/package.json packages/local_predictor/
COPY apps/extension/package.json apps/extension/
COPY apps/dashboard/package.json apps/dashboard/
RUN npm ci --workspace @agent-eta/dashboard --no-audit --no-fund
COPY apps/dashboard apps/dashboard
COPY infra/release infra/release
RUN npm run build --workspace @agent-eta/dashboard \
    && node infra/release/dashboard-notices.mjs apps/dashboard/dist

FROM ghcr.io/astral-sh/uv:0.13.1@sha256:4a1f3666816dafadd20ceb71eac9a7d56d7ef30279f7d64048519ab901ada336 AS uv

FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS server
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock LICENSE NOTICE ./
COPY packages packages
COPY services/api services/api
RUN uv sync --frozen --no-dev --all-packages --no-cache

# The image that runs: without uv or Node, an unprivileged user, and code that user cannot change.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
RUN useradd --system --uid 10001 --user-group --home-dir /app --shell /usr/sbin/nologin eta
WORKDIR /app
COPY --from=server /app /app
COPY --from=dashboard /build/apps/dashboard/dist /app/dashboard
# Only used with an SQLite database; with PostgreSQL the server writes nothing to disk.
RUN install -d -o eta -g eta /app/.data
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 ETA_DASHBOARD_DIR=/app/dashboard
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz', timeout=4)"]
# exec: the server itself must get the signal to stop, so that it can end its live streams.
CMD ["sh", "-c", "eta-api migrate && exec uvicorn eta_api.main:create_app --factory --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 10"]
