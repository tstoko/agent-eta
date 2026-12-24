# Security review

**Date:** 2026-12-24 · **Scope:** the whole repository as of milestone M6 · **By:** the coding agent that wrote the data control part of M6.
It is not an independent audit and not a penetration test, and nobody else has checked it. The service has never been deployed.

"Tested" names an automated test. "Read" means that the code was read, without a test.

## What there is to protect

- **Timing data of a workspace:** when somebody worked, with which models, tools and agents, under names they chose. This can be sensitive
  without any content.
- **Content that must not be here at all:** prompts, answers, tool input and output.
- **API keys**, and the browser sessions of ChatGPT and Claude next to which the extension runs.
- **Rights:** public data only for the uses it was approved for; workspace data only for that workspace.

## Who could attack it

| who | could try | main defence |
|---|---|---|
| Somebody on the network without a key | Read data, exhaust the server | Authentication before anything else, size and rate limits |
| Another workspace | Read, change or infer data across workspaces | The workspace comes from the key only; same answer for "not yours" and "does not exist" |
| A stolen key of an agent | Delete or copy everything | Scopes: it can only send and read. Expiry, revocation |
| A website the user visits | Reach a server in local mode on the user's computer | Checks of address, `Host` and `Origin` |
| The observed page itself | Get into the extension | Isolated script, no secrets there, checked messages |
| A client that is wrong or hostile | Store content, or values that break reading | Validation at every level |
| A public data set | Smuggle content or people's data in | Named fields only, quarantine, pinned hashes |
| Whoever operates the server | Everything | **None.** They can read the database. The dashboard says so |

## Checklist

### Access
| point | state | evidence |
|---|---|---|
| Every route refuses: no key, unknown, revoked and expired key, wrong scope | tested | `test_authorisation.py::test_refused`. The routes are read from the application; one that is not listed fails |
| No route shows, changes or confirms anything of another workspace | tested | `test_another_workspace`, with a dump of all tables before and after |
| A route without a scope cannot be added by mistake | tested | `test_a_route_without_a_scope_stops_the_application` |
| A client cannot name its workspace | tested | `test_client_workspace_id_is_not_authority` |
| Keys: 256 random bits, only a digest stored, shown once, never listed or logged | tested | `test_keys.py`, `test_no_key_material` |
| A key works only as a header | tested | `test_refused` sends it in the address |
| A revoked key ends open streams | tested | `test_a_revoked_key_ends_the_stream` |
| Local mode: this computer only, no websites, no proxy | tested | `test_local_mode` |

### Data control
| point | state | evidence |
|---|---|---|
| A deleted run is gone from every table, and overwritten in SQLite files | tested | `test_erasure.py` |
| It stays gone: late events, simultaneous events and forecasts, resumed clients | tested | `test_erasure_races.py` on PostgreSQL, `dashboard.spec.ts` |
| A deleted workspace leaves nothing, in any table that names a workspace | tested | `test_deleting_a_workspace_removes_everything_of_it` |
| Retention deletes nothing by default and never an open run | tested | `test_retention.py` |
| The export is complete, can be sent back, and holds no keys and nothing of others | tested | `test_export.py` |
| Withdrawn sources and permissions reach every snapshot and evaluation | tested | `test_rights.py` |
| Nothing is pooled across workspaces | tested | `test_workspace_records_are_never_pooled`, `test_forecasts_never_use_or_reveal_another_workspace` |

### Input, output and logs
| point | state | evidence |
|---|---|---|
| Content is refused at every level of attributes and in every spelling | tested | `test_content_is_refused_at_every_level_and_in_every_spelling` |
| Nothing accepted makes data unreadable or stops forecasts | tested | `test_no_answer_is_broken_by_what_was_accepted`, and trials with 30 hostile inputs on both databases |
| Size limit, also for bodies that do not announce their size | tested | `test_size_limit_of_bodies`, on a raw connection |
| Rate limits with `Retry-After` | tested | `test_requests_per_key`, `test_failed_attempts_are_slowed_down_without_locking_others_out` |
| One workspace cannot occupy the server with forecasts | tested | `test_forecasts_of_one_workspace_do_not_stop_the_others` |
| Logs hold no key, identifier from an address, event content or text of an exception | tested | `test_nothing_personal_in_the_log_of_a_real_server`, started as the container does |
| Errors say nothing about other workspaces or the inside | tested | `test_unexpected_errors_say_nothing` |
| SQL injection | read | Only bound parameters; `LIKE` patterns are escaped |
| Paths outside of the dashboard's files | tested | `test_only_files_with_a_hash_in_their_name_are_kept_for_long` |
| Scripts injected into the dashboard | read, partly tested | React escapes; the policy allows no inline or foreign code. Browser tests fail on any violation |

### Extension, SDK and supply chain
| point | state | evidence |
|---|---|---|
| No website at installation, no blanket host access, no remote code | tested | `apps/extension/tests/manifest.test.ts` |
| Pages cannot reach history, settings or the server key | tested in part | `src/background/index.ts` checks the sender of each message; `background.test.ts` |
| Nothing is sent without consent; the key does not follow a redirect | tested | `sync.test.ts`; the SDK refuses redirects as well |
| Behaviour on the real sites | **not verified** | Never tried there, see [`extension-smoke-test.md`](extension-smoke-test.md) |
| No secrets in the repository | searched | Patterns of common keys: only test values |
| Known vulnerabilities in dependencies | partly | `npm audit` for run-time packages: none on 2026-12-24. Python packages were not checked in this review |

