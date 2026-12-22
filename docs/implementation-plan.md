# Implementation plan

Status: **Milestones 1 and 2 done** (merged; set up on the Acer under Windows 11). **Milestone 3 merged**; its
first real run waits for your Kaggle account. **Milestone 4 done** (merged; the first real Short was made on the
Acer with SDXL pictures from Kaggle). **Visual-quality milestone built on its branch, waiting for your review;**
then Milestones 6, 5, 7 and 8, in that order (your choice). Last updated 5 December 2026.

This plan turns the blueprint's eight roadmap phases into milestones that each end in something you can run and
check. Every milestone keeps the same rules: zero additional spend, private-first publishing, VODPulseClips untouched,
tests and docs with the code.

## How the work is split

The blueprint separates two things, and so does this plan:

- **Control plane** — the command centre on the Acer: dashboard, API, database, job queue, approvals, policy.
  This must work first, and it needs no GPU.
- **Compute plane** — the workers that actually make media: a local worker on the Acer for CPU tools, and temporary
  free cloud notebooks for GPU models.

So we build the control plane completely, prove it with a **mock provider**, then plug in real tools one at a time.
A new tool is "just another provider" — the rest of the system does not change.

## Milestone overview

| Milestone | Blueprint phase | Goal | Acceptance check |
|---|---|---|---|
| **M1 Foundation + mock vertical slice** | 1 Foundation, 2 Worker framework | The whole workflow runs with fake media | Create channel → project → job → approval → mock worker → review → approve, all recorded |
| M2 Local media tools | 3 (voice, captions), 4 Rendering | Real narration, captions and vertical render on the Acer's CPU | Vertical MP4 with Kokoro narration and captions passes export validation |
| M3 First free cloud worker | 2 (remote), 3 (image) | One real image model on a free GPU | Image job runs on Colab or Kaggle and imports with full audit trail |
| M4 Entertainment Short | 5 Entertainment | Idea → script → storyboard → scenes → render → review | One entertainment Short reaches approval |
| M5 Kids animation | 6 Kids animation | Character library + low-compute animation | One original episode with a consistent character passes review |
| M6 YouTube private upload | 7 YouTube | OAuth, private upload, metadata, tracking | Approved export uploads privately |
| M7 VODPulseClips connector | 8 VODPulse connector | Import finished clips without touching that project | A completed clip imports and is tracked |
| M8 Later | — | Analytics, MCP server, video-model experiments | Decided after M4 |

Each milestone is reviewed with you before the next starts.

---

## M1 — Foundation and mock vertical slice — done

### Goal

Prove the control plane end to end without GPUs, paid services or external accounts.

### What gets built

1. **Repository foundation** — layout from blueprint §14 (corrected, see `blueprint-review.md` §6), uv workspace for
   Python, Vite/React/TypeScript dashboard, `.env.example`, `.gitignore`, docs.
2. **Backend (FastAPI)** — app factory, settings from environment, SQLite with WAL and foreign keys, SQLAlchemy 2.1
   models, Alembic migrations, automatic database backup before migrations.
3. **Domain rules (pure code, fully tested)**
   - Provider policy: cost classes `free / trial / paid / unknown`; deny by default; verification date required.
   - Model licence policy: monetised channels only use models cleared for commercial use.
   - Job state machine: the blueprint's states plus retry and lease-expiry paths; every transition recorded.
   - Approval matrix: generation approval (configurable), result review, locked actions that can never be automatic.
4. **Roles** — `operator` (you, in the dashboard), `agent` (Claude Code through the CLI), `worker` (compute workers).
   Only the operator can decide approvals or change provider settings.
5. **Registries** — providers and models from `config/providers.toml`, workflows from `workflows/**/*.json`.
   Workflow versions are immutable (a changed file needs a new version number).
6. **Worker protocol v1 (HTTP pull)** — claim with a lease, heartbeat, upload outputs, complete or fail. Leases
   expire so an interrupted worker never loses a job.
7. **Mock provider** — a local worker that makes a placeholder image (PNG), mock narration (WAV) and timed captions
   (SRT). Pure standard-library Python: no GPU, no network.
