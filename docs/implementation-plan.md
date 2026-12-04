# Implementation plan

Status: **Milestone 1 complete on this branch (pull request #1), waiting for your review.** All acceptance
criteria pass in tests on Linux. The Windows half of criterion 1 still needs one run of the setup on the Acer.
Last updated 4 December 2026.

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

## M1 — Foundation and mock vertical slice (this milestone)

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

## M2 — Local media tools (CPU only)

- `local-cpu` provider; the local worker runs tools in **isolated environments** (they never share the control plane's
  Python packages).
- **Narration:** Kokoro-82M through `kokoro-onnx` on CPU (Apache-2.0 weights). espeak-ng installed separately.
- **Captions:** timing from the narration; faster-whisper for alignment and for imported footage.
- **Rendering:** FFmpeg templates for vertical 1080×1920 Shorts — image pans and zooms, narration, optional
  licensed music, burned-in captions, loudness normalisation.
- **Export validation:** ffprobe checks (resolution, duration, codecs, frame rate, loudness, size).
- Worker input downloads (protocol: job inputs), `exports` table, Video Review page.
- Acceptance: a vertical MP4 with real narration and captions, made entirely on the Acer, passes validation.

## M3 — First free cloud worker

- Folder transport for job bundles (Google Drive for Colab) and/or the Kaggle API runner.
- Notebook rules: headless, finite batch, no tunnel, no secrets in cells, partner nodes disabled.
- Image model benchmark on a free T4: SDXL vs FLUX.2 [klein] 4B; record runtime and memory in the provider matrix.
- Workflow validator rejects ComfyUI partner/API nodes.
- Acceptance: one image job completes on a free GPU and imports; an interrupted notebook recovers.

## M4 — AI entertainment Short pipeline

- Request inbox ("AI Studio"), versioned scripts, storyboards and scenes, research/source records.
- Claude Code agents/skills for the pipeline roles (Production Manager, Scriptwriter, Storyboard Artist, Quality
  Reviewer first), working through the CLI — later an MCP server.
- Editorial checklist; anti-repetition checks (templates must not produce low-value mass content).
- Acceptance: one entertainment Short reaches approval.

## M5 — Kids animation

- Character library with immutable versions (profile, palette, reference images, voice profile, relationships).
- Consistent-character image workflow; low-compute animation (pans, zooms, pose swaps, compositing).
- Kids-content checklist and "Made for Kids" setting.
- Acceptance: one original episode with a consistent character passes review.

## M6 — YouTube private upload

- OAuth installed-app flow, least-privilege `youtube.upload` scope, per-channel tokens in Windows Credential Manager.
- Upload always sends `privacyStatus: private`, plus `selfDeclaredMadeForKids` and `containsSyntheticMedia`.
- Quota tracking (100 uploads/day bucket), upload records, public release as a separate approval.
- Acceptance: an approved export uploads privately.

## M7 — VODPulseClips connector

- File-based import (manifest JSON in a watched folder) or a documented CLI hand-off. No change to that project.
- Acceptance: a completed clip imports and is tracked centrally.

## M8 — Later

- YouTube Analytics API snapshots, MCP server for Claude Code, Wan 2.2 TI2V-5B and LTX-2.x experiments.

---

## Windows compatibility assessment (local stack)

| Component | Windows | Notes |
|---|---|---|
| Python 3.13 via uv | Yes | uv installs Python itself; no separate installer needed |
| FastAPI + Uvicorn | Yes | plain Uvicorn (uvloop is not available on Windows and is not used) |
| SQLite + SQLAlchemy + Alembic | Yes | keep `data/` on a local disk, not in Drive/OneDrive |
| Node.js 22.12+ (26 LTS recommended) + Vite 8 | Yes | `winget install OpenJS.NodeJS.LTS`; only needed to build the dashboard |
| File names | Handled | Windows reserved names (`CON`, `NUL`, …) and characters are rejected in code |
| FFmpeg (M2) | Yes | `winget install Gyan.FFmpeg` |
| kokoro-onnx / faster-whisper (M2) | Yes | CPU wheels available; espeak-ng MSI for Kokoro |
| Google Drive for desktop (M3) | Yes | exchange folder only, never the database |
| keyring → Credential Manager (M6) | Yes | OAuth tokens never in files |

I could not inspect the Acer directly from this cloud session. `accc doctor` performs these checks on the machine it
runs on — run it on the Acer after setup and share the output if anything fails.

## Open questions for you (none block M1)

1. Acer specifications (CPU, RAM, free disk) — affects M2 render settings.
2. Which free cloud accounts you already have (Google for Colab/Drive, Kaggle with phone verification, Hugging Face).
3. Where VODPulseClips lives and in what form it outputs finished clips and metadata (affects M7 only).
4. Channel names and whether any channel will be monetised (monetised channels get the stricter licence rule).
