# Mac pill: design

Approved by the project owner on 2026-12-25 ("Build it"). Items marked *(call)* were decided by the designer.

## Why

Start something, switch away, and know when to come back. The owner asked for something that "lives like Wispr Flow":
a small black shape that is always there and says, on hover, how long until running work ends.

## What it does

- **At rest:** a tiny black pill at the bottom right (Wispr Flow is usually at the bottom centre). It shows how many
  things are running, and fades when nothing is. It can be dragged anywhere and stays there after a restart. It is
  above full-screen apps, on every Space, and never takes the keyboard focus.
- **On hover:** it opens and shows what finishes next, then everything else that is running. Clicking a row opens it in
  the dashboard.
- **When something ends:** briefly green, or red if it failed. No sound.
- **Honest times:** a range, never an exact countdown. Without enough history: time so far and "still learning".
- **Claude Code:** one request is one piece of work, from Enter until Claude stops.
- **Always there:** starts at login, and so does the server. No terminal.

## Privacy

Recorded from Claude Code: times, the project folder's name, the model, and Claude Code's own random session and
request ids, which are needed to tell pieces of work apart. Since later that day also the length of the prompt in
bytes, which the owner asked for as a hint of how big the work is. **Nothing else.** Prompts, replies, commands, file names, tool
names, transcripts, full paths and error texts are neither stored nor sent, and of nothing but the prompt the length. The helper never opens
`transcript_path`. Everything stays on this computer.

## Not part of this

Tracking subagents separately; ChatGPT and Claude in the browser (their extension can send to the same server later);
Windows and Linux; notarisation, an updater or a download (built from the checkout); changing what Claude Code does.

It would be a failure if it slowed Claude Code down, put text into Claude's context, showed an invented time, stole
focus, or damaged the owner's Claude Code settings.

## Approaches

1. **Native Swift app with a Swift helper for Claude Code's hooks (chosen).** Light, floats properly over full-screen
   apps, and the helper starts in milliseconds. Costs a second language in the repository.
2. Electron or Tauri with the dashboard's components. More reuse, but 100 MB or a Rust toolchain that is not there, and
   the window behaviour still has to be written natively.
3. A menu bar item only. Least work, but not what was asked for.

The owner left the how to the designer.

## Facts that shape it

- Claude Code calls configured hooks with JSON on stdin (`https://code.claude.com/docs/en/hooks.md`, read 2026-12-25). What a hook
  prints on `UserPromptSubmit` becomes context for Claude, and exit code 2 blocks. So the helper prints nothing and
  always exits 0.
- `Stop` does not fire when the user cancels. `Interrupt` does, but only from 2.1.335, and naming an unknown event in the
  settings can make an older version warn at every start. The owner's terminal has 2.1.316. So `Interrupt` is
  added only where it is supported, and everything works without it: a request is closed by the next one, by `SessionEnd`,
  or shown as quiet.
- `PermissionRequest` marks the start of waiting for the owner. Nothing marks its end, but `PostToolUse` has
  `duration_ms` without the time spent in the prompt, so the resume time is its time minus that.
- `model` is on `SessionStart`, `PostModelSwitch` and, from 2.1.345, on most events. If it was never seen it is unknown.
- macOS guards the Desktop folder, where this checkout is. What starts at login is therefore installed in
  `~/Library/Application Support/Agent ETA/`, not run from the checkout.
- Forecasts need an effective sample size of five (`docs/predictor.md`): about six to ten finished requests.

## Parts

```
Claude Code --hook--> eta-claude-hook --events--> eta-api (127.0.0.1:8791) <--stream, forecasts-- Agent ETA.app
                          |  spool if unreachable      |
                          v                            v
                        Application Support/Agent ETA/ (state, spool, data, server, logs)
```

- The server runs in local mode on 127.0.0.1 only; its checks of address, `Host` and `Origin` are in place and tested.
  Port 8791 *(call)*, so that a development server on 8000 can run next to it.
- Two LaunchAgents *(call)*: `dev.agent-eta.server` (kept alive) and `dev.agent-eta.pill` (started at login).
- The pill shows work from every source on that server, not only Claude Code: one row per run.
- A piece of work that has reported nothing for 30 minutes *(call)* is listed as "no sign for 34 min", last, and not
  counted at rest.
- The settings are changed only by `make mac-hooks-install`, which prints the exact change first and keeps a backup. The
  owner sees the lines before it is run on their computer.