8. **Result import** — outputs are checked (allowed type, real file signature, size, checksum, safe filename) and
   registered as assets; a review approval is created.
9. **Dashboard** — sign-in, overview counters, channels, projects (with job submission and asset previews), job queue,
   approval centre, provider registry, audit log.
10. **CLI `accc`** — `init`, `serve`, `worker`, `doctor` (environment check, including the zero-spend check), database
    and registry commands, and agent commands Claude Code can use (projects, jobs, approvals list).
11. **Claude Code setup** — `CLAUDE.md` rules, `.claude/settings.json`, one skill describing how to operate the
    command centre.
12. **Tests** — unit, integration, worker-failure, end-to-end and security tests.

### Acceptance criteria

1. Fresh clone → documented setup commands → dashboard opens on `http://127.0.0.1:8000` (Windows and Linux).
2. Channels and projects can be created and survive a restart.
3. A job for a paid, unknown or unverified provider is refused with recorded reasons.
4. A generation job waits in `awaiting_approval` until the operator approves it.
5. The mock worker claims the job, reports progress, uploads files and completes it; files become assets.
6. A review approval appears; the operator previews the image/audio/captions and approves or rejects.
7. Every job transition is in `job_events`; approvals and provider changes are in the audit log.
8. Interrupted worker → lease expiry → job re-queued; retryable failure → automatic retry up to the limit;
   duplicate or stale completion → rejected; cancel during a run → worker stops.
9. The agent role can create projects and jobs but cannot decide approvals or change provider policy.
10. All tests pass.

### Dependencies introduced in M1 (and why)

| Dependency | Why | Cost |
|---|---|---|
| uv | Installs Python and project dependencies reproducibly on Windows and Linux | Free, open source |
| FastAPI, Uvicorn, Pydantic, pydantic-settings | Backend API (blueprint stack) | Free |
| SQLAlchemy, Alembic | Database models and migrations (blueprint: migrations from day one) | Free |
| Typer | The `accc` command line | Free |
| jsonschema | Validates job parameters against each workflow's schema | Free |
| httpx2 | CLI client and tests (replaces `httpx`, which Starlette deprecated: ADR-009) | Free |
| React, React DOM | Dashboard runtime: the only two runtime packages (ADR-010) | Free |
| Vite, TypeScript 7, `@vitejs/plugin-react`, Vitest | Dashboard build, type checking and tests (Node.js 22.12+) | Free |
| pytest, ruff | Python tests and linting | Free |

Changed during M1: React Router, TanStack Query and openapi-fetch were dropped in favour of small, tested in-house
modules (ADR-010), and the dashboard's API types are generated by Python instead of `openapi-typescript`, which
requires TypeScript 5 (ADR-011).

Not installed in M1 (on purpose): FFmpeg integration, Kokoro, faster-whisper, ComfyUI, Google/YouTube libraries,
Kaggle, PyTorch. They arrive with the milestone that needs them.

---

## M2 — Local media tools (CPU only) — done

### What was built

- **Job inputs.** A workflow can take approved files from earlier jobs of the same project (scene images,
  narration, captions). The worker downloads them with its lease and checks each SHA-256. The licence rules
  follow the files: an image made by a non-commercial model cannot reach a monetised channel by being rendered
  into a video.
- **`local-cpu` provider** (now `available`; you switch it on in the dashboard).
- **Narration:** `voice.kokoro-narration` — Kokoro-82M through `kokoro-onnx` 0.6.1, in its own isolated
  environment (`tools/kokoro`, pinned by `uv.lock`). Model files are downloaded by `uv run accc tools install` and
  checked against SHA-256 values recorded in `config/tools.toml`. espeak-ng comes bundled (no separate install).
  Outputs: narration WAV, SRT captions and word timings. Speed on a 4-core CPU: about 0.3× real time.
- **Captions:** sentence timing is exact (one sentence is synthesised at a time); word timing inside a sentence is
  estimated from phoneme lengths, anchored on the pauses after commas.
