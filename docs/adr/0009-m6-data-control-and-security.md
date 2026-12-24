# ADR 0009: M6 data control and security

**Status:** accepted · **Date:** 2026-12-24

## Context
`TECHNICAL_SPEC.md` §8, §9 and §13, `PRODUCT_SPEC.md` §8 and §13 and `DATA_INGESTION.md` §5 ask for export, deletion, retention,
scoped access and rights that reach the data derived from a source. This records how the open points were settled. Threats, evidence and
open risks: [`security-review.md`](../security-review.md). File format: [`export-format.md`](../export-format.md).

## Decisions

### Access
1. **Three independent scopes per key:** `ingest`, `read` and `admin`. `admin` does not include the others, so an agent's key cannot
   delete and a key for deleting cannot be used to read tasks. Every valid key may ask `GET /v1/session` what it is.
2. **Existing keys keep `ingest` and `read`**, which is all they could do before. Exporting and deleting did not exist, and a key in an
   agent's environment must not gain them through an upgrade. A downgrade revokes keys that were narrower or limited in time, because
   the older server would give them more.
3. **Authentication happens before routing and before the body is read**, for everything below `/v1/`. Before, a caller without a key
   could make the server read and parse 4 MB. A route also names its scope, and the application does not start if one does not.
4. **Last use is stored to the hour**, with at most one write per key, hour and process.
5. **Keys are managed on the command line only.** An HTTP endpoint would let a stolen `admin` key make itself permanent.

### Deletion
6. **A deleted run does not come back.** A digest of its id is kept, and events that arrive later are not stored. Clients with a queue
   would otherwise restore half of it a moment later. *Consequence:* later answers in a deleted browser conversation are not stored
   either, and an export cannot restore the run into the same workspace.
7. **Such events are answered with `conflict`, one by one, and the rest of the batch is stored.** Refusing the batch would make clients
   repeat it. A new status would stop the browser extension, which takes any status it does not know for a refusal. `discarded` counts them.
8. **Locks:** whoever writes about a run first holds its row with `FOR KEY SHARE`; a deletion takes it `FOR UPDATE`. The mark that the
   run is deleted is committed first, because PostgreSQL lets new weak locks pass a waiting strong one, and agents that report all the
   time would keep the deletion waiting for ever.
9. **Clients are told to load everything again** (`truncated`). What is gone cannot be named after a resume without keeping its name.
   No forecast from before a deletion is reused.
10. **Forecasts of other runs that name a deleted task are deleted.** Events of other runs that name it stay: they are what that
    run reported. The answer says how many runs those are. Counts in earlier forecasts that included the run as history also stay.
11. **The declared graph stays**, because it describes every run of the workflow.
12. **A workspace is deleted on the command line**, keys first and the workspace last, so an interrupted deletion can be repeated.

### Retention
13. **Nothing is deleted unless a workspace sets a period.** Events and runs share one, forecasts have their own.
14. **The server's clock counts**, from the last event received. A client's wrong clock must neither delete a run at once nor keep it for ever.
15. **Open runs are never deleted.** Open is a run that reported its beginning and no end, or that has a task not known to have ended.
    A browser conversation reports neither, so it expires. *Consequence:* the run of an agent that crashed stays until somebody deletes
    it. The preview and the report count these.
16. **No mark is kept for expired runs**, unlike for deleted ones: a conversation that goes on after a long pause is new information.
17. **A lease in the database** gives the hourly check to one server process. Correctness does not depend on it, since every batch
    locks what it deletes.

### Export
18. **One JSON object per line, from one consistent view of the database, with a last line that says it is complete.** Events come
    without the workspace id, so they can be sent to any workspace. API keys are left out entirely.

### Use of data for training
19. **Permission is a record of its own**, off by default, tied to the version of the text that was agreed to. Nothing uses it. It is
    asked for where records are put into a snapshot and where a snapshot is read, which are the only places that could pool data.
20. **Withdrawing a source counts at once and against the catalogue**, until that has a new review. Snapshots and evaluations that contain
    it become invalid as a whole, because they are content-addressed and nothing can be taken out of them. Their rows stay as a record.
21. **Rights are checked again whenever a snapshot is read**, so a forgotten `sources sync` does not matter.

### Hardening
22. **Limits are per process.** 1,200 requests a minute and key, 30 failed attempts a minute and address. Keys that worked before are exempt
    from the second, so that somebody guessing behind the same proxy does not lock everybody out.
23. **At most 8 slow requests per workspace and 24 in all occupy a worker thread.** Others wait without one, for up to 10 seconds, and then
    get 429. Forecasts are computed one at a time, and those that wait used to occupy all threads, so one workspace could stop the
    server for everybody.
24. **Logs are JSON lines with fixed texts.** Requests are logged by route pattern, exceptions by type and place, never by their text. uvicorn's
    own access log is switched off, also when the container starts uvicorn directly.
25. **Attributes are checked at every level**: content names in any spelling, text over 1,000 characters, and values that a
    database or JSON reader cannot hold are refused.
26. **Interactive API pages exist in local mode only.** They load scripts from a CDN. `/openapi.json` stays.

## Deviations
- `DELETE /v1/runs/{id}` deletes at once instead of "under retention policy" (`TECHNICAL_SPEC.md` §8).
- Added beyond the specification: `GET /v1/stored`, `GET /v1/settings/retention/preview`, `/v1/settings/shared-training`, `eta-api shared-training`.
- `users` and `memberships` still do not exist: access belongs to keys, not to people.
- Encryption at rest is left to the database and the disk. No content is stored that `TECHNICAL_SPEC.md` §9 would require it for.
