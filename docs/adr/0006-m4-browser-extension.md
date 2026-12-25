# ADR 0006: M4 browser extension

**Status:** accepted · **Date:** 2026-12-24

## Context
`TECHNICAL_SPEC.md` §2, §4 and §10 and `PRODUCT_SPEC.md` §4A, §5 and §7 fix what the extension does. This records
how the open points were settled. How to build, use and test it is in [`docs/extension.md`](../extension.md).

## Decisions

### What is recorded
1. **One visible response is one task; one conversation is one run.** The run id is the predictor's `group`, as in the
   live API. A regeneration is a new task, not a retry of the old one.
2. **`task_type` is `model_call`, `task_category` is `chat_response`.** A response can hide tool calls, which the page
   does not report. `browser_observed` keeps these durations apart from instrumented model calls.
3. **Time starts when the user sends** and the page confirms it, because that is the wait the user experiences. If only
   the page's change was seen, that moment counts, and `start_basis` says so. If the response was already running, there
   is no start, no duration and no estimate.
4. **An unverified ending has no canonical event, so none was invented.** The last event is `task_progress` with
   `status: "unknown"` and `attributes.end_reason`, dated at the last moment the response was seen in progress. The
   server keeps such a task open and treats it as censored; the local predictor gets it as `open`.
5. **No run events.** A conversation has no observable end, and a `run_started` would need an artificial task.
6. **Input size is not recorded.** Measuring it means reading the prompt. `numeric` and `categorical` features stay empty.
7. **Model label.** Only the text of the page's model control is read, and it is kept only if every word is a version
   or a known model word. Otherwise the name of a custom GPT, which the user wrote, could be stored as a model. A new
   product name is therefore unknown until the list is extended.
8. **Conversation identifiers are stored as salted SHA-256 hashes**, only to find a run again. They are never exported
   or sent. Run, task and event ids are random.

### When a response counts as finished
9. **Two kinds of evidence:** no sign of progress for 1.5 s, and finished controls at the newest answer. One of them
   alone gives `no_finish_evidence`. A stop needs the user's press; an error needs a new message without finished controls.
10. **A gap in observation voids the duration.** A gap is wall-clock time running ahead of the monotonic clock by more
    than 5 s, or no look at the page for 15 s (90 s in a hidden tab, whose timers browsers slow down to one a minute).
    A finish that appears within 3 s of showing a hidden tab again has no known time either.
11. **Leaving is not ending.** After navigation, reload, tab close or a browser restart the task stays open and is resumed
    if the conversation still shows it in progress. Both ends were then observed, so the duration is valid. If it has
    ended meanwhile, or is not seen for 24 hours (the server's limit), it becomes unknown.

### Architecture
12. **Adapters are data.** A site is a list of strategies per signal plus address rules. Reading, health and lifecycle are
    shared. Profiles live in the extension, as `TECHNICAL_SPEC.md` §1 allows.
13. **The detector runs in the content script, the truth is in IndexedDB.** The worker keeps nothing in memory that
    matters. It rebuilds every event from a list of allowed fields before storing it.
14. **The panel uses a closed shadow root** and plain DOM. React is only in the popup.
15. **Range P20 to P80.** P90 needs about nine comparable completions, P80 four, so this range is available with the first
    estimate. The panel states the definition. No confidence level above "low" or "not calibrated" is shown.

### Permissions and sync
16. **No website at installation.** Both sites are `optional_host_permissions`, and content scripts are registered only
    after the user allows a site.
17. **Sync reaches this computer, or servers named at build time** (`ETA_SYNC_ORIGINS`). *Limitation:* an address typed
    freely would need `https://*/*` among the optional permissions, which is the blanket pattern the specification rules
    out. There is no hosted service yet that would need more.
18. **The server key is in IndexedDB, not in `chrome.storage`**, because content scripts can read the latter by default.
    That is closed as well, but the key should not depend on it. No message returns the key, not even to the popup.
19. **Only responses that start after consent are sent.** Withdrawing deletes key and queue. Delivery stops after ten
    failures in a row, or at once if the key is refused, until the user retries.
20. **The API needed no change.** Requests from the worker with a granted host permission are not subject to CORS.

### Unverified live sites
21. Both adapters are marked `verifiedOnLiveSite: false` in code, panel, popup and documentation until the checklist in
    [`docs/extension-smoke-test.md`](../extension-smoke-test.md) has been completed. All fixtures are synthetic.
22. **The page-structure capture can only output words from a fixed list.** Selecting what to remove would fail on the first
    unforeseen place; selecting what to keep cannot. The cost is that unknown labels appear as `?`.

## Deviations
- `TECHNICAL_SPEC.md` §10 asks to show UI only when site adaptation is verified. Until the manual test the panel is
  shown with a visible "not verified on the live site", because the test itself needs it.
- `PRODUCT_SPEC.md` §7 gives `Confidence: Medium` as an example. It needs calibration, which the extension does not have.
