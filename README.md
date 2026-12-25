<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/banner-dark.png">
    <img alt="Agent ETA: see how long your AI agents still need." src="docs/images/readme/banner-light.png" width="100%">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/tstoko/agent-eta/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/tstoko/agent-eta/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="Licence: Apache-2.0" src="https://img.shields.io/badge/licence-Apache--2.0-0b6b61"></a>
  <img alt="Python 3.12 or later" src="https://img.shields.io/badge/python-3.12%2B-0b6b61">
  <img alt="macOS 14 or later" src="https://img.shields.io/badge/macOS-14%2B-0b6b61">
  <img alt="Status: beta" src="https://img.shields.io/badge/status-beta-8a4b00">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#how-accurate-is-it">Accuracy</a> ·
  <a href="#privacy">Privacy</a> ·
  <a href="#documentation">Docs</a> ·
  <a href="CONTRIBUTING.md">Contributing</a>
</p>

You start an agent, switch to something else, and keep checking whether it is done. Agent ETA learns from how long your
earlier work took and tells you what to expect: a range such as **3–6 min left**, or an honest **still learning**.

It runs on your computer, works with any model that something can observe, and only watches. It never starts, stops or
changes your agents.

<table>
  <tr>
    <td width="42%" valign="middle">
      <h3>A pill for Claude Code</h3>
      <p>Always on your Mac's screen, never in the way. Point at it to see what finishes next. It turns amber when
      Claude needs you and green when something is done.</p>
      <p><a href="docs/mac.md">Mac guide</a></p>
    </td>
    <td width="58%">
      <picture>
        <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/pill-dark.png">
        <img alt="The pill, opened: five pieces of work with the time each still needs. Demo data." src="docs/images/readme/pill-light.png">
      </picture>
    </td>
  </tr>
</table>

### A live view of multi-agent workflows

See which step holds up the finish, when the next one can start, and why the forecast changed.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme/dashboard-dark.png">
  <img alt="The dashboard: a running workflow of six steps with its dependencies, the path most likely to delay it, and a schedule with ranges. From the five-agent demo." src="docs/images/readme/dashboard-light.png">
</picture>

## Quick start

There is no package or download yet, so start from a checkout:

```bash
git clone https://github.com/tstoko/agent-eta.git
```

```bash
cd agent-eta
```

### Claude Code on a Mac

Needs macOS 14, Xcode, [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/) 22 or later.

```bash
make mac-install          # the pill and its local server
```

```bash
make mac-hooks-show       # what would be added to Claude Code's settings; changes nothing
```

```bash
make mac-hooks-install    # add it, and keep a backup
```

Start a new Claude Code session and work as usual. Times appear after about six to ten finished requests.

### Your own agents

Needs uv and Python 3.12. No API key. Start a server that only this computer can reach:

```bash
make setup && ETA_AUTH_MODE=local make migrate serve
```

Then wrap your steps with the [Python SDK](packages/py_sdk/README.md):

```python
from universal_eta import Client

with Client(endpoint="http://127.0.0.1:8000") as eta:
    with eta.workflow("launch") as wf:
        research = wf.task("research", model="provider/model")
        testing = wf.task("testing", depends_on=[research.id])
        with research:
            ...
        with testing:
            ...
```

To see the workflow view above, build the dashboard once, run the demo in a second terminal, and open
<http://127.0.0.1:8000/dashboard/>:

```bash
make web-setup dashboard && make five-agents
```

Already using OpenTelemetry GenAI spans or the OpenAI Agents SDK? The [developer guide](docs/developer-guide.md) connects
them.

<details>
<summary><b>ChatGPT and Claude in the browser</b> (experimental)</summary>

<br>

The extension keeps everything on your device and needs no account or server. **It has only been tested on imitated pages,
never on the live sites**, so please do the [smoke test](docs/extension-smoke-test.md) before you rely on it.

```bash
make web-setup extension
```

In Chrome open `chrome://extensions`, turn on **Developer mode**, choose **Load unpacked** and select
`apps/extension/dist`. Then open the extension's popup and allow a site. More in the [extension guide](docs/extension.md)
and its [privacy policy](docs/privacy-policy.md).

</details>

<details>
<summary><b>A server for a team</b> (Docker)</summary>

<br>

Needs Docker with Compose. The setup is built and used in CI; no team has run it for real yet.

```bash
make up
```

```bash
docker compose -f infra/docker-compose.yml exec api eta-api create-workspace wk_team
```

