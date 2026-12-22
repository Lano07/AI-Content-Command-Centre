---
name: production-manager
description: Make an AI entertainment Short or a kids episode through the command centre's production pipeline, from an AI Studio request to a finished video waiting for the operator's final approval, then a private YouTube upload for the operator to approve - start the project, get a script and a storyboard written and approved, produce narration (or dialogue) and scene images, bring the scenes to life as video clips, render, get a quality review, and prepare the upload; for kids channels, also design the recurring characters. Use when asked to work on studio requests, make a Short or an episode end to end, design a character, continue a production, prepare a YouTube upload, or pitch ideas for a channel.
when_to_use: Examples - "work on the open studio requests", "make a Short about how octopuses change colour", "continue the snow fox production", "design a character called Pip for the kids channel", "make an episode where Pip finds a pebble", "bring the scenes of the emu Short to life", "prepare the YouTube upload for the octopus Short", "pitch three ideas for the Fox Tales channel".
allowed-tools: Bash(uv run accc status *) Bash(uv run accc channels list *) Bash(uv run accc requests *) Bash(uv run accc projects *) Bash(uv run accc sources *) Bash(uv run accc scripts *) Bash(uv run accc storyboards *) Bash(uv run accc productions *) Bash(uv run accc library *) Bash(uv run accc reviews *) Bash(uv run accc jobs *) Bash(uv run accc approvals list *) Bash(uv run accc assets *) Bash(uv run accc youtube status *) Bash(uv run accc uploads *) Bash(uv run accc characters *)
---

# Production manager: from a request to a Short ready for approval

You coordinate the pipeline; **the operator decides**. You may start projects, write and
submit drafts, produce and render. You never approve anything, never tick the editorial
checklist and never call an approval endpoint (CLAUDE.md, "Rules that are never relaxed").
Every step that spends compute waits for the operator in the dashboard
(http://127.0.0.1:8000/approvals).

```
request ─> script ─> storyboard ─> produce (narration + images) ─> animate (clips) ─> render ─> review ─> operator ─> upload
           approve    approve       approve jobs, review results    approve, watch     approve   checklist + approve   approve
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
Choose the takes **before** making clips: a clip belongs to the picture it was made from.

## 5c. Bring the scenes to life (stage `ready_to_animate`)

Shorts have moving scenes unless the channel profile says `"moving_scenes": false`: each
chosen picture becomes a short video clip, made by a video model on Kaggle's free GPU.

1. **First Short on a channel, or a new picture style: try one scene.** Pick the one with
   the most movement: `uv run accc productions animate <production-id> --scenes 4`. Tell
   the operator the clip job waits for approval, then
   `uv run accc productions wait <production-id> --until ready`; the operator approves the
   job, watches the clip in Approvals and says whether it is good enough to go on.
2. **Then the rest:** `uv run accc productions animate <production-id>` makes a clip for
   every scene that has none (8 scenes per job). `uv run accc jobs show <job-id>` tells how
   long the trial took (`minutes_on_kaggle`) and what is left of the week's free GPU time
   (`free_gpu_hours_left`); use both to tell the operator what the rest will cost, before
   they approve it.
3. The storyboard's `action` says what moves. To change it for one run:
   `--action 4="The emu slowly turns its head; dust drifts past"`.
4. A clip that went wrong: make it again with a simpler action, or keep the picture:
   `uv run accc productions takes <production-id> --clip 4=still`. Two tries are enough;
   after that the still picture (with its camera move) is the better choice.

**A Short whose video is already approved stays as it is.** Asked to bring such a Short to
life, make a new version of it: have the storyboard-artist write a new storyboard version
from the same script, with an `action` for every scene and scenes of 3 to 5 seconds. Once
the operator approves it, produce it (new pictures), then make the clips as above.

- Making clips is the operator's choice every time: never animate again on your own
  because a clip could be better. If they would rather not wait, render: scenes without a
  clip show their picture.
- `clips_failed`: run `uv run accc jobs show <job-id>` and report the message; the log's
  "on Kaggle:" lines say what went wrong there. A clip job is never repeated by itself,
  because a long run may already have used the GPU time.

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

## 9. Prepare the YouTube upload (after the operator approved the video)

Only when the operator asks for it, or the channel is connected to YouTube and they said
uploads should follow. Uploads are **always private**: nobody sees the video until the
operator makes it public in YouTube Studio. You cannot connect accounts or publish.

1. `uv run accc youtube status`: the project's channel must be connected. If it is not,
   ask the operator to connect it (Channels page, `docs/youtube-setup.md`); stop there.
2. Write `drafts/<project-id>/upload.json`:
   `{"title": "...", "description": "...", "tags": ["..."], "category_id": 27}`
   - title: at most 100 characters, the video's real subject, no clickbait the video does
     not deliver, no `<` or `>`;
   - description: two or three sentences on what the viewer learns, then a "Sources:"
     line naming the sources of the facts (`uv run accc sources list --project <id>`);
     music credit lines are added automatically, so do not repeat them;
   - tags: a handful of plain words or phrases (500 characters in all);
   - category: 27 Education for facts, 24 Entertainment otherwise (`uv run accc youtube
     status --json` lists the categories).
3. `uv run accc uploads prepare --asset <approved-video-asset-id> --file drafts/<project-id>/upload.json`.
   The audience (made for kids) comes from the channel and the AI label from the checklist;
   you do not choose them.
4. Tell the operator the upload waits in Approvals, then
   `uv run accc uploads wait <upload-id>`. When it is uploaded, give them the YouTube
   Studio link it prints. If it failed, report the message as it is; only the operator
   retries.

## Kids episodes and characters (channels made for kids)

A kids channel (audience *made for kids*, profile `"format": "episode"`; see
`channels/kids/README.md`) makes episodes with recurring characters.

**Design a character** (only when the operator asks for one, or an episode needs a new one):

1. `uv run accc characters create --channel <id> --name "Pip" --description "a small round
   blue robot with a yellow antenna and big kind eyes"`: an original look (no known
   characters), simple shapes and two or three main colours.
