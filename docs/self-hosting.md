# Running your own server

One server, PostgreSQL, the dashboard at `/dashboard/`, and HTTPS through a reverse proxy.

> **What has and has not been run.** The Docker image, the Compose file and the Caddy configuration **have not been
> run**: the development machine has no Docker. The `compose` job in CI builds them and runs
> [`infra/smoke-test.sh`](../infra/smoke-test.sh) directly and through the proxy, plus the backup and restore
> commands. That job has not run yet either, because this work has not been pushed. What was run by hand, against a
> local PostgreSQL 16.2 and the server without Docker: the smoke test, `pg_dump`, `pg_restore` and a migration
> rollback. The Dockerfile's build commands were also run without Docker, in an empty folder with only the files it
> copies.

## What you need

- A Linux machine with Docker Engine and Docker Compose v2, and `git`, `make`, `openssl` and `curl`.
- For HTTPS: a DNS name that points to the machine, and ports 80 and 443 reachable from the internet.

## Install

From a checkout of the repository:

```bash
make up
```

This creates `infra/.env` with a random database password if there is none, builds the image, and starts PostgreSQL
and the API. The database is migrated when the API starts. The API listens on `127.0.0.1:8000` only.

```bash
docker compose -f infra/docker-compose.yml ps
```

Both services should say `healthy`. Without `make`, copy `infra/.env.example` to `infra/.env`, set a password of
letters and digits, and run `docker compose -f infra/docker-compose.yml up --build -d`.

## First key

Every request needs a key, which belongs to one workspace. Create a workspace and its first key:

```bash
docker compose -f infra/docker-compose.yml exec api eta-api create-workspace wk_main
```

The key is printed once and only its hash is stored. Put it where your clients can read it, for example as
`ETA_API_KEY`, and type it into the dashboard at `http://127.0.0.1:8000/dashboard/`.

<!-- check-after-merge: key commands and scopes of the data-control work -->
A key has scopes: `ingest` (send events), `read` (see runs and forecasts) and `admin` (delete, export, settings). The
first key has `ingest` and `read`. Give each client its own key with only what it needs, and keep an `admin` key to
yourself:

```bash
docker compose -f infra/docker-compose.yml exec api eta-api keys create wk_main --scopes admin --label me
```

`--expires-days` limits its life; `eta-api keys list` and `eta-api keys revoke <id>` show and end keys.
<!-- end check-after-merge -->

To check the whole path, with that key:

```bash
infra/smoke-test.sh http://127.0.0.1:8000 eta_REPLACE_WITH_YOUR_KEY
```

It adds one small task to the workspace.

## HTTPS

**With the included proxy.** Add your name to `infra/.env`:

```text
ETA_DOMAIN=eta.example.org
```

```bash
docker compose -f infra/docker-compose.yml --profile tls up --build -d
```

[Caddy](../infra/Caddyfile) gets and renews the certificate. Use `--profile tls` in every later `up`, `down` and
`logs` command, or add `COMPOSE_PROFILES=tls` to `infra/.env`.

To log the addresses of clients instead of the proxy's, set `ETA_FORWARDED_ALLOW_IPS=*` in `infra/.env`. The API then
believes `X-Forwarded-For` from anyone who can reach port 8000, which in this file is only the proxy and programs on
the machine itself. Leave it unset if other people can log in to the machine.
<!-- check-after-merge: the limit on failed logins -->
The server limits failed logins per client address. Behind a proxy whose headers it does not believe, all clients share
the proxy's address for that limit, which is a further reason to set this.
<!-- end check-after-merge -->

**With your own proxy**, it must:

- pass `GET /v1/stream` through **without buffering**, and keep it open: the server sends a heartbeat every 15 s, so
  a read timeout of 60 s is enough. The answer carries `X-Accel-Buffering: no`, which nginx honours;
- limit request bodies to about 4 MiB (the server only refuses larger ones that announce their length);
  <!-- check-after-merge: the server may count chunked bodies too; then also correct infra/Caddyfile -->
