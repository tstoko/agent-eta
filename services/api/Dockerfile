FROM node:24-slim AS dashboard
WORKDIR /build
# Every workspace is named in the lock file, so npm needs all of their manifests.
COPY package.json package-lock.json tsconfig.base.json ./
COPY packages/local_predictor/package.json packages/local_predictor/
COPY apps/extension/package.json apps/extension/
COPY apps/dashboard/package.json apps/dashboard/
RUN npm ci --workspace @agent-eta/dashboard --no-audit --no-fund
COPY apps/dashboard apps/dashboard
RUN npm run build --workspace @agent-eta/dashboard

FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.5 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
COPY packages packages
COPY services/api services/api
RUN uv sync --frozen --no-dev --all-packages
COPY --from=dashboard /build/apps/dashboard/dist /app/dashboard
ENV PATH="/app/.venv/bin:$PATH" ETA_DASHBOARD_DIR=/app/dashboard
EXPOSE 8000
# exec: the server itself must get the signal to stop, so that it can end its live streams.
CMD ["sh", "-c", "eta-api migrate && exec uvicorn eta_api.main:create_app --factory --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 10"]
