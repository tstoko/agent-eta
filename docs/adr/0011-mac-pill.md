# ADR 0011: A floating pill on macOS, fed by Claude Code

Status: accepted · 2026-12-25. Design: [specification](../superpowers/specs/2026-12-25-mac-pill-design.md).
For users: [Agent ETA on the Mac](../mac.md).

## Context

The owner wanted something that is always there, like Wispr Flow's bar, and says on hover how long running work still
takes. Nothing on their Mac reported its work to the server yet.

## Decisions

1. **Native Swift, no dependencies** (`apps/mac`). It floats above full-screen apps without taking the focus, and the
   helper starts in milliseconds.
2. **Claude Code's hooks are the source.** One request is one task, a session is one run, the project folder is the
   workflow. The helper declares only the fields it uses, so prompts, replies, commands and paths are never held. It
   prints nothing, exits 0 and ends within a second whatever the server does. Saving a report may take up to 3 seconds
   on a very busy computer, because a lost one would leave a finished request on the screen.
3. **An end that nobody saw is not called finished.** `Interrupt` exists only from Claude Code 2.1.335. Without it the
   next request or the session's end closes the task as `end_not_observed`.
4. **Quiet work is not counted:** after 30 minutes without a sign, or 8 hours if it waits for the user. Work whose
   source reports only its start is not quiet while it has a forecast.
5. **Installed outside the checkout**, because macOS guards the Desktop folder. Two LaunchAgents start the
   server (local mode, 127.0.0.1:8791) and the pill. An update that does not answer is rolled back.
6. **Claude Code's settings are changed by a command of its own**, which shows the lines, keeps a backup and refuses a file
   it cannot read.
7. **The project and the length of the prompt are hints of how long a request takes.** The owner asked for both after
   seeing that a typo and a refactoring got the same estimate. This amends decision 2: the helper reads the prompt to
   count its bytes and keeps only that number, sent as `input_bytes` when the request starts. The server compares tasks of
   every source by `workflow_id` too, as a categorical feature with the ordinary weight; for Claude Code that is the
   project. Other workflows still count, only less. The predictor itself is unchanged.

## Consequences

- Times appear after about six to ten requests (in simulation; six without the two hints, because unlike requests are
  weaker evidence). How accurate they are for Claude Code requests is not measured, nor whether the hints help.
- Requests recorded without a length weigh little next to ones with it. In simulation, after an update with 10 such
  requests up to 55% of forecasts were refused until about eight newer ones had finished; with 40 none were.
- One settings file serves every Claude Code on the computer, so the oldest version decides which events are used.
- Built from the checkout and signed for one computer only: no download, notarisation or automatic update.
- The `mac` workflow runs on a macOS runner, only when the Mac part changes.
