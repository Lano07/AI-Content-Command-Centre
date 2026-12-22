# Architecture

How the command centre is built, in the order a request travels through it. The reasons behind each choice are
in [`decisions.md`](decisions.md). The HTTP routes are listed in [`api.md`](api.md).

## The big picture

```
     you (operator)                                   Claude Code (agent)
     web browser                                      runs `uv run accc ...`
          |                                                     |
          v                                                     v
  +---------------------------------------------------------------------------+
  |  Command centre on the Acer: `uv run accc serve` -> http://127.0.0.1:8000 |
  |                                                                           |
  |   dashboard (React) --> HTTP API (FastAPI) --> services --> domain rules  |
  |                                                    |                      |
  |                                                    +--> SQLite  data/accc.db
  |                                                    +--> files   data/media/
  |                                                                           |
  |   read at start-up: config/providers.toml, config/approval-policy.toml,   |
  |                     workflows/**/*.json                                   |
  +---------------------------------------------------------------------------+
                                       ^
                                       |  the worker pulls jobs over HTTP (worker token)
                            +----------+-----------+
                            |  worker (accc_worker) |   on the Acer: mock media, Kokoro narration,
                            +----------------------+   FFmpeg rendering (M2); free notebooks later (M3)
```

The system has two halves:

- **Control plane**: everything that *decides*. The API, database, policy, approvals, dashboard and CLI run on
  the Acer and need no GPU.
- **Compute plane**: the workers that *make* media. Today that is the worker on the Acer: placeholder media (mock),
  narration with Kokoro and rendering with FFmpeg on the CPU, and, on Kaggle's free GPUs, scene images with SDXL (M3)
  and video clips with Wan 2.2 (M8), which the worker sends as private notebook runs and collects.

Two rules shape everything else:

1. Workers **pull** work and report back. Nothing pushes commands to a worker.
2. The command centre never calls a paid service, **including the Claude API**. Claude Code is a client of the
   command centre, never the other way round.

## Code layers (backend, `apps/backend/accc/`)

| Layer | Folder | Rule |
| :- | :- | :- |
| API | `api/` | Thin. It checks who is calling, parses the request, calls one service and returns a schema. |
| Services | `services/` | One use case is one database transaction. Services record job events and audit entries. |
| Domain | `domain/` | Pure rules with no input/output: job states, spend and licence policy, approval matrix, file checks. |
| Database | `database/` | SQLAlchemy models, SQLite settings, Alembic migrations ([`database.md`](database.md)). |
| Registry | `registry/` | Loads and validates `config/*.toml` and `workflows/**/*.json`. |
| Schemas | `schemas/` | Pydantic request and response models: the API contract. The dashboard's TypeScript types are generated from them. |
| CLI | `cli/` | The `accc` command: local administration (`init`, `serve`, `worker`, `doctor`, `db`, `registry`) and agent commands that go through the HTTP API. |

Imports point one way: API → services → domain. The domain imports nothing from the other layers, so its rules
are tested without a database or a server.

Decisions that matter are checked twice. The HTTP layer refuses the wrong role, and the service checks again
(for example `can_decide` for approvals and the operator check in `set_enabled` for providers). A route or CLI
path added later cannot skip the rule by accident.

## A job, from request to approved files

1. **Request.** The agent (CLI) or the operator (dashboard) sends `POST /api/jobs` with a project, a workflow,
   parameters and, for workflows that combine earlier results, input files (approved files of the same project).
2. **Checks at creation.** The parameters are checked against the workflow's JSON Schema, and defaults are filled
   in. Then the policy runs (spend and licence). If it refuses, the job ends as `blocked_by_policy` with the
   reasons recorded, and nothing else happens.
3. **Generation approval.** With `run_generation` approval on (the default), the job waits in
   `awaiting_approval` and a card appears on the Approvals page. Approving queues the job; rejecting cancels it.
   The policy runs again at this moment, because things may have changed since the request.
4. **Claim.** A worker asks for work it can do (`POST /api/worker/claim` with its providers and engines). The
   highest-priority, oldest queued job is checked by the policy a third time, then leased to that worker. The
   worker receives the job manifest and a lease token, downloads the job's input files with that lease and checks
   their checksums.
