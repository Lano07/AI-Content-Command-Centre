---
name: command-centre
description: Request and track AI content work through the AI Content Command Centre CLI (`uv run accc ...`) as the agent - create projects, request generation jobs with valid parameters, follow them through operator approval to finished files, and explain policy refusals. Use when asked to make, plan, generate or check content, jobs, projects or approvals in this repository.
when_to_use: Examples - "make a placeholder scene for the fox short", "queue narration for project X", "what is waiting for approval?", "why was my job blocked?", "check on job job_01...".
allowed-tools: Bash(uv run accc status *) Bash(uv run accc channels list *) Bash(uv run accc workflows *) Bash(uv run accc projects *) Bash(uv run accc jobs *) Bash(uv run accc approvals list *) Bash(uv run accc assets list *) Bash(uv run accc providers *) Bash(uv run accc tools check *)
---

# Working through the command centre

You act as the **agent**: you can create projects and jobs and read everything the
agent role may read. You cannot approve, switch providers or publish, and you must not
try to (see CLAUDE.md, "Rules that are never relaxed").

## 1. Check the centre is running

```bash
uv run accc status
```

If it cannot connect, ask the operator to start it with `uv run accc serve` (and a
worker with `uv run accc worker` for the mock workflows). Do not start long-running
servers yourself unless asked.

## 2. Find the channel, project and workflow

```bash
uv run accc channels list
uv run accc projects list --json
uv run accc workflows list --json
```

- Channels are created by the operator only. If the right channel is missing, say so.
- Pick a workflow whose `status` is `active`. Read its `parameters_schema`: required
  fields, types, minimum/maximum, enums. Fill in only parameters you can justify from
  the request; leave the rest to the defaults.
- Note the channel's `monetised` flag: monetised channels refuse models whose licence is
  `non_commercial`, `conditional` or unreviewed.

Create a project when the work is new:

```bash
uv run accc projects create --channel <channel-id> --title "Snow fox short" \
    --format short --brief "A fox explores fresh snow at dawn; calm, 30 seconds."
```

## 3. Request the job

```bash
uv run accc jobs create --project <project-id> --workflow mock.placeholder-image \
    --title "Scene 1: fox at the treeline" \
    -p prompt="a red fox at the edge of a snowy forest at dawn" -p width=1080 -p height=1920 \
    --json
```

- `-p name=value` is repeatable; values are parsed as JSON when valid (numbers, `null`,
  `true`). For many parameters use `--params-json '{...}'`.
- Use a clear `--title`: the operator sees it on the approval card.
- Omit `--provider` unless asked: the workflow's default provider is the free one.

Read the `status` in the reply:

| Status | Meaning | What you do |
| :- | :- | :- |
| `awaiting_approval` | Waiting for the operator | Tell them: "Approve it at http://127.0.0.1:8000/approvals" |
| `queued` | Approved (or approval switched off); waiting for a worker | Wait |
| `blocked_by_policy` | Refused by the spend or licence policy | Report each reason from `policy_reasons`; do not retry with another provider or model to get around it |
| `waiting_for_provider` | Provider switched off or its facts are stale | Tell the operator; they decide |

A `422` error with `invalid_parameters` lists the problems: fix the parameters and try
again once.

### Narration and videos (Milestone 2)

- **Narration:** workflow `voice.kokoro-narration`, parameter `text` (the script), optional `voice` (`af_heart`
  by default; `am_*`, `bf_*`, `bm_*` for other voices). It makes `narration` (WAV), `captions` (SRT) and
  `timings` (JSON).
- **Video:** workflow `editing.vertical-short` takes **input files**, which must be **approved** files of the same
  project: `images` (1-30, in scene order), `narration` (1) and `captions` (0-1). Find their ids with
  `uv run accc assets list --project <project-id> --status approved --json`, then:

  ```bash
  uv run accc jobs create --project <project-id> --workflow editing.vertical-short --title "Fox short v1" \
      --input images=<scene-1> --input images=<scene-2> --input narration=<wav> --input captions=<srt>
  ```

- Results waiting for review cannot be used yet: tell the operator to approve them first. A `422` with
  `invalid_inputs` lists what is wrong with the inputs.
- Both workflows run on the `local-cpu` provider. If a job is refused with `provider_disabled`, the operator has
  not switched it on yet (Providers page); do not try another provider.

### AI scene images (Milestone 3)

- Workflow `image.sdxl-scenes` runs on Kaggle (`kaggle-free`): `scenes` is a list, one prompt per scene (1-8),
  for example `-p scenes="a red fox at the treeline at dawn" -p scenes="fresh snow, the fox leaps"` (repeating
  `-p` makes a list; a JSON list works too). Optional `style`
  (added to every scene), `negative_prompt`, `size` (`768x1344` by default), `steps`, `guidance`, `seed`.
- Put all of a video's scenes in one job: each Kaggle run takes a few minutes to start.
- It needs the operator's Kaggle sign-in, `ACCC_KAGGLE_USERNAME` and the provider switched on. If the job fails with
  `kaggle_not_signed_in`, `kaggle_no_gpu` or `kaggle_no_internet`, tell the operator what the error message says;
  never try to sign in or fix credentials yourself.

### Moving scenes: pictures into video clips (Milestone 8)

- For a production, use `uv run accc productions animate <production-id>` (see the `production-manager` skill): it
  takes the chosen pictures, the storyboard's actions and each scene's length from the narration.
- On its own, workflow `video.wan-scenes` turns 1-8 approved pictures into clips on Kaggle (`kaggle-free`): inputs
  `pictures` in order, `motions` (what moves in each, one text per picture) and `seconds` (one length per picture,
  1-7.5), for example `--input pictures=<image-1> --input pictures=<image-2> -p motions="The fox turns its head"
  -p motions="Snow falls from the branch" -p seconds=3 -p seconds=4`.
- Clips use much more of the free weekly GPU hours than pictures: never request more than the operator asked for,
  and never repeat a failed run without asking.

### A whole Short from a studio request (Milestone 4)

To make a Short end to end (request, script, storyboard, narration and images, video, review), follow the
**`production-manager`** skill instead of creating the jobs one by one. It uses the pipeline commands
(`accc requests`, `scripts`, `storyboards`, `productions`, `reviews`, `library`) and the `scriptwriter`,
`storyboard-artist` and `quality-reviewer` subagents. A finished video can only be approved once the operator
has completed its editorial checklist in the dashboard.

## 4. Follow it to the end

```bash
uv run accc jobs wait <job-id>      # returns when completed, failed, cancelled or blocked
uv run accc jobs show <job-id>      # history, files, measurements, the end of the worker's log
uv run accc approvals list --status pending
```

- `completed`: the files are listed under the job; the operator reviews them on the
  Approvals page ("Review results"). Summarise what was produced and what is waiting.
- `failed`: report `error_code` and `error_message`. You may run
  `uv run accc jobs retry <job-id>` once for a transient error; otherwise explain.
- Do not cancel jobs you did not create unless the operator asks. A cancelled job's run on
  Kaggle goes on; its page in the dashboard says how the operator can stop it there.

## Never

- Approve, reject or decide anything; call `/approvals/.../decision`; read `.env`.
- Switch providers on, add providers or models to `config/providers.toml` as "free"
  without a checked source, or edit registered workflow files.
- Edit `data/` or the database, or touch the VODPulseClips project.
