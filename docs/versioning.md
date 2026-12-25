# Versioning

One rule covers everything: **a number changes when something a user can notice changes, and every stored forecast
says which versions made it.**

## The release

The product is released as a whole, as [semantic versions](https://semver.org) with a `-beta` suffix while it is one:
`0.1.0-beta` is the first. A release is a git tag (`v0.1.0-beta`), a section of [`CHANGELOG.md`](../CHANGELOG.md) and
a page under [`releases/`](releases/). **No release has been tagged or published yet.**

While the major number is 0, a minor release may change behaviour or an interface incompatibly; the changelog says so.
A patch release only fixes.

## The parts

Every package that a user installs carries the release's number without the suffix, because a Chrome manifest cannot
hold one. All of them move together, also when a package did not change.

| Part | Now | Declared in | Changes when |
|---|---|---|---|
| Server `eta-api` | 0.1.0 | `services/api/pyproject.toml` and `eta_api.__version__` | each release |
| Python SDK `universal-eta` | 0.1.0 | `packages/py_sdk/pyproject.toml` | each release |
| OpenTelemetry mapper `universal-eta-otel` | 0.1.0 | `packages/otel_mapper/pyproject.toml` | each release |
| Browser extension | 0.1.0 | `apps/extension/package.json` | each release, and each upload to the store |
| Dashboard | 0.1.0 | `apps/dashboard/package.json` | each release; it ships inside the server |

The other packages under `packages/` are internal: nothing installs them on their own.
`@eta/local-predictor` stays at 0.0.0 and is identified by the predictor version it implements.

## Contracts and algorithms

These have their own numbers, because data and forecasts outlive a release.

| Part | Now | Declared in | Changes when |
|---|---|---|---|
| Event schema | 1.0 | `eta_schemas.events.SCHEMA_VERSION` | an event a sender writes today would be read differently or refused. The server refuses a version it does not know |
| History schema (public data) | history-1.0 | `eta_schemas.history.HISTORY_SCHEMA_VERSION` | the stored form of imported traces changes |
| Database schema | the latest migration | `services/api/src/eta_api/migrations/versions` | a table changes; `eta-api migrate` applies it |
| HTTP API | `/v1` | the routes; [`openapi.json`](openapi.json) | the path changes only for an incompatible API after 1.0. Before that, the changelog lists breaking changes |
| Predictor `similarity_survival_v1` | 0.2.1 | `eta_predictor.types.PREDICTOR_VERSION` and `packages/local_predictor/src/config.ts` | the same history can give a different forecast. Python and TypeScript share the number |
| Workflow simulator | 1.0.0 | `eta_workflow.simulate.SIMULATOR_VERSION` | the same plan can give a different forecast |
| Site adapters (ChatGPT, Claude) | 0.1.0 | `adapterVersion` in `apps/extension/src/adapters` | what an adapter reads or reports changes |
| OpenTelemetry mapping | 1.0.0 | `eta_otel.mapping.MAPPING_VERSION` | the same span gives a different event. The conventions release it reads is pinned separately |
| Extension consent | 1 | `CONSENT_VERSION` | what is collected changes; users are asked again |

Stored with the data: `predictor_version` on each forecast, `simulator_version` on each workflow forecast, and the
adapter or mapping version on the events an adapter produced.

A test (`tests/release/test_versions.py`) fails when the numbers on this page differ from the code.

## Making a release

1. Set the package versions, run `uv lock` and `npm install`, and update the tables above.
2. Move the changelog's entries under the new version, and write the release notes with what was measured and what was
   not.
3. `make check web-check extension-test dashboard-test audit extension-package`, with CI green.
4. Tag. Publishing anywhere is a separate decision of the owner.
