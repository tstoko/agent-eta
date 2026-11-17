.PHONY: setup lint typecheck test check migrate serve demo openapi up down

setup:      ## install all workspace packages + dev tools
	uv sync --all-packages
lint:
	uv run ruff check . && uv run ruff format --check .
typecheck:
	uv run mypy
test:
	uv run pytest
check: lint typecheck test
migrate:
	uv run eta-api migrate
serve:      ## dev server; set ETA_AUTH_MODE=local for keyless loopback use
	uv run eta-api serve --reload
demo:
	uv run python examples/sample_task_flow/demo.py
openapi:
	uv run eta-api openapi > docs/openapi.json
up:
	docker compose -f infra/docker-compose.yml up --build -d
down:
	docker compose -f infra/docker-compose.yml down