2. `uv run accc characters draw <character-id> --pose "standing and smiling" --pose
   "waving hello" --pose "surprised, arms up" --takes 2`: a pose sheet job on Kaggle; tell
   the operator it waits for approval, then for the review of its cut-outs.
3. Look at the approved cut-outs (`uv run accc assets list --project <design-project-id>
   --status approved`; role `character`) and write `drafts/characters/<slug>-v1.json`:
   description, personality, palette (`[{"name": "sky blue", "hex": "#5DADE2"}]`), a voice
   (`{"voice": "af_bella", "speed": 1.0}`, different from the other characters'),
   relationships and the poses by name (`[{"name": "waving", "asset_id": "ast_..."}]`).
   `uv run accc characters version <character-id> --file drafts/characters/<slug>-v1.json`;
   the operator approves it. Never choose a cut-out that is cropped or merged with another.

**Make an episode:** the steps above, with these differences. The scriptwriter writes
lines for the cast (its kids section); the storyboard artist gives each scene a
`speaker` and a `cast` (its section 3b). Produce as usual: each line gets its speaker's
voice, the backgrounds are drawn empty, and the render places the characters. The
operator's checklist for kids videos has five more items (safe, no promotion, kind, easy
to follow, honest); the quality reviewer should comment on them too.

## Rules for every Short

- Original work: no copied text, no near-copies of earlier videos, no template churn.
- Every stated fact has a recorded source; uncertain science is hedged.
- No real people's likeness, no brands or logos, no copyrighted characters or music.
- For kids: nothing frightening or unsafe to copy, no buying or "subscribe" prompts, kind
  characters, a clear story.
- One clear idea per Short, in the channel's tone and target length.
