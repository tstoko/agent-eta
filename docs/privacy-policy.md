# Privacy policy: Agent ETA

> **Draft for the operator to complete.** The blanks in square brackets must be filled in before this is published.
> It describes what the code in this repository does. It is not legal advice.
>
> - **Operator:** [OPERATOR NAME: to be filled in by the owner]
> - **Contact:** [CONTACT ADDRESS: to be filled in by the owner]
> - **In force from:** [DATE: to be filled in on publication]

This covers two things:

1. the **Agent ETA browser extension** for ChatGPT and Claude, and
2. the **Agent ETA server** that you, or your organisation, run yourselves. Python programs send data to it through
   the SDK, the OpenTelemetry mapper or the OpenAI Agents SDK processor.

There is no Agent ETA cloud service. The software contains no analytics, no advertising and no crash reporting, and it
sends nothing to its authors.

## The browser extension

### What it looks at

Only on `chatgpt.com` and `claude.ai`, and only after you allow that site in the extension's popup. There it looks at
the page's controls and structure: whether a message box, a send or stop button, an answer and an error notice exist,
how many turns the conversation has, and the text of the model selector. To notice that you sent or stopped a request
it listens for clicks and for the Enter and Escape keys.

It does **not** read your messages, the answers, conversation titles, file names or account details, and it does not
record what you type. It does not read cookies or network traffic. It never clicks, types or changes anything on the
site apart from showing its own panel.

### What it stores on your device

| Data | Purpose |
|---|---|
| For each response: start and end time, how it ended, how long the page was visible, the site, the model name shown (if it is a recognised one), its position in the conversation, extension and adapter versions, random identifiers | To time responses and to estimate from your own past ones |
| The first estimate shown for a response | To show you how often the estimate was right |
| A salted SHA-256 hash of the conversation's identifier | To recognise the same conversation again. The identifier and the page address themselves are not stored |
| Whether each site's page was recognised | To tell you when detection is broken |
| Your settings, and if you use a server: its address, the time you agreed, and the key you entered | To do what you set |

This is kept in the browser's storage for the extension (IndexedDB and `chrome.storage.local`). The extension does not
encrypt it itself. Anyone who can use your browser profile or read its files can read it. No conversation text is in it.

There is **no time limit**: history stays until you delete it or remove the extension.

### What leaves your device

**Nothing, unless you turn on "Send to a server".** It is off when you install. To turn it on you enter the address of a
server, tick that you agree, and give the browser permission for that server.

Then, for each response that **starts afterwards**, the extension sends that server the fields in the first row of the
table above. It never sends messages, titles, addresses, attachments, account details, the conversation hash or earlier
history. Sending works only to a server on your own computer, or to `https` servers named when the extension was built.
Whoever runs the server you choose sees this data together with the network address your request came from.

Turning it off deletes the stored key and anything still waiting to be sent. **It does not delete what the server
already has.** Delete that on the server.

### Your choices

- **See it:** the History tab, and **Settings → Export as JSON**, which gives you every stored event and response.
- **Delete it:** one response in History, or all of them in Settings. Deleting all also forgets the conversations and
  their hashes. Deleting a single response keeps the conversation's hash.
- **Stop observing a site:** **Turn off** next to the site. History already stored stays until you delete it.
- **Remove everything:** uninstall the extension. The browser then deletes its storage.
- **Page structure capture:** a troubleshooting button in Settings that records which elements a page has, with words
  outside a fixed list replaced by `?`. Nothing is sent. You decide whether to save the file and whom to give it to.

### Browser permissions

| Permission | Use |
|---|---|
| `storage` | Keep your settings |
| `scripting` | Start the timing script on a site you have allowed |
| `alarms` | Once an hour close responses that were never seen again; once a minute send what is waiting, if you use a server |
| Access to `chatgpt.com`, `claude.ai` | Optional, asked for one by one, to time responses there |
| Access to `127.0.0.1`, `localhost` or a server named at build time | Optional, only for "Send to a server" |

