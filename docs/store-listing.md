# Chrome Web Store listing

**Nothing has been submitted.** This is the material for the owner to use once the blockers below are cleared. The
Chrome Web Store pages it relies on were read on 2026-12-24; they show no "last updated" date, so read them again
before submitting.

## Before anything is published

| # | Blocker | Who |
|---|---|---|
| 1 | Do the [smoke test on the live sites](extension-smoke-test.md). Neither adapter has been tried on ChatGPT or Claude, and a listing must describe what the extension really does. After it passes, set `verifiedOnLiveSite` in the site's profile | owner |
| 2 | Register a developer account: a one-time fee (the registration page states no amount) and two-step verification | owner |
| 3 | Fill the blanks in the [privacy policy](privacy-policy.md) and publish it at a public address | owner |
| 4 | Decide on encryption at rest (see below) | owner |
| 5 | Make the missing assets (see below) | owner |

### Two points where the policy and the extension may not agree

Both come from the [User Data FAQ](https://developer.chrome.com/docs/webstore/program-policies/user-data-faq):

- It asks that user data be **stored encrypted** ("using a strong encryption method such as RSA or AES"). The extension
  keeps its timing data and, if set, the server key in IndexedDB **without encrypting it itself**. The policy page
  only asks for secure handling and encrypted transmission. Encrypting would change the extension (and a key stored
  beside the data protects little). Decide whether to accept the risk of rejection, ask the store, or change the code.
- It asks that user data be **sent over a secure connection**. The optional sending allows plain `http` only to
  `127.0.0.1` and `localhost`, where the data does not leave the computer; every other server must use `https`.
  The FAQ exempts clients of user-specified servers in some cases; whether that covers this extension is not clear.

## Listing text

**Name** (limit 75): `Agent ETA`

**Summary** (the manifest description, limit 132):

> Times responses in ChatGPT and Claude and estimates the remaining time from your own history, on your device.

**Category:** Productivity (pick the closest sub-category in the dashboard). **Language:** English.

**Detailed description:**

> Agent ETA shows how long a response in ChatGPT or Claude has been running and, once it has seen enough of your own
> past responses, a range for how much longer it may take.
>
> - A small panel on the page with the running time and the estimate, and a history in the popup.
> - Estimates come from your own finished responses and are computed on your device. No account is needed.
> - Without enough history it says so instead of guessing.
> - A range, not a countdown: about six in ten comparable responses would end inside it. The ranges are not
>   calibrated and can be wrong.
>
> Privacy: it does not read your messages or the answers. It stores times, the outcome, the site and the model name
> shown on the page, in your browser. Nothing leaves your device unless you turn on sending to a server that you run.
>
> Limits: beta. It depends on the pages of ChatGPT and Claude and can stop working when they change. It cannot see
> hidden steps, such as tool calls. Interface languages other than English are recognised only in part.
>
> Agent ETA is an independent project. It is not affiliated with or endorsed by OpenAI or Anthropic. ChatGPT is a
> trademark of OpenAI, and Claude is a trademark of Anthropic.

Check the text again after the smoke test: remove anything the live sites showed to be untrue.

## Privacy tab

**Single purpose:**

> Show how long a ChatGPT or Claude response takes and estimate the remaining time from the user's own past responses.

**Permission justifications:**

| Permission | Justification |
|---|---|
| `storage` | Keeps the user's settings: whether the panel is shown, its corner, and the optional server address and consent. |
| `scripting` | Registers the timing script on ChatGPT or Claude only after the user has allowed that site, and unregisters it when the permission is withdrawn. No site is in the manifest's content scripts. |
| `alarms` | Once an hour, marks responses not seen for a day as of unknown duration; once a minute, sends waiting events if the user turned sending on. A timer in the service worker would stop with the worker. |
| Optional `https://chatgpt.com/*` | Lets the extension time responses on ChatGPT. Asked for only when the user presses Allow. |
| Optional `https://claude.ai/*` | The same for Claude. |
| Optional `http://127.0.0.1/*`, `http://localhost/*` | Lets the user send timing data to a server running on the same computer. Asked for only when the user turns sending on. |

A build with `ETA_SYNC_ORIGINS` also asks optionally for those servers; justify each the same way. **The store build
should name none** unless the owner runs such a server, because the listing would then need to say so.

**Remote code:** No. All code is in the package.

**Data usage.** The official pages read do not list the dashboard's checkboxes, so the categories below are from
general knowledge of the dashboard; check them against what it shows. Data counts as handled even if it stays on the
device.

| Category | Answer | Why |
|---|---|---|
| Web history | yes | Which of the two sites a response was on, and when |
| User activity | yes | When a request was sent or stopped, and how long the page was visible |
| Website content | yes | The model name shown on the page, and whether controls and notices exist |
| Authentication information | yes | The server key the user may type, sent only to that server |
| Personally identifiable information, health, financial, personal communications, location | no | Never read. A server you send to sees the network address of the request, like any web server |

**Certifications** (wording from general knowledge; read the dashboard's): data is not sold or given to third parties
outside the allowed cases; not used for anything unrelated to the single purpose; not used to judge creditworthiness
or for lending. All three hold: the only transfer is the one the user sets up to a server of their own.

The privacy policy contains the required Limited Use statement. Its address goes into the dashboard's privacy policy
field.

## Assets

| Asset | Requirement | State |
|---|---|---|
| Store icon, in the package | 128×128 PNG, artwork about 96×96 with transparent padding | **Needs work:** the current icon fills 122×122 |
| Screenshots | 1 to 5, 1280×800 (preferred) or 640×400 | **Missing.** Take them on the live sites after the smoke test, with nothing private visible. The pictures in `docs/images/extension` show imitated test pages and have other sizes: do not use them |
| Small promotional tile | 440×280, optional, but listings without one rank below those with one | **Missing** |
| Marquee tile | 1400×560, optional | not planned |
| Privacy policy address | public page | **Missing** (blocker 3) |
| Support address or site | recommended | **Missing:** owner's choice |

## Build the package

```bash
make web-setup
```

```bash
make extension-package
```

It builds twice into empty directories, stops if the two differ, checks what is in the zip (only the expected files,
no source maps, local paths or test code, exactly the permissions above, one version everywhere, the project's `LICENSE` and `NOTICE`, third-party notices),
and writes `dist/release/agent-eta-extension-<version>.zip` with its SHA-256. The same source, lock file and Node
version give the same bytes. It uploads nothing.

For each later release raise `version` in `apps/extension/package.json`, run `npm install`, and see
[`versioning.md`](versioning.md). The store only accepts a higher number than the last upload.