- terminate TLS, and pass the `Host` header.

For nginx, not tested in this repository:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 60s;
    client_max_body_size 4m;
}
```

If the stream cannot get through, the dashboard polls every 5 s instead, so a delayed dashboard can mean a buffering
proxy.

**The browser extension** sends only to servers named when it is built
(`ETA_SYNC_ORIGINS=https://eta.example.org make extension`), see [`extension.md`](extension.md#send-to-a-local-server).

## Secrets

| Secret | Where | Change it |
|---|---|---|
| Database password | `infra/.env`, readable by you only | `docker compose -f infra/docker-compose.yml exec postgres psql -U eta -c "\password eta"`, then the same value in `infra/.env`, then `up -d` |
| API keys | your clients; the database has hashes only | create a new one, move the clients, revoke the old one |
| TLS keys | the `caddy_data` volume | Caddy renews them |

PostgreSQL reads `ETA_POSTGRES_PASSWORD` **only when it creates the database**. Editing `infra/.env` alone breaks the
connection.

## Backup and restore

A backup is consistent while the server runs:

```bash
docker compose -f infra/docker-compose.yml exec -T postgres pg_dump -U eta -Fc eta > eta.dump
```

It contains everything in every workspace, including key hashes: store it as carefully as the database, and delete old
ones according to your retention rule. Data deleted on the server stays in older backups.

To restore, stop the API, replace the database and start it again. **This discards what the database holds now.**

```bash
docker compose -f infra/docker-compose.yml stop api
```

```bash
docker compose -f infra/docker-compose.yml exec -T postgres dropdb -U eta --force eta
```

```bash
docker compose -f infra/docker-compose.yml exec -T postgres createdb -U eta eta
```

```bash
docker compose -f infra/docker-compose.yml exec -T postgres pg_restore -U eta --exit-on-error -d eta < eta.dump
```

```bash
docker compose -f infra/docker-compose.yml start api
```

Try a restore before you need one.

## Upgrades

1. Read the [changelog](../CHANGELOG.md).
2. Back up (above).
3. Get the new version: `git pull`, or check out a release tag once there are any.
4. `make up` (with the proxy, `COMPOSE_PROFILES=tls` in `infra/.env`). Migrations run when the new API starts.
5. Check `docker compose -f infra/docker-compose.yml logs api` and run the smoke test.

Base images are pinned by digest in the [Dockerfile](../services/api/Dockerfile) and the
[Compose file](../infra/docker-compose.yml), so security updates of Debian, Python, PostgreSQL and Caddy arrive only
when the digests are changed. Check now and then:

```bash
docker buildx imagetools inspect python:3.12-slim
```

and replace tag and digest together. Do not move `postgres:16` to a new major version this way: that needs a dump and
restore.

## Rollback

If an upgrade fails, go back to the previous version **and** the backup taken before it: check out the old version,
restore the dump as above, and `make up`. Everything sent since the upgrade is lost.

`eta-api downgrade` can instead undo one migration at a time. Run it with the **new** version, because only that knows
the migration: `docker compose -f infra/docker-compose.yml run --rm api eta-api downgrade --revision -1`, then start
the old version. A downgrade drops the columns and tables the migration added, with what is in them. Migration
numbers of each release are in the changelog.

## Monitoring

| What | How |
|---|---|
| Alive | `GET /healthz` returns the version |
| Ready (database reachable, with its tables) | `GET /readyz`: 200, or 503 with the error's name |
| Container health | `docker compose ... ps`; the image checks `/readyz` every 15 s |
| Logs <!-- check-after-merge: the format of the access log --> | `docker compose ... logs api`: one access line per request, with client address and path. Limit their size in Docker's logging settings |
| Database size | `docker compose ... exec postgres psql -U eta -c "select pg_size_pretty(pg_database_size('eta'))"` |

There is no metrics endpoint. Alert on `/readyz`, on 5xx lines, and on free disk space.