### Chrome Web Store user data policy

The use of information received from Chrome APIs adheres to the Chrome Web Store User Data Policy, including the
Limited Use requirements. The data is used only to time responses and estimate how long they take. It is not sold,
not used for advertising or credit decisions, and not read by the extension's authors, who never receive it.

## A server you run

Whoever runs the server is responsible for the data on it. If that is your employer or a team, ask them for their
rules.

### What it stores

- **Events** as they were sent: ids, event type, times, source, provider, model, task type and category, workflow,
  agent and tool names, input sizes and token counts where sent, progress, dependencies, and for failures the error's
  type name. The clients in this repository never send prompts, answers, tool arguments, results or error messages.
  The OpenTelemetry file import copies an attribute of yours only if you name it with `--keep`, and only a number, a
  flag or a short value without spaces.
- **Derived records:** runs, tasks, dependencies, declared workflow graphs, and every forecast it computed.
- **Access data:** workspace names, key labels and a hash of each key. Keys themselves are shown once and not stored.

**Text that your own programs put into names is stored as sent.** The server rejects attributes with a fixed list of
content field names such as `prompt`, `messages` or `response`, at every level, and attribute text over 1,000
characters. It does not understand what a value means: a task name, category, model name or custom attribute can contain
anything shorter that you write there. Do not put content or personal data into them.

### Logs

The server writes one line per request: a request id, the method, the route (without the ids in it), the status, the
duration, and the workspace and key number. It does not log the client's address or what was sent. The lines go to the
process's output; how long they are kept depends on how the server is run. Your reverse proxy keeps its own logs, which
usually do contain addresses and paths.

### Who can read it

Anyone with a key that may read a workspace can read that workspace's data, and nothing of another workspace. Keys can
be limited to the scopes `ingest`, `read` and `admin` and can expire.
Anyone with access to the database or its backups can read everything. The server does not encrypt the database itself.

In **local mode** (`ETA_AUTH_MODE=local`) there are no keys: every program on that computer can read and write. The
server then accepts only requests from the computer itself.

### Keeping, exporting and deleting

- **Retention:** data is kept until it is deleted, or for as long as the workspace's retention setting says
  (`GET` and `PUT /v1/settings/retention`). The server deletes what is past it at regular intervals, hourly by default;
  `eta-api retention run` does so at once. Runs that were never reported as ended are kept, also those of programs that
  crashed.
- **Export:** `GET /v1/export` gives the whole workspace.
- **Delete one run:** `DELETE /v1/runs/{id}`. **Delete a workspace:** `eta-api workspace delete <id>`.
- Copies in your backups remain until those backups are deleted.

### Sharing

The server sends nothing to anyone on its own. It does not combine data of different workspaces to make forecasts. A
workspace can record whether its operator may ever do so; without a recorded yes the answer is no, and this version does
not use anyone's data that way.
The interactive API documentation, offered only in local mode, loads its page assets from a public content delivery
network, so opening it contacts that network.

In the dashboard the key you enter stays in that browser tab until it is closed. The chosen theme and time zone are
kept in the browser. It sets no cookies and loads nothing from other servers.

## Changes

A change in what is collected or sent is described here before it takes effect. If the extension ever needs a new
agreement for sending data, it asks again.

---

## Appendix: where each statement comes from

For maintainers. Check these when the code changes.