- **Rendering:** `editing.vertical-short` — FFmpeg turns images + narration + captions into a 1080×1920 MP4:
  slow zooms and pans, burned-in captions, loudness normalised to -14 LUFS (±0.3) with a true-peak ceiling.
- **Export validation:** ffprobe and a loudness measurement check codec, resolution, pixel format, frame rate,
  audio codec and rate, duration, size, loudness and true peak. A failed check fails the job, so a broken export
  never reaches review; the report is kept with the video.
- **Dashboard:** input file pickers on the job form, input previews on the approval card, a Videos page, the
  check report shown as a table.
- **CLI:** `accc tools check|install`, `accc jobs create --input role=asset-id`, `accc assets list --status`,
  `accc worker` offering only the engines that are ready, and new `accc doctor` checks (tools, and the Windows
  TypeScript compiler problem met during the M1 setup).

### Changed from the plan (and why)

- **faster-whisper alignment: deferred** to the milestone that imports footage (M7). Our own narration has known
  text and exact sentence timing, which is enough for burned-in captions. Its licences are still unreviewed, so the
  policy keeps refusing it.
- **Background music: deferred to M4**, with the creative library, so every track carries a recorded licence.
- **`exports` table: deferred to M6.** The video and its check report are assets of the render job; an export record
  is only needed once uploads (titles, descriptions, privacy) exist. The "Video Review page" is the Videos page plus
  the existing review approval.

### Acceptance check

A vertical MP4 with real Kokoro narration and captions, made entirely on the CPU, passes validation: tested by
`test_a_real_kokoro_narration`, `test_a_real_render_passes_its_checks`, the end-to-end test
`test_approved_media_renders_into_a_vertical_short`, and a browser run of the whole flow in the dashboard.
Still to do on the Acer: `uv run accc tools install`, then one narration and one render.

## M3 — First free cloud worker — merged (first real run waits for your Kaggle account)

### What was built

- **Kaggle behind the local worker** (ADR-021). The worker on the Acer holds the job's lease and sends the work to
  Kaggle as a new version of one private, headless notebook (`accc-scene-images`), using the official Kaggle CLI
  in its own environment (`tools/kaggle`). It waits, downloads the results, and uses them only if they belong to
  this job and attempt. No tunnel, nothing running on Kaggle between jobs.
- **`image.sdxl-scenes` v1:** one SDXL image per scene (up to 8 per job), 768×1344 by default, run with
  diffusers 0.43 in fp16 on a T4. The notebook keeps Kaggle's own torch and loads only `safetensors` weights.
- **Benchmark built in:** every job records the GPU, peak GPU memory and seconds per image in its metrics, so your
  first real run gives the T4 figures the plan asked for.
- **Setup and safety:** `accc tools install kaggle`; your sign-in stays with the Kaggle CLI (ADR-023);
  `ACCC_KAGGLE_USERNAME` in `.env`; guard rails stop Claude Code from reading your `.kaggle` folder or printing a
  token.
- **Dashboard:** list parameters (the scenes) are written one per line.

### Changed from the plan (and why)

- **diffusers instead of ComfyUI** for the first cloud model (ADR-022): fewer moving parts in a notebook. The check
  that refuses ComfyUI's paid partner/API nodes arrives with the ComfyUI engine.
- **Colab (folder transport) not built yet:** Kaggle can be driven unattended from the Acer, Colab cannot. Colab can
  follow with the same manifest if you want it.
- **SDXL vs FLUX.2 [klein] 4B benchmark: half done.** SDXL is integrated and measures itself on every run. FLUX.2
  [klein] 4B (24 GB of files, made for bf16, which the T4 lacks) waits for a test on your account.

### Acceptance check

Tested here without a GPU: the notebook script ran for real with a tiny SDXL test model on the CPU
(`test_the_remote_script_makes_images`), and the whole path — push, status, output, checks, import — ran through
the real server, CLI and worker against a stand-in for the Kaggle CLI (`test_scene_images_come_back_from_kaggle`),
including failures, an earlier run's output and cancellation. **Still to do with you:** sign in to Kaggle, then
run one image job on a real T4 (about 30 GPU hours a week are free).