## Keeping data small

<!-- check-after-merge: retention and deletion -->
Events and forecasts are kept until deleted. A retention period is set per workspace with an `admin` key, through
`PUT /v1/settings/retention` or the dashboard. The server applies it by itself, hourly unless
`ETA_RETENTION_INTERVAL_SECONDS` says otherwise. To apply it at once, or see what would go:

```bash
docker compose -f infra/docker-compose.yml exec api eta-api retention run --dry-run
```

`DELETE /v1/runs/{id}` removes one run, `eta-api workspace delete <id>` a whole workspace.
<!-- end check-after-merge -->

## Size of the machine

Only the measurements below exist. They were made on a development laptop (Apple M2, 8 GB), not on a server, with
synthetic data; details in [`STATUS.md`](STATUS.md) and [`dashboard.md`](dashboard.md#measured).

| Measure | Result |
|---|---|
| API memory with PostgreSQL, 0 → 50 live streams | 78 → 84 MB |
| Processor use when idle, 0 → 50 streams | 0.2% → 0.7% of a core |
| Storing one event, 50 streams, P95 | 7 ms |
| Event accepted until a stream has it, P95 | 31 ms in the same process, 490 ms from another process |
| Task forecast (SQLite, 1,000 to 2,000 history rows, 100 running tasks), P95 | 45 ms one client, 487 ms eight clients at once |
| Workflow forecast (20 steps, 1,000 history rows), P95 | about 100 to 220 ms one client, 295 to 950 ms four clients |
| Stored size of a workflow forecast, 20 steps | about 7 KB |

Forecasts are computed **one at a time per server process**, so more users who ask for forecasts need more processes:
set `WEB_CONCURRENCY` (uvicorn's number of workers) in the `api` service's environment. Limits on open streams and
<!-- check-after-merge: rate limits are per process --> request rates then apply to each process separately. Memory
of PostgreSQL, memory with long histories, and database growth per event have not been measured. A machine with 2
cores and 4 GB is a guess that leaves room for a small team, not a measurement.

## Troubleshooting

| Symptom | Cause and remedy |
|---|---|
| `set ETA_POSTGRES_PASSWORD in infra/.env` | No `infra/.env`; run `make up` or create it |
| API restarts; log says `password authentication failed` | The password in `infra/.env` differs from the one the database was created with |
| 401 `missing bearer API key` or `invalid API key` | No key, a mistyped one, or a revoked or expired one |
| 403 `local auth mode only accepts loopback clients` | `ETA_AUTH_MODE=local` cannot be used from another machine or container; use `api_key` |
| 413 | A request above 4 MiB; send smaller batches (at most 1,000 events) |
| 429 | Too many requests with one key, or too many failed logins; `Retry-After` says how long to wait (`ETA_RATE_LIMIT_PER_MINUTE`) <!-- check-after-merge --> |
| 503 from `/readyz` | The database is not reachable or was never migrated; the reason names the error |
| 503 `The dashboard has not been built` | `ETA_DASHBOARD_DIR` does not point to a built dashboard; the image has one |
| Dashboard updates only every few seconds | A proxy buffers `/v1/stream` |
| `/docs` is not there | The interactive documentation is offered in local mode only <!-- check-after-merge --> |
| Certificate errors with `ETA_DOMAIN=localhost` | Expected: that certificate is self-made. Use a real name |

## Without Docker

The same server runs on a machine with `uv`, Node 22 or newer and a PostgreSQL you manage yourself:

```bash
make setup web-setup dashboard
```

```bash
export ETA_AUTH_MODE=api_key ETA_DATABASE_URL=postgresql+psycopg://eta:PASSWORD@localhost:5432/eta
```

```bash
make migrate serve
```

`make serve` restarts on code changes and listens on this machine only. For service use, run
`uv run --no-sync eta-api serve --host 127.0.0.1 --port 8000` under your process manager, with the `PYTHONPATH` of the
Makefile, behind the proxy.
