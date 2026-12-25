# Agent ETA on the Mac

A small black pill at the edge of your screen that says how long Claude Code still needs. You send a
request, switch to something else, and glance at the pill to see when to come back.

Everything stays on your computer.

## What you need

- macOS 14 or newer.
- Xcode, from the App Store. Open it once and accept its terms.
- [uv](https://docs.astral.sh/uv/) and [Node.js](https://nodejs.org/). Both are free.
- This folder (the "checkout") on your computer.

## Install

Open the **Terminal** app. Go to the folder: type `cd `, with a space after it, drag the folder from
Finder onto the window, and press Return. Then run these three lines one after another.

1. Install the pill and the small local server it reads from. The first time takes a few minutes.

   ```bash
   make mac-install
   ```

2. Look at what connecting Claude Code would add to its settings. This changes nothing.

   ```bash
   make mac-hooks-show
   ```

3. If you are happy with those lines, add them.

   ```bash
   make mac-hooks-install
   ```

   Your other settings stay as they are, and a dated copy of the old file is kept next to it
   (`~/.claude/settings.json.backup-…`). If the file cannot be read, it is not touched and you are
   told why.

Then close Claude Code sessions that are already open, and start new ones.

The pill and the server start by themselves whenever you log in.

## What to expect

- The pill shows how many things are running. Point at it to see what finishes next.
- **At first there are no times.** It needs about six to ten finished requests before it
  can say anything; until then it shows how long the request has been running and "still learning".
- A time is always a range, such as "3–6 min left". It is an estimate from your own earlier
  requests, not a promise.
- "needs you" means Claude Code is waiting for your answer or your permission.
- The dashboard with history and details is at <http://127.0.0.1:8791/dashboard/>.

## What is recorded

For each request you send to Claude Code:

- when it started and ended, and when it waited for you;
- how it ended: finished, failed, cancelled, or not seen;
- the name of the project folder, and a short code made from where it is, so that two folders with
  the same name stay apart;
- the model's name, if Claude Code says it;
- how long your message is, as one number, because long messages may mean longer work;
- Claude Code's own random session number, to tell requests apart.

**Never recorded:** what you write, what Claude answers, commands, file names, tool names, error
messages, or the full path of a folder. The program that Claude Code calls does not even read most of
these. It counts the length of your message and forgets the text at once.

It is all kept in `~/Library/Application Support/Agent ETA/`, readable only by your account. The
server answers only on this computer, and nothing is sent anywhere else.

## Stop it

| To | Do |
| --- | --- |
| stop recording Claude Code | `make mac-hooks-uninstall` |
| close the pill until your next login | right-click the pill, choose **Quit** |
| stop the server until your next login | `launchctl bootout gui/$(id -u)/dev.agent-eta.server` |

## Update

Get the new version of the folder, then run `make mac-install` again. Your data stays. If the update
fails, the version you had keeps running.

After Claude Code itself has been updated, `make mac-hooks-install` adds what the newer version can
report.

## Remove

```bash
make mac-uninstall
```

This takes the lines out of Claude Code's settings and removes the pill, the server and the login
items. Your recorded data stays, and you are told where. To delete that as well:

```bash
make mac-uninstall DELETE_DATA=1
```

The copies of your settings (`~/.claude/settings.json.backup-…`) are yours to delete.

## What is not covered

- **Only Claude Code** feeds the pill from your Mac for now, not Claude or ChatGPT in the browser.
  Claude Code on the web (cloud sessions) does not read your local settings, so it is not seen.
- **Pressing Esc** is only reported by Claude Code 2.1.335 or newer. With an older one, a cancelled
  request looks as if it were still running until you send the next one or close the session; after 30
  minutes without any sign the pill says so.
- **Subagents** are not shown separately: they are part of the request that started them.
- If you say no to a permission, the pill may go on saying "needs you" until Claude's next step.
- A request that leaves work running in the background counts as finished when Claude stops.
- If you have a hook of your own that tells Claude to go on after it has stopped, the request counts
  as finished at the first stop.
- A project folder that you rename or move counts as a new project.
- Earlier requests in the same project, and with messages of a similar length, count more. Whether that makes the
  times better has not been measured.
- Requests recorded before the length was are of little use next to newer ones. After that update the pill can say
  "still learning" again for some of the next eight or so requests.

## If something is wrong

- No pill: run `make mac-install` again and read its last lines.
- The pill shows no times at all, even for requests it lists: the server may not be running. Look at
  `~/Library/Application Support/Agent ETA/logs/server.log`. Another program may be using port 8791.
- Requests do not appear: check that `make mac-hooks-install` ran, and that the session was started
  after it. Reports that could not be delivered wait in the folder and are sent with the next one;
  `logs/hook.log` notes any that the server refused, with its status code only.

## For developers

`make mac-test` runs the Swift and Python tests; they install into temporary folders only.
`apps/mac/install/smoke.sh` feeds a real server and prints a forecast. The design is in
[the specification](superpowers/specs/2026-12-25-mac-pill-design.md).