## M4 — AI entertainment Short pipeline — done

### What was built

- **AI Studio** (ADR-024): a request inbox in the dashboard. Your requests are open at once; Claude Code's pitches
  wait for you. Starting a request creates its project.
- **Research, scripts and storyboards** (ADR-025): sources with the passage that supports each fact; script versions
  with their stated facts linked to sources; storyboard versions whose scenes reuse the approved script's exact words,
  each with a picture description. You review every version (on by default; can be switched off).
- **Originality and length checks** (ADR-026): near-copies of earlier scripts, template openings and endings,
  similar titles, the channel's target length and the three-minute Shorts limit. They warn; you decide.
- **Productions** (ADR-025): `produce` makes the narration and image jobs of an approved storyboard; `render` makes
  the video from the approved results. Render v2 starts each image on its first spoken word and can lay a music bed
  under the voice, ducked while it speaks.
- **Creative library** (ADR-027): music you add with its licence record; the licence rules apply when a track joins a
  project and on every job that uses it.
- **Editorial checklist** (ADR-028): automatic items plus five things only you confirm, and the synthetic-content
  decision, before a video can be approved. Claude Code's quality reviewer can add a report.
- **Claude Code roles** (ADR-029): the Production Manager skill and the Scriptwriter, Storyboard Artist and Quality
  Reviewer subagents, working through new CLI commands (`accc requests`, `sources`, `scripts`, `storyboards`,
  `productions`, `reviews`, `library`, `assets download`).
- **Dashboard:** Studio and Library pages, the pipeline on each project page, approval cards for scripts and
  storyboards, the checklist on video approvals, and a channel profile editor.

### Changed from the plan (and why)

- **Scenes live inside storyboard versions** (JSON), not in a table of their own: a scene never changes without its
  storyboard, and versions stay whole.
- **Music joined this milestone** (it was deferred here by ADR-020), with the creative library in the database instead
  of metadata files (ADR-027).
- **Research is part of the scriptwriter's job**, not a separate agent yet: the scriptwriter records every source it
  uses, and the quality reviewer checks the facts against them.
- **MCP server still deferred:** the CLI covers every step.

### Acceptance check

One entertainment Short reached approval through the real dashboard: a Studio request, a script and a storyboard
written through the agent's API and approved, narration by Kokoro, placeholder pictures, a library track, a real
FFmpeg render whose four scenes start on their own words, a quality report, the completed checklist and your
approval (browser run, no console errors). `test_a_short_goes_from_request_to_approval` repeats that path through
the real CLI, server and worker. **Still to do with you:** the same with SDXL pictures from Kaggle once your account
is connected.

## VQ — Visual quality — done

Added after the first real Short, before Milestone 6, so Shorts look their best before they reach YouTube (ADR-030).

- **Editing (render v3, free, on the laptop):** pop captions where the spoken word lights up, a camera move per
  scene, transitions centred on the cuts, colour grades, soft scene-change sounds, and pacing at 2–3 seconds a
  picture.
- **Pictures (SDXL v2, on Kaggle):** up to four takes per scene to choose from, and a sharpening pass that redraws
  each image at the full 1080×1920.
- **Pipeline and agents:** takes chosen per scene (dashboard or CLI), style from the channel profile, the storyboard
  artist directs shots (size, lens, light, camera move), and Produce is offered again after a rejected video.

**Acceptance check:** a styled render of real SDXL frames with real narration passed every export check; the real
SDXL v2 script made sharpened takes on the CPU with a tiny model; takes were chosen and rendered through the API and
the dashboard. **Still to do with you:** one Short with two takes per scene on Kaggle.

## M5 — Kids animation — done

