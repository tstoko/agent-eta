# ADR 0007: M5 live API and dashboard

**Status:** accepted · **Date:** 2026-12-24

## Context
`TECHNICAL_SPEC.md` §7 to §9 and `PRODUCT_SPEC.md` §4C and §7 ask for live updates without Redis or Kafka and for a dashboard of real
data. This records how the open points were settled. Use and measurements: [`docs/dashboard.md`](../dashboard.md).

## Decisions

### Live API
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
   viewer. Without the parameter the old behaviour stays. New stored forecasts are not changes, which would feed back. A stored
   forecast *without* an estimate is reused at any age until something is reported in the workspace, because only that can turn it
   into an estimate.
6. **Snapshots always hold P10, P20, P50, P80 and P90**, whichever were asked for, and task snapshots also their assumptions and reasons.
7. **`tasks.end_reason`** marks tasks whose source lost sight of them. They are not listed as `open` and get no forecast
   (`end_not_observed`). As history they remain right-censored executions that lasted at least until their last event: neither
   left out nor counted as an ending. Before, they counted as still running, and as lasting longer and longer, for up to 24 hours.
8. **Whole runs are scored** in the calibration under the target type `workflow`.
9. **Local mode checks the Host header**, so that a web page whose name resolves to this computer cannot read the API.
10. **Open streams are limited** per process and per workspace, so that one workspace cannot take all of them.

### Dashboard
11. **The dashboard is served under `/dashboard/`** from the same origin with a strict content security policy: no inline code or
    styles, no foreign origin, no embedding.
12. **React and nothing else at run time.** Routing, data loading, graph layout and charts are small and specific enough to be
    written out. API types are generated from `docs/openapi.json`, and a test compares them.
13. **A state is never shown with an estimate that was made for another state.** States are read again at once after a change;
    the forecast follows. In between it says `Updating…`.
14. **The schedule table holds everything the graph shows**, so the graph is not needed to read a workflow with a keyboard, a screen
    reader or a narrow window.
15. **The key is kept in `sessionStorage`**, which ends with the tab. A shared cookie would need protection against requests from
    other sites and would outlive the tab.
16. **A hidden tab gives its stream back after 10 s**, because browsers allow about six connections per site.
17. **No conclusion from fewer than 30 finished forecasts**, the number the server uses for its confidence label.

## Deviations
- `GET /v1/stream` works without `workflow_id`, and can also follow a run or a task. The lists need the whole workspace.
- `TECHNICAL_SPEC.md` §1 lists the dashboard as a service of its own in Docker Compose. The API serves it, so that there is one origin
  and no CORS. **The image was not built here** (no Docker on the machine); its Node stage was repeated by hand, the rest is left to CI.
- `PRODUCT_SPEC.md` §7 has `Updated after tool completion`. The feed names the change that caused a new forecast instead.
- Stream messages have no `task_type` or times: a client reads those from the endpoints it shows.
- Keys can be revoked in the database only. Key management comes with M6.
