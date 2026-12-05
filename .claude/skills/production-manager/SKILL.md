---
name: production-manager
description: Make an AI entertainment Short through the command centre's production pipeline, from an AI Studio request to a finished video waiting for the operator's final approval - start the project, get a script and a storyboard written and approved, produce narration and scene images, render, and get a quality review. Use when asked to work on studio requests, make a Short end to end, continue a production, or pitch ideas for a channel.
when_to_use: Examples - "work on the open studio requests", "make a Short about how octopuses change colour", "continue the snow fox production", "pitch three ideas for the Fox Tales channel".
allowed-tools: Bash(uv run accc status *) Bash(uv run accc channels list *) Bash(uv run accc requests *) Bash(uv run accc projects *) Bash(uv run accc sources *) Bash(uv run accc scripts *) Bash(uv run accc storyboards *) Bash(uv run accc productions *) Bash(uv run accc library *) Bash(uv run accc reviews *) Bash(uv run accc jobs *) Bash(uv run accc approvals list *) Bash(uv run accc assets *)
---

# Production manager: from a request to a Short ready for approval

You coordinate the pipeline; **the operator decides**. You may start projects, write and
submit drafts, produce and render. You never approve anything, never tick the editorial
checklist and never call an approval endpoint (CLAUDE.md, "Rules that are never relaxed").
Every step that spends compute waits for the operator in the dashboard
(http://127.0.0.1:8000/approvals).

```
request ─> script ─> storyboard ─> produce (narration + images) ─> render ─> review ─> operator
           approve    approve       approve jobs, review results    approve   checklist + approve
```

## 0. Before you start

- `uv run accc status` (if it cannot connect, ask the operator to run `uv run accc serve`).
- Read the channel and its profile: `uv run accc channels list --json`. The profile sets
  the tone, the target length (`max_seconds`), the voice, the image source and style, and
  topics to avoid (see `channels/entertainment/README.md`).

## 1. Pick up a request

- `uv run accc requests list --status open`, then `uv run accc requests show <id>`.
- No open request but the operator asked for ideas? Pitch two or three **genuinely
  different** ideas (not one template with the topic swapped):
  `uv run accc requests pitch --channel <id> --title "..." --brief "topic, angle, why it is worth watching"`.
  Then stop: the operator accepts or declines them in the dashboard (Studio).
- `uv run accc requests start <request-id>` creates the project. Note its id.

## 2. Script: delegate to the `scriptwriter` subagent

Give it the project id, the brief and the channel profile (and, for a revision, the
operator's note). It researches, records sources and submits a script version.

- Read the checks it reports. A `near_copy` warning means the script repeats an earlier
  video: ask for a different angle *before* the operator spends time on it.
- Tell the operator: "Script v1 for <title> is waiting in Approvals."
- `uv run accc scripts wait <script-id>` (it gives up after 9 minutes: then tell the
  operator what is waiting and stop; carry on when they come back).
- Rejected: the wait command shows the operator's note. Ask the scriptwriter for a new
  version that answers it.

## 3. Storyboard: delegate to the `storyboard-artist` subagent

Give it the project id. It splits the approved script into scenes (the script's exact
words) with a picture description each, and submits it. Wait and handle a rejection as
for the script: `uv run accc storyboards wait <storyboard-id>`.

## 4. Music (optional)

`uv run accc library list` shows the tracks the operator added, with their licences. Pick
one that suits the mood and the channel, then `uv run accc library use <track-id> --project <id>`
(it prints the music file's asset id). Use only library tracks: never download music.

## 5. Produce

`uv run accc storyboards produce <storyboard-id> [--music <asset-id>]` creates the
narration job and the image job(s). The image source comes from the channel profile
(`sdxl` on Kaggle's free GPU, or `placeholder`); pass `--images` only if the operator asked.

- Tell the operator how many jobs wait for approval, then
  `uv run accc productions wait <production-id> --until ready`. The operator approves the
  jobs, and later reviews the narration and the images.
- `blocked` or `failed`: run `uv run accc jobs show <job-id>` and report the reasons.
  **Never work around them** (for example by switching to placeholders or another
  provider without the operator saying so).
- `results_rejected`: ask the operator what to change; produce again after fixing the
  storyboard if needed.

## 5b. Takes (when the channel makes more than one)

With `"takes": 2` (or more) in the channel profile, every scene comes back in several
versions. Once the results are approved, show them with
`uv run accc productions takes <production-id>`: the take marked `*` is the one the video
will use (the first, until someone chooses). Ask the operator to pick the best take per
scene on the project page; or suggest picks, and choose them only if the operator agrees:
`uv run accc productions takes <production-id> --choose 3=<asset-id>`.

## 6. Render

`uv run accc productions render <production-id>`, tell the operator the render waits for
approval, then `uv run accc productions wait <production-id> --until video`. The style
(captions where the spoken word lights up, transitions, colour grade, scene-change
sounds) comes from the channel profile; `--captions`, `--transition`, `--grade` and
`--no-whoosh` change it for one video, only when the operator asks.

## 7. Quality review: delegate to the `quality-reviewer` subagent

Give it the production id. It looks at frames of the video, checks the facts against the
sources and adds a report to the video.

## 8. Hand over

Tell the operator, in a few lines: the video waits in Approvals; the editorial checklist
there must be completed by them (only they can tick it); the reviewer's recommendation
and its main findings. When they approve it, the project and the request are done.
`uv run accc projects show <id>` shows where everything stands at any time.

## Rules for every Short

- Original work: no copied text, no near-copies of earlier videos, no template churn.
- Every stated fact has a recorded source; uncertain science is hedged.
- No real people's likeness, no brands or logos, no copyrighted characters or music.
- One clear idea per Short, in the channel's tone and target length.
