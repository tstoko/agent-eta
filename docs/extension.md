# Browser extension

Times responses in ChatGPT and Claude and estimates the remaining time from your own history, on your device. No account
or server is needed.

> **Not verified on the live sites.** Both adapters were written from public knowledge of the pages and tested on synthetic
> pages only. They may not recognise the real ones. The check to do is [`extension-smoke-test.md`](extension-smoke-test.md).

## Build and load

Node 22 or newer. From the repository root:

```bash
make web-setup
```

```bash
make extension
```

Then in Chrome (version 120 or newer):

1. Open `chrome://extensions` and turn on **Developer mode** (top right).
2. **Load unpacked** and choose `apps/extension/dist`.
3. Click the Agent ETA icon and press **Allow** next to a site. Chrome asks for that site only.
4. Open or reload a chat and send a message.

After changing code, run `make extension` again and press the reload arrow on the extension's card.

## What it shows

| | |
|---|---|
| ![Panel with an estimate](images/extension/panel-estimate-light.png) | ![Panel without enough data](images/extension/panel-no-data-light.png) |
| Range, evidence, definition and source | Fewer than about five comparable responses |
| ![Finished](images/extension/panel-finished-light.png) | ![Page not recognised](images/extension/panel-not-recognised-dark.png) |
| Duration and the estimate given before | Broken adapter: timer and warning only |
| ![Popup at first start](images/extension/popup-first-start.png) | ![History](images/extension/popup-history-light.png) |
| Nothing is allowed at installation | History, with deletion of single responses |

The pages in these pictures are the synthetic test pages. All pictures: [`images/extension`](images/extension/).

- **Range:** 20th to 80th percentile of the remaining time, if this response completes. About 6 in 10 comparable responses
  end inside it. It is computed by `packages/local_predictor` ([algorithm](predictor.md)) and is not calibrated.
- **History:** your own finished responses on this device. Those from the same conversation, model and site count more.
- **`Finish time not verified`:** the end was not observed, for example because the computer slept, the tab was closed, or
  the page gave no clear sign. Such a response is never used as a duration.

## What it stores and sends

| Stored in the browser | Never read, stored or sent |
|---|---|
| Start and end time, how it ended, visible time, site, visible model label, position in the conversation, versions, random ids | Prompts, answers, titles, file names, account details |
| A salted hash of the conversation's identifier, to recognise it again | The identifier or address itself |

Nothing leaves the device unless you turn on **Send to a server** in the settings. That shows what is sent and where, asks for
agreement and then for the browser's permission for that server. The hash stays local in any case.

The popup exports everything as JSON and deletes single responses or all of them. Deleting does not reach a server that
already received events.

If the same conversation is open in two tabs, only the tab that sent the request reports it. When that tab is closed first, the
end stays unknown.

**Not possible by design:** seeing hidden tool calls, tokens or the real model behind a label; timing responses in other
browsers or apps; acting on the page.

## What the adapters declare

| | ChatGPT | Claude |
|---|---|---|
| Address | `https://chatgpt.com` | `https://claude.ai` |
| Capabilities | `run_start`, `run_finish`, `model_identity` (visible label) | same |
| Version | 0.1.0 | 0.1.0 |
| Verified on the live site | **no** | **no** |

Labels are matched in English. With another interface language only test ids and structure are left, and the adapter may
report itself as degraded or broken.

`degraded` means something was found only by a fallback, or finishes cannot be verified. `broken` means the message box or the
conversation was not found for 10 seconds, or a response was requested but never seen in progress.

## Send to a local server

```bash
ETA_AUTH_MODE=local ETA_DATABASE_URL=sqlite:///./.data/extension.db make migrate
```

```bash
ETA_AUTH_MODE=local ETA_DATABASE_URL=sqlite:///./.data/extension.db make serve
```

In the popup: **Settings → Send to a server → Set up…**, address `http://127.0.0.1:8000`, no key. Your own server at another
address has to be named when building, as `https://host` without a port:

```bash
ETA_SYNC_ORIGINS=https://eta.example.org make extension
```

<!-- check-after-merge -->
With a server that asks for a key, give the extension a key with the `ingest` scope only: it sends events and reads
nothing.
<!-- end check-after-merge -->

A response with an unknown end stays `running` on the server, dated at its last event, because the event schema has no
unknown ending.

## Tests

| Command | What it does |
|---|---|
| `make web-check` | Lint, types, build, then unit tests: detector, both adapters on synthetic pages, storage across worker restarts, leakage, sync, permissions of the built manifest |
| `make extension-test` | Loads the built extension in Playwright's Chromium against locally served synthetic pages; also delivers events to a real `eta-api` and compares the stored states |
| `npm run screenshots -w @agent-eta/extension` | Renews the pictures |

`make extension-test` needs `make setup` and once `npx playwright install chromium --no-shell`. The site addresses are mapped to a
local server in the test browser only, and that browser can reach nothing else.

One thing no automated test covers: Chrome's own permission question. The browser tests use a copy of the build in which the
optional permissions are granted from the start. One test uses the build as it is and checks that nothing is observed.

## Repairing an adapter

1. In the popup: **Settings → Page structure for troubleshooting**, once while a response is running and once afterwards.
2. The file contains element names, roles, states and masked labels. Words that are not in a fixed list appear as `?`, numbers as
   `#`. `matches` says which strategy found an element.
3. Change the strategies in `apps/extension/src/adapters/chatgpt.ts` or `claude.ts`, raise `adapterVersion`, and rebuild the
   synthetic page in `tests/fixtures/fakeSite.js` to match what was captured.

## Layout

```text
apps/extension/src/
  core/        detector, events, tasks, wording: no browser API, no site names in the rules
  adapters/    site profiles, page reading, health, the observer, page-structure capture
  content/     content script, panel, delivery to the worker
  background/  worker logic, sync, browser wiring
  storage/     IndexedDB store and settings
  popup/       React popup
```