Built after M6 (your order: 6, 5, 7, 8). Facts checked on 5 Dec 2026 (licences, YouTube's kids rules).

### What was built

- **Characters** (ADR-034): a Characters page and `accc characters`. Each character has versions you approve: look,
  colours, personality, a Kokoro voice, relationships and its poses. A pose sheet job draws the character in two to
  four poses side by side on Kaggle (`image.character-sheet`); each pose is cut out of the white background (no model
  needed). Episodes reuse the approved cut-outs, so a character looks the same everywhere.
- **Dialogue** (ADR-035): narration v2 speaks lines in different voices; each storyboard scene can name its speaker.
- **Animated episodes** (ADR-035): storyboard scenes list who is on screen (pose, left/centre/right, slide or pop
  entrance). Production draws empty backgrounds (landscape, `image.sdxl-scenes` v3) and copies the cut-outs in; the
  render (`editing.animated-episode`) adds a gentle camera, a sway, a bounce on each speaker's words and the entrances.
- **Kids rules** (ADR-036): a made-for-kids channel's checklist has five more items only you tick (safe, no promotion,
  kind, easy to follow, honest), and uploads say "made for kids". The channel template is `channels/kids/`.
- **Agents:** the Production Manager designs characters and makes episodes; the scriptwriter writes lines for young
  children; the storyboard artist casts scenes; the quality reviewer checks the kids items.

### Changed from the plan (and why)

- **No IP-Adapter:** its image encoder's model card puts deployed use, commercial or not, out of scope; consistency
  comes from reusing cut-outs instead (stronger, and free of that question).
- **No rembg:** its default background-removal model is non-commercial; a flood fill from the sheet's plain edge does
  the job for drawn characters.
- **Pose swaps, not mouth shapes:** several aligned pictures per pose would be needed; the speaking bounce carries the
  dialogue instead (Milestone 8 can add more).

### Acceptance check

In the real dashboard (browser run, no console errors): two characters designed from pose sheets (a stand-in for
Kaggle supplied the art), their versions approved, a kids request turned into an episode project, a storyboard with
speakers and a cast, real Kokoro dialogue in three voices, and a real FFmpeg episode that passed every check, with the
characters where the storyboard put them; the kids checklist on its approval. The render, cut-outs and dialogue are
also tested on their own (real FFmpeg and Kokoro). **Still to do with you:** draw your first real character on Kaggle
and make one original episode.

## M6 — YouTube private upload — done

Built before M5 (your choice), so finished Shorts can reach YouTube. Facts checked on 5 Dec 2026; set-up guide:
`docs/youtube-setup.md`.

### What was built

- **Connecting a channel** (ADR-031): Channels → Connect YouTube opens Google's page in your browser (desktop-app
  sign-in with PKCE, back to `http://127.0.0.1:8000`). Only you can connect or disconnect; the agent sees which
  channels are connected, never a token.
- **Two permissions only:** `youtube.upload` and `youtube.readonly`. Neither can edit, publish or delete a video,
  so making a video public stays in YouTube Studio, by hand.
- **Sign-ins in Windows Credential Manager** (ADR-032) through `keyring`, the milestone's one new dependency.
- **Uploads** (ADR-031, ADR-033): an approved video with a complete checklist gets a prepared upload (title,
  description, tags, category; audience from the channel; AI label from the checklist; music credits added) and an
  `upload_private` approval. The server uploads it in resumable chunks, always private, then follows YouTube's
  processing. Temporary failures resume or retry by themselves; others stop with a message and a Retry button.
- **Agent:** `accc youtube status` and `accc uploads prepare | list | show | wait | check`; the Production Manager
  skill ends with a prepared upload for you to approve.
- **Dashboard:** the YouTube section on Channels, the upload form and upload cards (progress, Studio link) on each
  project, and the upload approval card.

### Changed from the plan (and why)

- **A second, read-only permission** (`youtube.readonly`): `youtube.upload` alone cannot tell which YouTube channel
  a sign-in belongs to, and you should see that before anything is uploaded.
- **Public release is not an approval in the command centre** but your own step in YouTube Studio: the command
  centre holds no permission that could publish, which is stronger than any approval.
- **No `exports` table:** an upload record points at the approved video asset; that was enough.

### Acceptance check

Through the real API and the real uploader against a stand-in for Google (PKCE, scopes, chunked resumable uploads,
dropped connections, quota and refused sign-ins): approved videos upload privately with the right audience and AI
label, byte for byte; nothing uploads without your approval. The dashboard was driven in a browser through connect,
prepare, approve, upload and processing (no console errors). **Still to do with you:** create your Google Cloud
client (about 15 minutes, `docs/youtube-setup.md`), connect your channel, and upload one Short privately.

