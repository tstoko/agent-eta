# Changelog

All notable changes to the product. The format follows [Keep a Changelog](https://keepachangelog.com); version numbers
are explained in [`docs/versioning.md`](docs/versioning.md).

## [0.1.0-beta] — not released

The first release. Nothing has been tagged, published or deployed. What was measured and what is unverified is in the
[release notes](docs/releases/0.1.0-beta.md).

### Added

**Server**

- Canonical event schema 1.0 and idempotent `POST /v1/events`; runs and tasks with a lifecycle that tolerates duplicate
  and out-of-order events; one workspace per API key.
- Forecasts for a task with a P50, P80 and P90, conditional on the time already spent, or an explicit refusal. Earlier
  tasks of the same workflow count more.
- Workflow forecasts over declared or reported dependencies and limited resource pools.
- A change feed, a live stream and a dashboard at `/dashboard/`.
- PostgreSQL and SQLite.

**Mac pill**

- A floating pill for macOS with the time left of running work, a helper for Claude Code's hooks that reports
  metadata only, and an installer ([guide](docs/mac.md)). Of a prompt it reports the length, never the text.

**Integrations**

- Python SDK `universal-eta`, with an OpenAI Agents SDK trace processor.
- OpenTelemetry GenAI mapper `universal-eta-otel`.
- Browser extension for ChatGPT and Claude with a predictor that runs on the device. Not tried on the live sites.

**Research data**

- A rights-aware catalogue of public traces, metadata-only import and reproducible evaluation. Not used for forecasts
  of a user's tasks.

**Operating it**

- Export of a workspace, deletion of runs and workspaces, retention settings, API keys with scopes and expiry, rate
  limits, and a dashboard page for data and privacy.
- Container image and Compose file with PostgreSQL and an optional TLS proxy
  ([self-hosting guide](docs/self-hosting.md)).
- A checked, reproducible extension package.
- The Apache-2.0 licence and a `NOTICE`, carried by the packages, the extension, the dashboard and the image.

### Database migrations

| Migration | Adds |
|---|---|
| `0001` | workspaces, API keys, events, runs, tasks, dependencies |
| `0002` | public trace provenance and evaluation |
| `0003` | task timing and forecasts |
| `0004` | workflows and workflow forecasts |
| `0005` | the change feed |
| `0006` | key scopes and expiry, retention, deleted runs, permissions and lineage |

`eta-api migrate` applies them; the container does so when it starts.
