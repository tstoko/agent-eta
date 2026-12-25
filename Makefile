.PHONY: setup lint typecheck test check web-setup web-check extension extension-package extension-test dashboard dashboard-test migrate serve demo forecast-demo sdk-quickstart openapi up down \
	five-agents five-agents-simulated workflow-load-smoke stream-load \
	data-sources data-fixtures data-import-fixtures attribution capabilities licences audit links front-page \
	mac-build mac-test mac-install mac-uninstall mac-hooks-show mac-hooks-install mac-hooks-uninstall

# Workspace sources on PYTHONPATH: makes every command independent of editable-install .pth
# files, which this uv version can leave flagged hidden on macOS (Python then skips them).
#: Relative paths (make runs from the repo root; the checkout path may contain spaces).
export PYTHONPATH := packages/schemas/src:packages/py_sdk/src:packages/otel_mapper/src:packages/data_sources/src:packages/data_pipeline/src:packages/evaluation/src:packages/predictor/src:packages/workflow/src:services/api/src
RUN := uv run --no-sync

setup:      ## install all workspace packages + dev tools
	uv sync --all-packages
lint:
	$(RUN) ruff check . && $(RUN) ruff format --check .
typecheck:
	$(RUN) mypy
test:
	$(RUN) pytest
check: lint typecheck test
web-setup:  ## install the TypeScript workspace (extension, on-device predictor)
	npm ci
web-check:
	npm run lint && npm run typecheck && npm run build && npm test
extension:  ## unpacked browser extension in apps/extension/dist
	npm run build -w @agent-eta/extension
extension-package:  ## checked, reproducible store zip in dist/release/; uploads nothing; needs web-setup
	node apps/extension/scripts/package.mjs
extension-test:  ## Chromium with synthetic pages, and sync to a real eta-api; needs setup and web-setup
	npm run test:browser -w @agent-eta/extension
dashboard:  ## build the web dashboard; `make serve` then shows it at /dashboard/
	npm run build -w @agent-eta/dashboard
	node infra/release/dashboard-notices.mjs apps/dashboard/dist
dashboard-test:  ## Chromium with the built dashboard and a real eta-api; needs setup and web-setup
	npm run test:browser -w @agent-eta/dashboard
migrate:
	$(RUN) eta-api migrate
serve:      ## dev server; set ETA_AUTH_MODE=local for keyless loopback use
	$(RUN) eta-api serve --reload
demo:
	$(RUN) python examples/sample_task_flow/demo.py
forecast-demo:  ## needs a running API; pass ARGS="--url ... [--api-key ...]"
	$(RUN) python examples/forecast_demo/demo.py $(ARGS)
sdk-quickstart:  ## needs a running API; pass ARGS="--url ... [--api-key ...]"
	$(RUN) python examples/sdk_quickstart/quickstart.py $(ARGS)
five-agents-simulated:  ## deterministic, no server
	$(RUN) python examples/demo_five_agents/simulated.py
five-agents:  ## needs a running API; pass ARGS="--url ... [--api-key ...]"
	$(RUN) python examples/demo_five_agents/live.py $(ARGS)
workflow-load-smoke:  ## needs a running API on a scratch database
	$(RUN) python examples/demo_five_agents/load_smoke.py $(ARGS)
stream-load:  ## cost of 50 idle live streams; starts servers of its own
	$(RUN) python services/api/scripts/stream_load.py $(ARGS)
openapi:
	$(RUN) eta-api openapi > docs/openapi.json
infra/.env:  ## a random database password for Docker Compose; never overwritten
	umask 077 && printf 'ETA_POSTGRES_PASSWORD=%s\n' "$$(openssl rand -hex 24)" > $@
up: infra/.env
	docker compose -f infra/docker-compose.yml up --build -d
down:
	docker compose -f infra/docker-compose.yml down

# --- M1.5 data workstream (never downloads implicitly) ---
data-sources:
	$(RUN) eta-data sources list
data-import-fixtures: migrate  ## import the committed metadata-only fixtures
	$(RUN) eta-data import harvard_freeinference --fixture tests/fixtures/sources/harvard_freeinference
	$(RUN) eta-data import uw_syfi_tracelab --fixture tests/fixtures/sources/uw_syfi_tracelab
	$(RUN) eta-data import agenttrace --fixture tests/fixtures/sources/agenttrace
attribution:
	$(RUN) eta-data attribution

# --- release ---
capabilities:  ## rewrite the generated tables of docs/capabilities.md from the code
	$(RUN) python infra/release/capabilities.py
licences:  ## rewrite the generated tables of docs/licences.md from the lock files
	$(RUN) python infra/release/licences.py
front-page:  ## draw the README's pictures again; needs web-setup and Playwright's Chromium
	node infra/release/front-page.mjs
links:  ## broken relative links and anchors in the Markdown files
	$(RUN) python infra/release/links.py
audit:  ## known vulnerabilities in all locked dependencies; needs the network
	infra/release/audit.sh

# --- Mac pill and its Claude Code connection (docs/mac.md) ---
MAC_SUPPORT ?= $(or $(ETA_SUPPORT_DIR),$(HOME)/Library/Application Support/Agent ETA)
CLAUDE_SETTINGS ?= $(HOME)/.claude/settings.json
MAC_HOOKS = $(RUN) python apps/mac/install/claude_hooks.py
MAC_HOOK_ARGS = --settings "$(CLAUDE_SETTINGS)" --command "$(MAC_SUPPORT)/bin/eta-claude-hook"

mac-hooks-show:  ## the lines mac-hooks-install would add to Claude Code's settings; changes nothing
	$(MAC_HOOKS) show $(MAC_HOOK_ARGS)
mac-hooks-install:  ## connect Claude Code; keeps a dated copy of the settings
	$(MAC_HOOKS) install $(MAC_HOOK_ARGS)
mac-hooks-uninstall:
	$(MAC_HOOKS) uninstall $(MAC_HOOK_ARGS)

mac-build:  ## the pill and the hook helper, without installing anything
	swift build -c release --package-path apps/mac --scratch-path "$(HOME)/Library/Caches/agent-eta/swift-hook"
mac-test:  ## Swift and Python tests of the Mac part; installs into temporary folders only
	swift test --package-path apps/mac --scratch-path "$(HOME)/Library/Caches/agent-eta/swift-hook" --filter EtaPillCoreTests
	swift test --package-path apps/mac --scratch-path "$(HOME)/Library/Caches/agent-eta/swift-hook" --filter EtaHookCoreTests --no-parallel
	$(RUN) pytest tests/release/test_mac_hook_events.py tests/release/test_mac_claude_hooks.py tests/release/test_mac_install.py
mac-install:  ## install or update for this user; see docs/mac.md
	apps/mac/install/install.sh $(ARGS)
mac-uninstall:  ## remove; keeps the data unless DELETE_DATA=1
	apps/mac/install/uninstall.sh $(if $(filter 1,$(DELETE_DATA)),--delete-data) $(ARGS)