| Statement | Code | Test |
|---|---|---|
| Sites only after you allow them | `apps/extension/scripts/manifest.mjs`, `src/background/index.ts` (`arrangeSites`) | `tests/manifest.test.ts`, `tests/e2e/extension.spec.ts` "nothing is observed before the user allows a site" |
| Reads controls and structure, only the model selector's text | `src/adapters/reading.ts` (the only `textContent` read) | `tests/adapters.test.ts`, `tests/e2e/extension.spec.ts` "nothing readable is stored, exported or captured" |
| Listens for clicks, Enter and Escape only | `src/adapters/browserAdapter.ts` (`#onClick`, `#onKey`) | `tests/adapters.test.ts` |
| Never clicks or types, no network in the page script | `src/adapters`, `src/content` | `tests/manifest.test.ts` "the content script has no network access and cannot act on the page" |
| Exactly these fields are stored or sent | `src/core/events.ts` (`sanitizeEvent`), `src/core/tasks.ts` | `tests/events.test.ts`, `tests/background.test.ts` |
| Model names only from a list of known words | `src/core/modelLabel.ts` | `tests/events.test.ts` |
| Salted hash, no identifier or address | `src/background/service.ts` (`#conversationHash`) | `tests/background.test.ts` "the site's identifier is stored nowhere" |
| Settings not readable by page scripts; key in IndexedDB | `src/background/index.ts`, `src/storage` | `tests/sync.test.ts` "the key is not part of the settings that content scripts could read" |
| No retention limit in the browser | `src/storage/indexeddb.ts` (nothing removes old records) | none |
| Sending is off by default and needs consent and permission | `src/background/sync.ts`, `src/popup/Sync.tsx` | `tests/sync.test.ts`, `tests/e2e/sync.spec.ts` |
| Only loopback or servers named at build time, `https` | `src/background/sync.ts` (`parseEndpoint`), `scripts/manifest.mjs` | `tests/sync.test.ts`, `tests/manifest.test.ts` |
| Turning it off deletes key and queue | `src/background/sync.ts` (`turnOff`) | `tests/sync.test.ts` "turning it off deletes key, address and queue" |
| Only responses that start after consent | `src/background/service.ts` (`#append`) | `tests/e2e/sync.spec.ts` |
| Export and deletion | `src/background/service.ts`, `src/storage/indexeddb.ts` | `tests/background.test.ts`, `tests/e2e/extension.spec.ts` "history, settings and deletion" |
| Capture keeps only listed words | `src/adapters/diagnostics.ts` | `tests/diagnostics.test.ts` |
| No analytics or other requests | the only `fetch` in `src` is `background/sync.ts`; the manifest's content security policy limits connections | `tests/manifest.test.ts` |
| Server stores the validated event | `services/api/src/eta_api/ingest.py`, `models.py` | `services/api/tests/test_api.py` "ingest persists derived rows" |
| Content field names and long text are rejected, the meaning of values is not judged | `packages/schemas/src/eta_schemas/events.py` (`CONTENT_ATTRIBUTE_KEYS`, `MAX_ATTRIBUTE_TEXT`) | `packages/schemas/tests/test_events.py` "rejections", `services/api/tests/test_api.py` "schema rejection is atomic" |
| Keys are stored as hashes | `services/api/src/eta_api/auth.py`, `models.py` (`ApiKey`) | `services/api/tests/test_api.py` |
| Workspaces are separated | `services/api/src/eta_api/auth.py` and every route | `test_api.py` "no cross tenant reads", `test_workflows.py` "every endpoint is scoped to the workspace" |
| Local mode only from this computer | `auth.py` (`get_principal`) | `test_api.py` "local mode is loopback only", `test_listing.py` "local mode refuses foreign host names" |
| Access log without addresses, ids or content | `services/api/src/eta_api/logs.py`, `web.py` | `services/api/tests` "nothing personal in the log of a real server" |
| No outbound requests from the server | only `packages/data_pipeline/src/eta_data_pipeline/cache.py` downloads, and only for `eta-data fetch` | none |
| Dashboard storage and content security policy | `apps/dashboard/src/App.tsx`, `services/api/src/eta_api/web.py` | `apps/dashboard/tests/e2e/dashboard.spec.ts` |
| SDK and mappers send metadata only | `packages/py_sdk/README.md`, `packages/otel_mapper/src/eta_otel/mapping.py`, `universal_eta/integrations/openai_agents.py` | their tests |