The second command prints an API key once. The dashboard is at <http://127.0.0.1:8000/dashboard/>, reachable from that
machine only. Read the [self-hosting guide](docs/self-hosting.md) before anyone else reaches it: TLS, backups and upgrades.

</details>

## How it works

```mermaid
flowchart LR
    A[Claude Code hooks] --> E
    B[Python SDK] --> E
    C[OpenTelemetry] --> E
    D[OpenAI Agents SDK] --> E
    E[Events<br>times, never content] --> H[(Your history)]
    H --> P[Predictor<br>similar past work]
    P --> W[Workflow simulator<br>dependencies, limits]
    P --> U[Pill · Dashboard · API]
    W --> U
```

1. **Watch.** Each source reports when work starts, waits and ends.
2. **Compare.** The [predictor](docs/predictor.md) weighs your finished work by how similar and how recent it is, and by how
   long the current work has already been running.
3. **Say it honestly.** You get a range, not a countdown. In the pill and dashboard, about 6 in 10 comparable pieces of work
   should end inside it. Without enough history there is no number, and the reason is shown.

Every time means "if this one completes": failures and retries are not predicted.

## How accurate is it?

**Only a little better than simple statistics so far.** Measured on later sessions of one public set of
coding-agent traces, which was not a blind test:

| At the start of | Error against the best simple table | Results inside the 80% range |
|---|---|---|
| a model call | 3% lower | 76% |
| a tool call | no measurable difference | 75% |

Accuracy for whole agent runs, for Claude Code requests and for workflows **has never been measured**. The dashboard's
Calibration page measures it on your own work. Method, numbers and where it loses are in the
[release notes](docs/releases/0.1.0-beta.md) and [evaluations](docs/evaluations).

## What works today

| | Status |
|---|---|
| Mac pill for Claude Code | Works with real Claude Code sessions; new |
| Server and dashboard, SQLite or PostgreSQL | Tested automatically |
| Python SDK, OpenTelemetry, OpenAI Agents SDK | Tested with local stand-ins, not with a real model provider |
| Docker setup | Tested in CI only |
| Browser extension | Not yet tried on the live ChatGPT and Claude sites |
| Firefox, Safari, mobile, hosted service, accounts | Not available |

What each source can and cannot see is listed in [capabilities](docs/capabilities.md).

## Privacy

- **No content.** Prompts, answers, commands and tool results are not stored. For Claude Code, the pill keeps times, the
  project folder's name, the model and the length of your prompt.
- **Yours only.** Forecasts use your own history. It stays on your computer or on the server you run.
- **Yours to delete.** Export everything, delete runs or a whole workspace, or set a retention period.

See the [security review](docs/security-review.md) for what was checked and what is still open.

## Documentation

| | |
|---|---|
| **Use it** | [Mac pill](docs/mac.md) · [Dashboard](docs/dashboard.md) · [Browser extension](docs/extension.md) |
| **Build with it** | [Developer guide](docs/developer-guide.md) · [Python SDK](packages/py_sdk/README.md) · [OpenTelemetry](packages/otel_mapper/README.md) · [HTTP API](docs/openapi.json) |
| **Run it** | [Self-hosting](docs/self-hosting.md) · [Capabilities](docs/capabilities.md) · [Security](SECURITY.md) |
| **Understand it** | [Predictor](docs/predictor.md) · [Workflows](docs/workflow.md) · [Evaluations](docs/evaluations) · [Decisions](docs/adr) |
| **Follow it** | [Changelog](CHANGELOG.md) · [Release notes](docs/releases/0.1.0-beta.md) · [Milestone status](docs/STATUS.md) · [Versioning](docs/versioning.md) |
| **Specification** | [Product](PRODUCT_SPEC.md) · [Technical](TECHNICAL_SPEC.md) · [Data ingestion](DATA_INGESTION.md) · [Milestones](MILESTONES.md) · [Agent instructions](AGENTS.md) |

## Contributing

Bug reports, ideas and pull requests are welcome. The most useful things right now:

- Try the [extension smoke test](docs/extension-smoke-test.md) on the live sites and report what happens.
- Tell us how the pill's times compare with what really happened.
- Connect another agent framework.

[CONTRIBUTING.md](CONTRIBUTING.md) has the setup and the few rules that are not negotiable.

## Licence

[Apache-2.0](LICENSE). Samples of public data keep their own licences, listed in [NOTICE](NOTICE); see also the
[licences of dependencies](docs/licences.md).
