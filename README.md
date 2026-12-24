# Universal AI ETA

**How long will this AI task still take?** Universal AI ETA records how long model calls, agent steps and whole
workflows took, and estimates the next one from comparable ones: a range and a finish time, or an honest "not enough
history". It works with any model that something can observe, and it only observes: it never starts, stops or changes
anything.

**Status: beta, not released.** Nothing is published to a store or package index. The code is
[Apache-2.0](LICENSE); samples of public data in it keep their own licences ([NOTICE](NOTICE)).

## What works, and what does not

| Works, and is tested | Does not work yet, or is unverified |
|---|---|
| Recording tasks, runs and workflows through an SDK, OpenTelemetry or HTTP | **The browser extension has never been tried on the live ChatGPT and Claude sites** |
| Task and workflow forecasts with ranges, and refusals without history | Estimates are [only a little better than simple statistics](docs/releases/0.1.0-beta.md), and their ranges are often too narrow |
| A live dashboard with dependencies, bottlenecks and past estimates | Accuracy for whole agent runs and workflows has never been measured |
| A self-hosted server on SQLite or PostgreSQL | The container setup has not been run yet |
| A predictor on your device in the browser extension | No Firefox, Safari or mobile; no accounts or hosted service |

It cannot see inside a closed model or provider. What each integration can and cannot observe is listed in
[capabilities](docs/capabilities.md).

## Start in five minutes

Get a checkout of this repository first. The commands run from its root.

### I use ChatGPT or Claude

The extension is not in the Chrome Web Store; you build it. Needs Node 22 or later.

```bash
make web-setup
```

```bash
make extension
```

In Chrome open `chrome://extensions`, turn on **Developer mode**, choose **Load unpacked** and select
`apps/extension/dist`. Open the extension's popup and allow a site. It needs no account or server, and it has nothing to
estimate from until about five comparable responses have finished.

This has been tested in Playwright's Chromium on imitated pages only. Please do the
[smoke test](docs/extension-smoke-test.md) before you rely on it. [More about the extension](docs/extension.md) and its
[privacy policy](docs/privacy-policy.md).

### I build agents

Needs [uv](https://docs.astral.sh/uv/) and Python 3.12 (`uv python install 3.12`). No API key or paid service. Start a
server that accepts requests from this machine only, and leave it running:

```bash
make setup
```

```bash
ETA_AUTH_MODE=local make migrate serve
```

In a second terminal, record real work, build history and ask for forecasts:

```bash
make sdk-quickstart
```

```bash
make five-agents
```

For the dashboard at <http://127.0.0.1:8000/dashboard/> also build it once (Node 22 or later):

```bash
make web-setup dashboard
```

Then instrument your own code with the [developer guide](docs/developer-guide.md): Python SDK, OpenTelemetry GenAI
spans or the OpenAI Agents SDK.

### I run it for a team

Needs Docker with Compose. **These commands have not been run by the authors**: the development machine has no Docker.

```bash
make up
```

```bash
docker compose -f infra/docker-compose.yml exec api eta-api create-workspace wk_team
```

The second command prints an API key once. The dashboard is at <http://127.0.0.1:8000/dashboard/>, reachable from that
machine only. Read the [self-hosting guide](docs/self-hosting.md) before anyone else reaches it: TLS, backups, upgrades,
and what to watch.

<!-- check-after-merge -->
You decide what is kept: export everything, delete runs or the workspace, set a retention period, and give each client a
key with only the rights it needs. See the [security review](docs/security-review.md) for what was checked.
<!-- end check-after-merge -->

## How a forecast should be read

- P80 is the time by which eight in ten comparable executions finished; P50 and P90 read the same way. Every time
  means "if this one completes": failure and retries are not predicted.
- No number is shown without enough comparable history. `reason` says what is missing.
- Only your own history is used. The public traces in this repository are for research and evaluation.

## Documentation

| | |
|---|---|
| Use it | [Browser extension](docs/extension.md) · [Dashboard](docs/dashboard.md) · [Developer guide](docs/developer-guide.md) · [SDK](packages/py_sdk/README.md) · [OpenTelemetry](packages/otel_mapper/README.md) |
| Run it | [Self-hosting](docs/self-hosting.md) · [HTTP API](docs/openapi.json) · [Capabilities](docs/capabilities.md) |
| Trust it | [Release notes](docs/releases/0.1.0-beta.md) · [Privacy policy](docs/privacy-policy.md) · [Security](SECURITY.md) · [Licence](LICENSE) · [Dependency licences](docs/licences.md) |
| How it works | [Predictor](docs/predictor.md) · [Workflows](docs/workflow.md) · [Evaluations](docs/evaluations) · [Decisions](docs/adr) |
| Change it | [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md) · [Versioning](docs/versioning.md) · [Milestone status](docs/STATUS.md) |
| Specification | [Product](PRODUCT_SPEC.md) · [Technical](TECHNICAL_SPEC.md) · [Data ingestion](DATA_INGESTION.md) · [Milestones](MILESTONES.md) · [Agent instructions](AGENTS.md) |
