# ADR 0007: M5 live API and dashboard

**Status:** in progress · **Date:** 2026-12-24. The backend below is implemented and tested. The dashboard is not.

## Decisions
1. **Change numbers instead of a queue.** Every writing transaction takes the next number of its workspace as its last step and
   stamps the runs, tasks and workflows it touched. The workspace row is locked from there to the commit, so numbers follow commit
   order and "everything above N" misses nothing, on PostgreSQL and SQLite and with several server processes. Writers of one
   workspace wait for each other's commit, nothing longer.
2. **One watcher per process** reads the numbers for all its streams, on a thread of its own, only while somebody listens. Commits of
   the same process are announced at once; others are found by polling (0.5 s).
3. **Messages carry the present state, not every step.** Bursts are combined; resuming with `Last-Event-ID` works however old
   the number is. `GET /v1/changes?since=` is the polling fallback.
4. **A stopping server ends its streams on the signal**, because a server waits for open responses before it shuts down.
5. **Live views share snapshots.** `GET /v1/workflows/{id}/forecast?max_age_seconds=` and `POST /v1/tasks/forecasts` reuse a stored
   forecast that is young enough if nothing was reported since. So there is one snapshot per change and per age limit, not one per
   viewer. Without the parameter the old behaviour stays. New stored forecasts are not changes, which would feed back.
6. **Snapshots always hold P10, P20, P50, P80 and P90**, whichever were asked for, and task snapshots also their assumptions and reasons.
7. **`tasks.end_reason`** marks tasks whose source lost sight of them. They are not `open`, get no forecast (`end_not_observed`), and count
   as history only up to their last event. Before, they counted as still running for up to 24 hours.
8. **Whole runs are scored** in the calibration under the target type `workflow`.
9. **Local mode checks the Host header**, so that a web page whose name resolves to this computer cannot read the API.
10. **The dashboard is served under `/dashboard/`** from the same origin with a strict content security policy.