5. **Run.** The worker sends a heartbeat every 15 seconds with its progress. Each heartbeat extends the lease to
   120 seconds from now. A heartbeat's answer can tell the worker to stop (cancelled).
6. **Upload.** Each output file is uploaded with its SHA-256 checksum. The server checks the name, media type,
   size, checksum and file signature while it streams the file into `data/staging/`.
7. **Complete.** The worker lists its outputs. The server checks every file against the workflow's output rules,
   moves them to `data/media/`, creates asset records (status `pending_review`) and an `accept_result` approval.
   The job is `completed`.
8. **Review.** The operator previews the files and approves or rejects them. The assets become `approved` or
   `rejected`.

Every job state change is a row in `job_events`. Every decision and configuration change is a row in
`audit_events`.

## Job states

The blueprint's states plus two recovery paths: an expired lease puts a job back in the queue, and a failed job
can be retried.

| From | To | When |
| :- | :- | :- |
| (new) | `draft` | The job is created. It never stays here: the same request moves it on. |
| `draft` | `awaiting_approval` | Generation approval is required (the default). |
| `draft` | `queued` | Generation approval is switched off in `config/approval-policy.toml`. |
| `draft`, `awaiting_approval` | `blocked_by_policy` | The policy refused it at creation or at approval. |
| `awaiting_approval` | `queued` | The operator approved generation. |
| `awaiting_approval` | `cancelled` | The operator rejected generation (the note is kept as the reason). |
| `queued` | `claimed` | A worker claimed it, and the policy still allows it. |
| `queued` | `waiting_for_provider` | At claim, only provider reasons stood in the way (for example the provider's free-tier facts became older than 180 days). |
| `queued` | `blocked_by_policy` | At claim, a licence reason stood in the way. |
| `waiting_for_provider` | `queued` | The provider is usable again (switched on, or its facts were updated). |
| `claimed` → `running` → `uploading_result` | | The worker's heartbeats and uploads move it along. |
| `claimed`, `running`, `uploading_result` | `queued` | The lease expired (the worker disappeared) and attempts remain. |
| `claimed`, `running`, `uploading_result` | `failed` | The worker reported a failure, or the lease expired on the last allowed attempt. |
| `uploading_result` | `completed` | All outputs passed the checks and were imported. |
| `failed` | `queued` | Automatically for a retryable failure with attempts left, or when a retry is requested. A requested retry grants one extra attempt if none are left. |
| any state that is not final | `cancelled` | Someone cancelled it. A running worker is told at its next heartbeat. |

Final states: `completed`, `cancelled` and `blocked_by_policy`. The table above is enforced by
`accc/domain/job_states.py`. An invalid move is refused with HTTP 409.

A provider that is switched off is simply not offered to workers, so its queued jobs wait in `queued` until it is
switched on again.

## Where the policy is checked

The rules themselves are described in [`decisions.md`](decisions.md) (ADR-005) and live in
`accc/domain/policy.py`.

| Moment | If the policy refuses |
| :- | :- |
| A job is created | `blocked_by_policy` (final). The reasons are stored on the job and shown everywhere. |
| Generation is approved | `blocked_by_policy`: the facts changed since the request. |
| A worker claims the job | Provider reasons only: `waiting_for_provider`. Any other reason: `blocked_by_policy`. |
| A retry is requested | HTTP 422 `policy_denied`. The job stays `failed`. |
| The operator switches a provider on | HTTP 422 with the reasons. A `trial` provider needs an `enable_trial_provider` approval instead. |
| A provider's facts change in `providers.toml` | The provider is switched off until the operator switches it on again. |

## Approvals

| Action | Can it be switched off? | Used in M1 | What approving does |
| :- | :- | :- | :- |
| `run_generation` | Yes (on by default) | Yes | Queues the job. Rejecting cancels it. |
| `accept_result` | No (locked) | Yes | Marks the job's files `approved`. Rejecting marks them `rejected`. |
| `enable_trial_provider` | No (locked) | Ready, but no trial provider is registered | Switches the provider on. |
| `approve_script` | Yes (on by default) | M4 | Marks the script version approved; storyboards are made from it. |
| `approve_storyboard` | Yes (on by default) | M4 | Marks the storyboard version approved; it can be produced. |
| `delete_project`, `delete_asset`, `upload_private`, `publish_public`, `schedule_publish`, `connect_account` | No (locked) | Not yet: these arrive with the milestones that need them | |

Only the operator role can decide an approval. Setting a locked action to `false` in
`config/approval-policy.toml` stops the command centre from starting.

## Making a Short (Milestone 2)

Three kinds of job, each approved and reviewed by you:

1. **Narration** (`voice.kokoro-narration`, provider `local-cpu`): your script becomes a narration WAV, SRT
   captions and word timings.
2. **Scene images** (`image.sdxl-scenes`, provider `kaggle-free`): one SDXL image per scene, made on a free Kaggle
   GPU (or `mock.placeholder-image` for a quick test).
3. **Render** (`editing.vertical-short`, provider `local-cpu`): takes the approved images, narration and captions as
   inputs and makes a checked 1080×1920 MP4 plus its check report.

The worker runs Kokoro in its own environment and FFmpeg from your system; see [`cloud-workers.md`](cloud-workers.md).

## The production pipeline (Milestone 4)

```
AI Studio request ──start──> project
  sources ─┐
           └─> script vN ──approve──> storyboard vN ──approve──> production
                (checks)               (exact words)              ├─ narration job ─┐ approve, run,
                                                                  └─ image job(s)  ─┘ review results
                                                                     render job (v2) ── approve, run
                                                                     video + checklist ── approve ──> done
```

- **Requests** (ADR-024) are the AI Studio inbox. **Scripts** and **storyboards** are numbered versions that never
  change (ADR-025); `accc.services.drafts` holds what they share (versions, superseding, review).
- `accc.domain.writing` counts words the way the narration engine does, estimates length, and checks that a
  storyboard's scenes are the script's exact words. `accc.domain.originality` compares a script with earlier ones
  (ADR-026). Both are pure functions with unit tests.
- A **production** (`accc.services.productions`) records the jobs made from one storyboard and works out its
  **stage** (`awaiting_approval`, `results_review`, `ready_to_render`, `video_review`, `done`...) from those jobs and
  files each time it is read, so it can never disagree with them.
- The **editorial checklist** (`accc.services.editorial`, ADR-028) is checked inside the `accept_result` decision:
  a video cannot be approved without it, whatever the client.
- The **creative library** (`accc.services.library`, ADR-027) stores music under `data/media/library/`; adding a track
  to a project copies it in as an approved `music` file, so job inputs keep their one rule (approved files of the same
  project).

## Moving scenes (Milestone 8)

```
approved pictures (one take chosen per scene) + narration timings + the storyboard's actions
   ──animate──> clip job(s), 8 scenes each ── approve, run on Kaggle, watch and approve ──> clips
   ──render v4──> a scene with a clip plays it, a scene without one shows its picture with a camera move
```

- `accc.services.moving_scenes` creates the clip jobs (`video.wan-scenes`): each scene's chosen picture, what moves in
  it, and how long the scene is on screen, worked out from the narration with the renderer's own timing code.
- `accc.services.takes` keeps track of what each scene has and what the video uses. A clip belongs to the picture it
  was made from: choosing another take drops it. `null` in `clip_choices` means the operator wants the still picture.
- New stages: `ready_to_animate`, `clips_approval`, `animating`, `clips_review`, `clips_failed`. None of them blocks a
  Short for good: rendering with the pictures is always possible once no clip job is under way.
- Clips are **ingredients** (role `clips`), not finished videos (role `video`): they are approved by watching them,
  need no editorial checklist, and cannot be uploaded.
- `engine_config.helper_models` names the models that finish the clips (enlarging, smoothing). The licence policy
  checks them like the main model, on the clip job and on every video made from its clips (ADR-037).

## Kids episodes and characters (Milestone 5)

```
character ──create──> design project ──pose sheet job (Kaggle)──> sheet + cut-outs ──review──> approved cut-outs
          ──version (look, colours, voice, poses)──approve──> current version
storyboard scene: speaker + cast ──produce──> dialogue lines (one voice each) + empty backgrounds
                                              + cut-outs copied into the episode ──render──> animated episode
```

- `accc.services.characters` holds characters and their versions (`approve_character`), asks for pose sheets, checks a
  storyboard's cast (`resolve_cast`: approved characters of the channel, known poses, one character per position) and
  copies a version's cut-outs into an episode (`cast_into_project`), the way music joins a project (ADR-034).
- Productions with speakers send `lines` to `voice.kokoro-narration` v2; productions with a cast draw empty
  backgrounds (landscape by default) and render with `editing.animated-episode` instead of `editing.vertical-short`
  (ADR-035). Scripts of `episode` projects are not held to the three-minute Shorts limit.
- `accc.services.editorial.manual_items` adds the five kids items when the channel is made for kids (ADR-036).

## Publishing to YouTube (Milestone 6)

```
operator: Channels → Connect ──> Google's page (browser) ──> http://127.0.0.1:8000/?state&code
                                                               └─ routed to /api/youtube/callback:
                                                                  PKCE exchange, refresh token → credential store
approved video + checklist ──prepare──> upload (awaiting_approval) ──operator approves──> queued
   uploader in accc serve: resumable chunks, always private ──> uploaded ──> follows processing ──> YouTube Studio
```

- `accc.services.youtube` is the Google client: sign-in (PKCE), token refresh, `channels.list`, `videos.list` and the
  resumable upload. It touches no database. Two scopes only, `youtube.upload` and `youtube.readonly` (ADR-031).
- `accc.services.youtube_accounts` connects and disconnects channels (operator only) and hands out access tokens;
  `accc.services.youtube_signin` keeps the sign-ins in progress in memory (single use, ten minutes).
- `accc.services.tokens` keeps refresh tokens in the system credential store through `keyring` (ADR-032). The
  runtime holds the store and the Google connection, so tests swap in an in-memory store and a stand-in Google.
- `accc.services.uploads` prepares uploads (checks, audience, AI label, credits), decides `upload_private`
  approvals, and runs the uploader (ADR-033). `accc.domain.publishing` holds YouTube's metadata limits and builds the
  only upload body, always private.

## Files on disk

```
data/                                         ACCC_DATA_DIR; must be on a local disk
  accc.db                                     SQLite database (accc.db-wal and accc.db-shm appear while it runs)
  media/<project>/<job>/attempt-<n>/<file>    imported files (assets)
  staging/<job>/attempt-<n>/<file>            uploads in progress; removed when the attempt ends
  backups/accc-<time>-before-<revision>.db    automatic copies made before migrations (the newest 10 are kept)
  models/kokoro/                              model files from `accc tools install` (ACCC_MODELS_DIR)
tools/kokoro/.venv/                           the isolated Kokoro environment (inside the repository folder,
                                              ignored by Git)
```

Asset paths are stored relative to `data/media/` with forward slashes, so the database works on Windows and
Linux alike.

## Start-up and background work

`uv run accc serve` does this, in order:

1. Refuses to listen on any address other than `127.0.0.1`, `localhost` or `::1`, unless
   `ACCC_ALLOW_REMOTE_BIND=true` (not recommended).
2. Checks that the session key and the three role tokens are set, at least 32 characters long and all different.
3. Upgrades the database to the latest schema, after backing it up.
4. Loads `approval-policy.toml`, `providers.toml` and the workflow files, checks that they refer to each other
   correctly, and synchronises the database registries with them (rules in ADR-007).
5. Serves the API and the dashboard. Every 20 seconds (`ACCC_LEASE_SWEEP_SECONDS`) a maintenance task re-queues
   jobs whose lease expired and removes leftover upload folders. Every 3 seconds (`ACCC_UPLOAD_POLL_SECONDS`) the
   uploader starts the next approved YouTube upload, one at a time, and follows recent ones; uploads cut off by the
   last stop go back to the queue first. On shutdown, a running upload stops between chunks.

## Settings

Settings are environment variables with the prefix `ACCC_`. They are read from the environment and from `.env`,
which `uv run accc init` creates. Lists use JSON, for example `ACCC_ALLOWED_HOSTS='["127.0.0.1","localhost"]'`.

| Variable | Default | Meaning |
| :- | :- | :- |
| `ACCC_HOST`, `ACCC_PORT` | `127.0.0.1`, `8000` | Where the server listens. |
| `ACCC_ALLOW_REMOTE_BIND` | `false` | Allows a non-loopback address. Not recommended. |
| `ACCC_ALLOWED_HOSTS` | `["127.0.0.1","localhost","[::1]"]` | Host headers the server accepts (defence against DNS rebinding). |
| `ACCC_DATA_DIR` | `data` | Database, media, staging and backups. Keep it out of OneDrive and Google Drive. |
| `ACCC_SESSION_HOURS` | `12` | How long a dashboard sign-in lasts. |
| `ACCC_LEASE_SECONDS` | `120` | How long a claimed job stays with a worker that stops sending heartbeats. |
| `ACCC_HEARTBEAT_INTERVAL_SECONDS` | `15` | How often workers report progress. |
| `ACCC_LEASE_SWEEP_SECONDS` | `20` | How often expired leases are looked for. |
| `ACCC_MAX_JOB_ATTEMPTS` | `3` | Attempts per job before it fails for good. |
| `ACCC_PROVIDER_VERIFICATION_MAX_AGE_DAYS` | `180` | A remote provider's free-tier facts must be newer than this. |
| `ACCC_MAX_UPLOAD_BYTES` | `536870912` (512 MiB) | The largest single output file. Workflows and media types can set lower limits. |
| `ACCC_SECRET_KEY`, `ACCC_OPERATOR_TOKEN`, `ACCC_AGENT_TOKEN`, `ACCC_WORKER_TOKEN` | generated by `accc init` | The session signing key and the three role tokens ([`security.md`](security.md)). |
| `ACCC_HOME` | the repository folder | Where `config/`, `workflows/` and `.env` are found. |
| `ACCC_TOOLS_DIR` | `tools` | Where the isolated tool environments live (`tools/kokoro`). |
| `ACCC_MODELS_DIR` | `<data>/models` | Where downloaded model files live. |
| `ACCC_FFMPEG`, `ACCC_FFPROBE` | found on PATH | FFmpeg programs, read by the worker. |
| `ACCC_CAPTION_FONT` | a bold system font | Font file for burned-in captions (Arial Bold on Windows), read by the worker. |
| `ACCC_KAGGLE_USERNAME` | none | Your Kaggle username (not a secret), needed for image jobs on Kaggle. |
| `ACCC_KAGGLE_CLI` | `tools/kaggle/.venv` | The Kaggle CLI program, read by the worker. |
| `ACCC_YOUTUBE_CLIENT_ID`, `ACCC_YOUTUBE_CLIENT_SECRET` | none | Your Google Cloud OAuth client of type "Desktop app", for YouTube uploads ([`youtube-setup.md`](youtube-setup.md)). |
| `ACCC_UPLOAD_POLL_SECONDS` | `3` | How often the uploader looks for approved uploads. |

Less common: `ACCC_ENVIRONMENT` (`development`, `production` or `test`), `ACCC_DATABASE_URL` (SQLite only),
`ACCC_CONFIG_DIR`, `ACCC_WORKFLOWS_DIR` and `ACCC_DASHBOARD_DIST`.

## Dashboard (`apps/dashboard/`)

A React single-page app. `npm --prefix apps/dashboard run build` writes it to `apps/dashboard/dist/`, and
`accc serve` serves it from the same address as the API. Sharing one origin means no CORS is needed and the
session cookie can be `SameSite=Strict`.

Pages: Overview, Studio (requests and pitches), Approvals (waiting and decided; generation requests show their
input files, scripts and storyboards show their full text and checks, a finished video carries its editorial
checklist), Jobs and job detail (with the check report of a render), Projects and project detail (the pipeline:
script, storyboard, sources and production; the job request form, built from the workflow's parameter schema, and
pickers for input files), Videos, Library (music with licences), Channels (with the profile editor), Providers (with
workers, models and workflows), Audit log, and sign-in.

The only runtime libraries are React and React DOM. Routing, polling and the API client are small in-house
modules, and the API types are generated from the backend's schema (ADR-010 and ADR-011).

## Worker runtime (`cloud-workers/shared/accc_worker/`)

The code a worker runs: claim, heartbeat, run a handler, upload, complete or fail. It uses only the Python
standard library (Python 3.10+), so the same package can run on the Acer and later inside a free notebook. The
protocol and how to write a handler are in [`cloud-workers.md`](cloud-workers.md).
