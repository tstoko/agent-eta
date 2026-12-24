# Contributing

Thank you for looking. The project is [Apache-2.0](LICENSE), and what you contribute is under the same licence
(section 5 of it) unless you say otherwise. Only contribute what you have the right to, and keep third-party material
under its own licence, listed in [`NOTICE`](NOTICE).

Security problems go [elsewhere](SECURITY.md), not into an issue.

## Set up

[uv](https://docs.astral.sh/uv/), Python 3.12 and, for the extension and dashboard, Node 22 or later.

```bash
make setup
```

```bash
make web-setup
```

## Check your change

```bash
make check          # ruff, mypy --strict, pytest on SQLite
make web-check      # lint, types, builds and unit tests of the TypeScript
```

The browser suites need Chromium once (`npx playwright install chromium --no-shell`):

```bash
make extension-test
make dashboard-test
```

CI also runs the Python tests on PostgreSQL (`ETA_TEST_DATABASE_URL=postgresql+psycopg://…`, a database the tests may
empty), builds and runs the containers, checks the store package and audits the dependencies.

**On macOS**, uv can leave `.venv` and its `.pth` files flagged hidden, and Python then skips them
(`ModuleNotFoundError: eta_api`). `make` targets are unaffected. For other commands, set the `PYTHONPATH` that the
Makefile exports.

## Rules that are not negotiable

They come from the [product specification](PRODUCT_SPEC.md) and [agent instructions](AGENTS.md).

- Never invent a model name, a token count, a state, a finish time or a confidence. `unknown` and
  `insufficient_history` are correct answers.
- No prompts, answers, tool arguments or results, and no error messages, are collected or stored.
- The predictor and the workflow simulator know nothing about providers or sites. Adapters translate to the canonical
  events.
- The product observes. It does not submit, edit, schedule or cancel anything.
- Every endpoint takes the workspace from the key, never from the request.
- No accuracy claim without a measurement, and report where it loses.

## When you change…

| … | also |
|---|---|
| the predictor's forecasts | the TypeScript port, the golden cases ([how](docs/predictor.md#golden-cases)) and `PREDICTOR_VERSION` |
| an adapter or what it can observe | its fixtures and declaration, then `make capabilities`; for the extension, repeat the [smoke test](docs/extension-smoke-test.md) |
| what the extension collects or sends | `CONSENT_VERSION` and the [privacy policy](docs/privacy-policy.md) |
| the API | `make openapi` |
| the database | a new Alembic migration with an upgrade and a downgrade |
| a dependency | `make licences audit`; a licence that is not permissive needs a decision, see [`docs/licences.md`](docs/licences.md) |
| a version number | [versioning](docs/versioning.md) and the [changelog](CHANGELOG.md) |

A decision that someone could reasonably question gets a short record in [`docs/adr`](docs/adr).

## Layout

```text
apps/extension/            Chrome extension
apps/dashboard/            web dashboard, served by the API
services/api/              FastAPI server, database, migrations, CLI
packages/schemas/          canonical event and history schemas
packages/predictor/        duration forecasts (Python)
packages/local_predictor/  the same in TypeScript, for the extension
packages/workflow/         dependency graphs and schedule simulation
packages/py_sdk/           the SDK
packages/otel_mapper/      OpenTelemetry GenAI spans
packages/data_sources/     public trace catalogue, rights and parsers
packages/data_pipeline/    import, quality, snapshots
packages/evaluation/       measuring the predictor
examples/                  runnable demonstrations
infra/                     Compose, proxy, release scripts
```

## Public trace data

Nothing is downloaded unless you ask. Every source has a rights status in
[`catalogue.toml`](packages/data_sources/src/eta_data_sources/catalogue.toml), denied by default; one marked
`review_required` cannot be imported. Approval so far covers local research, training derived models and small samples,
**not** hosted production or pooling across tenants. Read [DATA_INGESTION.md](DATA_INGESTION.md) before adding a source.

The committed samples work without a network:

```bash
export ETA_DATABASE_URL=sqlite:///./.data/m15.db
make data-import-fixtures
uv run eta-data sources list
uv run eta-data snapshot --name calls --target-type model_call
uv run eta-data evaluate <snapshot_id> --out /tmp/baselines
```

The full pinned releases are an explicit, checksum-verified download:

```bash
uv run eta-data fetch uw_syfi_tracelab release_v0.0.1_jsonl     # 53.6 MB into .data/source_cache
uv run eta-data import uw_syfi_tracelab --artifact release_v0.0.1_jsonl
```

`eta-data evaluate-predictor <snapshot_id> --out <folder>` measures the predictor against the simple baselines; see the
[reports](docs/evaluations).