## M7 — VODPulseClips connector

- File-based import (manifest JSON in a watched folder) or a documented CLI hand-off. No change to that project.
- Acceptance: a completed clip imports and is tracked centrally.

## M8 — Later

Three separate parts; each is decided on its own.

- **Moving scenes** — built, in review (below).
- **YouTube Analytics**: views, watch time and where viewers stop watching, saved over time. Needs one more read-only
  permission and one reconnect.
- **MCP server** for Claude Code: not needed so far, because the `accc` commands cover everything.

### Moving scenes: AI video clips instead of still pictures — built, in review

Done before M7 (your choice), because scenes in motion hold viewers better than pictures with transitions. Models,
licences and Kaggle's limits checked on 22 Dec 2026 (ADR-037, `docs/provider-matrix.md`).

**What was built**

- **Clips on Kaggle** (`video.wan-scenes`): Wan 2.2, a 14-billion-parameter image-to-video model with an open licence
  (Apache-2.0), in a version that needs 4 steps, spread over the two free GPUs. Your approved picture is the clip's
  first frame; a sentence says what moves. Clips are enlarged to 1080x1920 and smoothed to 30 frames a second.
- **A new step in the pipeline**, between approving the pictures and the render: bring all scenes to life, or one to
  try first; watch the clips; keep a clip, make another, or keep the still picture for that scene.
- **The render** (`editing.vertical-short` v4) plays a scene's clip where there is one, in time with the narration.
- **Agents:** the storyboard artist writes what moves in each scene and paces for clips; the Production Manager asks
  for the clips; the quality reviewer checks them for odd movement.
- **Correct colours in every render:** they were slightly off in all earlier versions (ADR-037).

**Still to do with you:** the first real run on your Kaggle account. Start with one scene: the job page then shows how
many minutes it took, and you see the quality before you spend more of the week's GPU time.

---

## Windows compatibility assessment (local stack)

| Component | Windows | Notes |
|---|---|---|
| Python 3.13 via uv | Yes | uv installs Python itself; no separate installer needed |
| FastAPI + Uvicorn | Yes | plain Uvicorn (uvloop is not available on Windows and is not used) |
| SQLite + SQLAlchemy + Alembic | Yes | keep `data/` on a local disk, not in Drive/OneDrive |
| Node.js 22.12+ (26 LTS recommended) + Vite 8 | Yes | `winget install OpenJS.NodeJS.LTS`; only needed to build the dashboard. In PowerShell use `npm.cmd` (script execution policy). If the build says "Unable to resolve @typescript/typescript-win32-x64", `accc doctor` prints the one-line fix |
| File names | Handled | Windows reserved names (`CON`, `NUL`, …) and characters are rejected in code |
| FFmpeg (M2) | Yes | `winget install Gyan.FFmpeg` |
| kokoro-onnx (M2) | Yes | Windows wheels for onnxruntime and espeakng-loader (espeak-ng bundled, no MSI needed) |
| faster-whisper (later) | Yes | CPU wheels available; deferred to M7 |
| Google Drive for desktop (M3) | Yes | exchange folder only, never the database |
| keyring → Credential Manager (M6) | Yes | YouTube sign-ins never in files (ADR-032) |

The Acer, from `accc doctor` (4 December 2026): Windows 11, 8 logical CPUs, 7.8 GB RAM, 52 GB free, FFmpeg 9.1
(gyan.dev full build), Node 26.14, Python 3.13.3. That is enough for M2: Kokoro uses well under 1 GB, and renders
default to the `standard` quality preset (`draft` is faster if a render feels slow).

## Open questions for you

1. Kaggle: your username, and whether your account is phone-verified (GPU and internet need it). M3's first real
   run waits for this; connecting an account is always yours to do.
2. Where VODPulseClips lives and in what form it outputs finished clips and metadata (affects M7 only).
3. Channel names and whether any channel will be monetised (monetised channels get the stricter licence rule).