## Found in this review

### Fixed
| | problem | effect before |
|---|---|---|
| 1 | Content names were only checked at the top level of attributes | `{"extra": {"prompt": "…"}}` stored a prompt |
| 2 | Token counts had no upper limit | One event with a huge number made the forecasts of **every** task of its type in the workspace fail with 500, permanently |
| 3 | Half a Unicode character was accepted | SQLite: the run's history could not be read any more |
| 4 | NUL characters, numbers and times outside the database's range | 500 instead of 422, so clients sent them again and again |
| 5 | Bodies without `Content-Length` had no limit; bodies were read before authentication | Anybody could fill the memory: 150 MB sent without a key took the server from 106 to 337 MB, now nothing |
| 6 | After a refusal the connection stayed open | A client without a key could go on uploading for ever |
| 7 | Forecasts waited for each other on the shared worker threads | About 40 requests with a `read` key stopped the server for all workspaces, including signing in |
| 8 | uvicorn's log had complete addresses; database errors quoted SQL parameters | Identifiers and event content in the log |
| 9 | Validation errors repeated what was sent | Content in error messages and in whatever stores those |
| 10 | Local mode took requests from any website with a simple `POST`, and through a proxy on the same computer | See note |
| 11 | Two batches could report one task in two runs at the same moment | The task was derived from events of both |
| 12 | A parser error quoted the source | Text of a data set on the console |
| 13 | A revoked, rejected or removed source kept its snapshots valid | Evaluations went on using it |
| 14 | An open dashboard page went on showing a run that no longer existed | Deleted data stayed on the screen |
| 15 | `/docs` loaded scripts from a CDN on every server | Foreign code on the server's origin |

*Note on 10:* the installed FastAPI already refuses JSON without its content type, so a website could probably not store events. That was a
default of a library, not a decision here. Requests that only read were answered, but browsers do not show the answer to another site.

### Open, in parts of the repository that belong to the packaging session
| | problem | minimal case | severity |
|---|---|---|---|
| A | The container runs as root | `services/api/Dockerfile` has no `USER` | medium |
| B | The CI workflow does not limit its token, and actions are pinned by tag, not by commit | `.github/workflows/ci.yml` has no `permissions:` | medium |
| C | The SDK sends the key over plain `http` to other computers, with a warning only | `Client("http://eta.example", api_key="k")` | low |
| D | The SDK ignores `Retry-After` and gives up after four attempts in 1.4 s, so a rate limit loses events | A server that answers 429 with `Retry-After: 5`: `dropped_undelivered` | low |
| E | The mapper accepts extra attributes that the server refuses, and the event is lost | `MappingConfig(extra_attributes=("app.response",))` | low |
| F | A content script can ask for the forecast of a task of the other site | `page/forecast` does not compare the site. It needs the task's random id. Read, not run | low |

These were found in this branch. The packaging session may have changed them meanwhile.

## Open risks

1. **No person behind a key.** Access belongs to keys. Who used one is not known, and there are no accounts, roles or second factors.
2. **Names are stored as sent.** A run id, agent name or category can hold personal text. The server refuses content by name and
   length, not by meaning: 900 characters of a prompt in an attribute called `note` are stored.
3. **Limits are per process, and there is no quota for storage.** An `ingest` key can fill the disk within its rate. A `read` key adds a
   snapshot per forecast. Use a proxy with limits of its own, and a retention period.
4. **Three workspaces together can still use up all places for slow requests.** The others then wait up to 10 seconds and get 429; everything else goes on.
5. **Behind a proxy all clients share one address** unless uvicorn is told to trust it (`FORWARDED_ALLOW_IPS`). Somebody guessing keys can
   then cause 429 for a client whose key this process has not seen yet, for example after a restart. Trusting every address lets
   clients invent theirs.
6. **Local mode must never be behind a proxy.** One that adds no header of its own cannot be told apart from a local program.
7. **No TLS and no encryption at rest here.** Both are left to the proxy, the database and the disk.
8. **Deletion does not reach copies:** backups, exports, replicas. On PostgreSQL the old rows are only overwritten after `VACUUM`.
9. **The digest of a deleted run's id can be tested** by somebody who has the database and guesses the id.
10. **Runs of crashed agents are kept** by retention, because nobody reported their end.
11. **Whoever has database access can do anything**, and changes made there are not recorded. Exports, deletions and settings made
    through the API are only in the log.
12. **A slow sender is not cut off.** uvicorn has no time limit for request bodies; a proxy has.
13. **In local mode `/docs` still loads scripts from a CDN**, on the same origin as the data. Do not open it if that matters.
14. **The extension stores its history unencrypted** in the browser profile.

## Repeat it

```bash
uv run pytest services/api packages/data_pipeline packages/data_sources packages/schemas
```

Set `ETA_TEST_DATABASE_URL` to an empty PostgreSQL database for the tests of simultaneous access; on SQLite they are skipped.
Report vulnerabilities to the repository's owner in private, not as a public issue.
