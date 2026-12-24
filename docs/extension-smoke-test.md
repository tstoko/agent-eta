# Smoke test on the live sites

For a person with accounts on ChatGPT and Claude. No programming needed. About 20 minutes per site. Do the whole list once
for **ChatGPT** and once for **Claude**.

The extension has only been tested on imitated pages. Mistakes are expected, and a clear "no" is as useful as a "yes".
Use harmless questions. The extension does not store them, but you may want to send files from this test to others.

## Before you start

1. Build and load the extension as described in [`extension.md`](extension.md#build-and-load).
2. Set the site's language to **English**. In other languages parts of the detection cannot work yet.
3. Write down: date, Chrome version (`chrome://version`, first line), and the version under **Agent ETA → Sites**.
4. Click the Agent ETA icon. Both sites say `Off`. **Expected:** nothing appears on the site before you allow it.

If a step fails, note its number and what you saw, do the step [If something is wrong](#if-something-is-wrong), and go on.

## The list

| # | Do this | Expected |
|---|---|---|
| 1 | Press **Allow** next to the site and agree in Chrome's question. | Chrome names only this one site. The popup says `On`. |
| 2 | Open a **new chat** and wait 15 seconds. Open the popup. | No panel on the page. The popup says the page was recognised. |
| 3 | Send: `Write 300 words about rivers.` | Within 2 seconds a panel appears at the bottom right with a running time. It says `Not enough comparable data yet`. |
| 4 | Watch until the answer is complete. | Within 3 seconds: `Finished in …`. Compare with a stopwatch or your impression: at most 2 seconds off. |
| 5 | Popup → **History**. | One entry with the right time and duration. The model name is what the page shows, or is missing. It must never be a wrong name or a chat title. |
| 6 | In the same chat, send `Write 800 words about mountains.` and press the site's **stop** button after 5 seconds. | `Stopped after …`, not `Finished`. |
| 7 | Let the site **regenerate** or retry the last answer. | A new running time, then `Finished in …`. |
| 8 | Send `Write 800 words about forests.` and **reload the page** while it is writing. | If the site continues the answer, so does the timer, and it ends with `Finished in …`. If the answer is complete after reloading: `Finish time not verified`. Never a wrong duration. |
| 9 | Send another long request and click on **another chat** while it is writing. | The other chat shows no timer. |
| 10 | Go back to the first chat. | Still writing: the timer continues. Already complete: `Finish time not verified` within 15 seconds. |
| 11 | Send a long request, switch to **another tab** for 30 seconds, come back when it is complete. | `Finished in …` with a plausible time and a line `Page visible for …`, or `Finish time not verified`. |
| 12 | Open a second tab with a **different** chat and send a request in each. | Each tab has its own timer and both end correctly. |
| 13 | Send short requests until the history has 6 finished ones, then one more. | `Likely … remaining`, `Based on … comparable responses`, and an explanation of the range. |
| 14 | If the site offers a mode that **thinks or searches** first, send one such request. | The timer runs through all phases and does not end between them. |
| 15 | Turn off Wi-Fi, send a request, wait for the site's error message, turn Wi-Fi on. | Either `Ended with an error …`, `Finish time not verified`, or no timer. Not `Finished`. |
| 16 | Send a long request and put the computer to **sleep** for 2 minutes. | After waking: no `Finished in …` for this response. |
| 17 | Use the panel's arrow and cross. | The arrow folds it. The cross hides it until the next request. |
| 18 | Look at the page itself: typing, scrolling, sending, buttons. | Everything works as without the extension. The panel covers nothing important (position: **Settings**). |

## Page structure

These files let a developer rebuild the test pages from the real ones.

1. Open a chat with at least one finished answer. Popup → **Settings** → **Capture … page** → **Save file**. Its name ends in
   `idle.json`.
2. Send a long request. While the answer is being written, capture and save again. The name ends in `running.json`.
3. Open both files in a text editor and search for a word from your question, the chat's title and your name.
   **Expected:** none of them is there. If one is, do not pass the file on; report only which word it was.

## If something is wrong

- Popup → **Sites**: copy the sentence below the site's name.
- Capture the page structure at the moment the problem is visible.
- Take a screenshot only if nothing private is on it.

## Result

Copy this for each site:

```text
Site:                  Date:                 Chrome:              Adapter version:
Passed steps:
Failed steps, and what was shown instead:
Interface language:
Files attached:  idle.json [ ]   running.json [ ]   checked for private text [ ]
```

A site counts as verified when steps 1 to 18 pass, or when every deviation is listed as a known limitation. A developer then
sets `verifiedOnLiveSite: true` in the site's profile, and the note disappears from panel and popup.
