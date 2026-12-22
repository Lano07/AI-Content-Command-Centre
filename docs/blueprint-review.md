# Blueprint review: technical issues and outdated items

Reviewed: **4 December 2026**, against *Claude AI Content Command Centre – Technical Blueprint v1.0 (3 December 2026)*.

The blueprint itself says repository activity, licences and free-tier terms change, and must be checked before
building. This document records what was checked, what has changed, and what we decided because of it.

Each item uses the same shape:

- **Blueprint says** – the claim or assumption in the PDF.
- **Current state** – what the official source says today (with link).
- **Impact / decision** – what it means for this project.

Severity: **Critical** = would break the zero-spend rule or the design; **High** = changes the plan;
**Medium** = changes a later phase; **Low** = wording or link only.

---

## 1. Zero-spend risks the blueprint does not cover

### 1.1 The Claude API is billed separately from the Claude subscription — Critical

- **Blueprint says:** "Claude is the only paid subscription." The dashboard has an "AI Studio" for natural-language
  requests.
- **Current state:** The Claude subscription (Pro/Max) covers Claude Code and claude.ai. The Claude **API** is billed per
  token to a separate Console account (for example Claude Opus 5.5 costs $4 / $20 per million input/output tokens).
  If the environment variable `ANTHROPIC_API_KEY` is set, Claude Code uses that key **instead of** the subscription;
  in non-interactive mode (`claude -p`) it always uses it
  ([Claude Code env vars](https://code.claude.com/docs/en/env-vars),
  [Anthropic help: API key environment variables](https://support.claude.com/en/articles/12304248)).
- **Impact / decision:**
  - The command centre **never calls the Claude API**. Claude Code (running on your subscription) is the
    orchestrator and talks to the command centre through its CLI and HTTP API — never the other way round.
  - "AI Studio" becomes a request inbox that Claude Code reads (Milestone 4), not a chat box that calls a paid API.
  - `.env.example` contains no Anthropic key, and `accc doctor` **fails** if `ANTHROPIC_API_KEY` or
    `ANTHROPIC_AUTH_TOKEN` is set, because that would silently move Claude Code onto paid API billing.

### 1.2 ComfyUI contains paid "Partner Nodes" — Critical

- **Blueprint says:** ComfyUI is the core candidate; Comfy Cloud is excluded.
- **Current state:** Ordinary local ComfyUI ships "API Nodes", now called **Partner Nodes**, which call closed models
  using prepaid Comfy credits. They can be switched off with the launch flag `--disable-api-nodes` (newer builds:
  `--disable-partner-nodes`) ([Comfy docs: Partner Nodes](https://docs.comfy.org/tutorials/partner-nodes/overview)).
- **Impact / decision:** Excluding Comfy Cloud is not enough. When ComfyUI is adopted (Milestone 3):
  launch it with partner nodes disabled, and our workflow validator **rejects any workflow containing a partner/API
  node** before it can be queued.

---

## 2. Cloud compute assumptions

### 2.1 Google Colab free tier forbids parts of the "worker" idea — High

- **Blueprint says:** Colab is the main notebook candidate; use a pull-based worker; a temporary authenticated tunnel
  only after a security review.
- **Current state** ([Colab FAQ](https://research.google.com/colaboratory/faq.html)):
  - Disallowed on all managed runtimes: "connecting to remote proxies", "creating deepfakes", "file hosting, media
    serving, or other web service offerings".
  - Disallowed on free runtimes (may be terminated without warning): "remote control such as SSH shells",
    "bypassing the notebook UI to interact primarily via a web UI", "running distributed computing workers".
  - Free notebooks run "for at most 12 hours"; GPUs are not guaranteed; limits are not published.
- **Impact / decision:**
  - No tunnels from Colab and no ComfyUI web UI on Colab. ComfyUI or diffusers run **headless inside notebook cells**.
  - The Colab notebook runs a **finite batch** of jobs that were queued before it started, then stops. It does not sit
    in an endless polling loop (that would look like a "distributed computing worker").
  - The person starts the notebook by hand. Unattended Colab production is not a goal.

### 2.2 A remote notebook cannot "pull" from a home PC — High

- **Blueprint says:** pull-based worker first; storage-backed job manifest only "if direct inbound networking is
  unavailable".
- **Current state:** The Acer sits behind a home router. A Colab or Kaggle notebook can only reach it through a public
  endpoint (a tunnel), which the blueprint and Colab's rules both discourage.
- **Impact / decision:** For cloud notebooks the **storage-backed job exchange is the primary design**, not the fallback:
  - Colab: job bundles in a Google Drive folder (Drive for desktop on the Acer + `drive.mount` in Colab).
  - Kaggle: the Kaggle API pushes a notebook plus a job dataset and downloads its outputs — no inbound networking.
  - The HTTP pull protocol remains for **local** workers on the Acer (mock worker now, FFmpeg/Kokoro worker in M2).
  - Both transports share one job manifest format (see `docs/cloud-workers.md`).

### 2.3 Hugging Face ZeroGPU: free hosting is possible, but the quota is tiny — Medium

- **Blueprint says:** hosted demos/community GPU; usage limited.
- **Current state** ([ZeroGPU docs](https://huggingface.co/docs/hub/spaces-zerogpu)): free accounts in good standing
  (verified e-mail, account older than 30 days) can host up to 2 ZeroGPU Spaces. Daily GPU quota: 2 minutes
  unauthenticated, **5 minutes for a free account**, 40 minutes for PRO. Going past the quota requires PRO plus
  prepaid credits ($1 per 10 minutes). Hardware is now half an NVIDIA RTX Pro 6000 Blackwell (48 GB).
- **Impact / decision:** Free use cannot overrun into billing, so it is allowed, but 5 minutes a day is only good for an
  occasional image test. Registered as `free` / `planned`; not a production route.

### 2.4 Kaggle quotas — Medium

- **Current state:** about 30 GPU-hours per week (the number floats and is shown in account settings), 12-hour
  sessions, T4 or P100 GPUs, phone verification required for GPU and internet access
  ([Kaggle notebooks docs](https://www.kaggle.com/docs/notebooks)). The official Kaggle API (`kaggle` 2.2.5) can push
  and run a notebook and fetch its outputs.
- **Impact / decision:** Kaggle is the better route for **unattended** batch runs (Milestone 3 candidate), because the
  whole cycle can be driven from the Acer without a tunnel.

### 2.5 Free GPUs are T4-class — High (affects model choice)

- T4 and P100 GPUs have 16 GB of memory, no native bfloat16 and no FlashAttention-2 support. Many 2025–2026 video
  models assume bf16 and 24–80 GB. Expect quantised (fp8/GGUF) weights, CPU offloading and long runtimes.
- **Decision:** prove images, voice and editing first (as the blueprint says); treat AI video as an experiment.

---

## 3. Models and libraries

### 3.1 Wan 2.2 — still current for open weights — Low

- **Current state:** Wan 2.2 (released 28 July 2025, Apache-2.0 per its model card) is still the latest confirmed
  open-weight Wan release on the official `Wan-AI` Hugging Face organisation. Wan 2.5/2.6 were API-only; claims that
  Wan 3.0 is open are not confirmed by official sources
  ([Wan2.2-TI2V-5B](https://huggingface.co/Wan-AI/Wan2.2-TI2V-5B)).
- **Decision:** keep Wan 2.2 **TI2V-5B** as the only plausible free-GPU video candidate (it needs offloading on 16 GB).
  The 14B variants are out of reach on free GPUs. Re-check the licence file before use.

### 3.2 LTX-2 is superseded, and its licence is not open source — Medium

- **Current state:** LTX-2.3 (March 2026) and LTX-2.5 (late 2026) have replaced LTX-2. LTX-2.5 weights are gated on
  Hugging Face; the distilled transformer is ~22B parameters and needs 16 GB+ with fp8 and CPU offload, plus a large
  text encoder ([Lightricks/LTX-2.5](https://huggingface.co/Lightricks/LTX-2.5)). The **LTX-2 Community License** allows
  free commercial use only for entities under **$10 million annual revenue**; it is not an OSI open-source licence
  ([LTX licence](https://ltx.io/model/license)).
- **Decision:** record as `commercial_use = conditional`; later candidate only.

### 3.3 SDXL is still usable; better permissive options now exist — Medium

- **Current state:** SDXL base 1.0 uses CreativeML Open RAIL++-M (commercial use allowed, with use-based
  restrictions) and fits a T4 comfortably, with the largest ecosystem for character consistency.
  Newer options: **FLUX.2 [klein] 4B** (Apache-2.0, roughly 8–13 GB) and **Z-Image-Turbo** (Apache-2.0, 16 GB)
  ([FLUX.2 klein](https://bfl.ai/models/flux-2-klein)).
- **Decision:** Milestone 3 benchmarks SDXL against FLUX.2 [klein] 4B on a free T4 and records real runtimes before
  choosing. Do **not** use the FLUX.2 [klein] 9B variant (non-commercial licence).

### 3.4 Kokoro: the official Python package is stale — High

- **Current state:** the `kokoro` PyPI package (0.9.4, April 2025) and its `misaki` dependency require
  **Python < 3.13** and have not been updated since. `kokoro-onnx` (0.6.1, August 2026, MIT, Python 3.10–3.13) runs
  the same Kokoro-82M weights (Apache-2.0) on ONNX Runtime. Kokoro uses espeak-ng (GPLv3, installed separately) for
  some pronunciations ([Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M),
  [kokoro-onnx](https://pypi.org/project/kokoro-onnx/)).
- **Impact / decision:** Kokoro is small enough to run **on the Acer's CPU** — narration needs no cloud GPU at all.
  Milestone 2 uses `kokoro-onnx` in its own isolated environment (or `kokoro` in a Python 3.12 environment). ML tools
  never share the control plane's Python environment.

### 3.5 Faster Whisper — fine — Low

- `faster-whisper` 1.2.1 (October 2025) on CTranslate2 4.9 runs on CPU (int8) on Windows. For our own narration we
  already know the text, so Whisper is mainly for imported footage, VODPulseClips material and word-timing alignment.

### 3.6 FFmpeg — fine — Low

- The linked GitHub repository is a read-only mirror of `git.ffmpeg.org`. On Windows install a build with
  `winget install Gyan.FFmpeg` (Milestone 2). Used as an external program, so its GPL build is fine for this use.

### 3.7 Remotion licence — Low

- **Current state:** free for individuals and companies of up to 3 people; otherwise a company licence is required
  (Creators $25 per seat per month; Automators $0.01 per render with a $100 monthly minimum)
  ([Remotion pricing](https://www.remotion.dev/docs/license/pricing.md)).
- **Decision:** free for a solo creator, but it adds Node + Chromium rendering. Not needed until motion graphics;
  FFmpeg covers Milestone 2.

### 3.8 MoneyPrinterTurbo — Low

- Study only, as the blueprint says. It depends on external LLM and stock-footage APIs and uses `edge-tts`
  (an unofficial use of an online Microsoft service). Nothing from it is adopted.

### 3.9 comfy-mcp — Low

- **Current state:** the official `Comfy-Org/comfy-mcp` is a local MCP server (beta) built on `comfy-cli`. It drives a
  ComfyUI instance that is reachable from the same machine. The separate hosted "Comfy Cloud MCP" runs on paid Comfy
  Cloud GPUs.
- **Decision:** it cannot reach a notebook (as the blueprint says). The Acer has no GPU, so local ComfyUI is not
  useful yet. Comfy Cloud MCP is excluded as paid.

---

## 4. YouTube API facts that changed

### 4.1 Upload quota — Medium

- `videos.insert` now has **its own quota bucket: 100 uploads per day, 1 unit each**. The general pool is 10,000 units
  per day (for example `videos.update` and `thumbnails.set` cost 50 each)
  ([quota costs](https://developers.google.com/youtube/v3/determine_quota_cost)). Older guides quote 1,600 units per
  upload; that is out of date.

### 4.2 Privacy defaults to **public** — Critical for Milestone 6

- If `status.privacyStatus` is omitted, an upload **defaults to public**
  ([videos resource](https://developers.google.com/youtube/v3/docs/videos)).
- **Decision:** the uploader always sends `privacyStatus: "private"` explicitly, and a test enforces it.

### 4.3 Unverified projects

- The current videos resource page states "Videos uploaded from unverified API projects are not restricted to private
  viewing mode." Historically (2020–2025) they were. **Confirmed in Milestone 6 (5 Dec 2026)**, from the API's
  revision history (2 Nov 2026). Our uploads are private either way (ADR-031).

### 4.4 OAuth "Testing" mode tokens expire after 7 days — Medium

- Refresh tokens for an OAuth app in "Testing" status expire after 7 days. For a personal tool the fix is to set the
  consent screen to "In production" (you will see an "unverified app" screen; limit 100 users) or to re-consent weekly.
  Update, 21 Dec 2026: Google now asks for a homepage and a privacy policy page before an app can go to production, so
  the set-up guide keeps the app in Testing and reconnects weekly.

### 4.5 Disclosure and audience fields exist — Medium

- `status.containsSyntheticMedia` (altered or synthetic content disclosure) and `status.selfDeclaredMadeForKids`
  are settable through the API. Both become required metadata fields in our upload validation.
- Retention and watch-time metrics come from the separate **YouTube Analytics API**, not the Data API.

### 4.6 Scopes: `youtube.upload` cannot read the channel — checked in Milestone 6 (5 Dec 2026)

- `videos.insert` accepts `youtube.upload`, but `channels.list` and `videos.list` need a read scope, and
  `videos.update` and `videos.delete` need `youtube`, `youtube.force-ssl` or `youtubepartner`
  ([channels.list](https://developers.google.com/youtube/v3/docs/channels/list),
  [videos.update](https://developers.google.com/youtube/v3/docs/videos/update)).
- **Decision:** ask for `youtube.upload` plus `youtube.readonly` only, so the operator sees which channel is connected
  and the command centre can never publish, edit or delete a video (ADR-031).

---

## 5. Application stack versions (checked on PyPI and npm, 4 Dec 2026)

| Component | Current | Note |
|---|---|---|
| Python | 3.13 recommended | FastAPI, SQLAlchemy 2.1, Uvicorn and pydantic-settings now need **Python ≥ 3.11** |
| FastAPI | 0.165.1 | |
| Pydantic | 2.14.4 | |
| SQLAlchemy | 2.1.9 | 2.1 is now current (not 2.0) |
| Alembic | 1.20.1 | |
| Uvicorn | 0.55.0 | install without `[standard]` extras (uvloop does not support Windows) |
| Node.js | 26 LTS ("Lithium") | Node 24 is in maintenance; Node 22 still works (≥ 22.22) |
| React | 19.3.1 | |
| Vite | 8.4.1 | needs Node 20.19+ or 22.12+ |
| TypeScript | 7.0.2 | the new native compiler; the official Vite template uses it |
| React Router | 8.5.3 | needs Node ≥ 22.22; checked but not used (see `decisions.md`, ADR-010) |

---

## 6. Structure and design corrections

| # | Blueprint | Correction | Why |
|---|---|---|---|
| 6.1 | `.claude/settings/` folder | `.claude/settings.json` (team) and `.claude/settings.local.json` (personal, git-ignored) | Claude Code reads settings files, not a folder |
| 6.2 | `apps/backend/{api,database,…}` | Same folders inside an importable package: `apps/backend/accc/…` | Python needs a package root to import and test the code |
| 6.3 | `creative-library/` holds voices, music, reference images | Git holds **metadata only**; media lives in the data directory and is tracked by asset records | Blueprint's own hygiene rule (no large media in Git) |
| 6.4 | `Model` has one `provider_id` | Models are independent; each **workflow** lists the providers it can run on | The same model (e.g. SDXL) runs on Colab and Kaggle — provider independence |
| 6.5 | Job state machine has no retry or lease path | Added: lease expiry → back to `queued`; `failed` → `queued` on retry; automatic retries capped | "Notebook disconnects" risk needs explicit recovery |
| 6.6 | Approval rejection not mapped to a job state | Rejected generation approval → job `cancelled` with the reason recorded | Every transition must be valid and recorded |
| 6.7 | SQLite location unspecified | The database must sit on a **local disk**, never inside a Google Drive/OneDrive folder | Sync clients corrupt live SQLite files |
| 6.8 | Link `docs.anthropic.com/en/docs/claude-code/overview` | `code.claude.com/docs/en/overview` | Documentation moved (old link redirects) |
| 6.9 | Google Drive as storage | Free Drive is 15 GB shared with Gmail and Photos; exchange folders are cleaned after import | Video fills free storage quickly |

---

## 6a. Found while building Milestone 3 (checked 4 December 2026)

- **Kaggle CLI 2.2.5** signs in with `kaggle auth login` (browser) or its own token file; it can push a private script
  with a chosen accelerator (`NvidiaTeslaT4`) and a time limit, report status and download outputs. It imports `six`
  without declaring it, so our pinned environment adds it.
- **torch 2.15** builds target CUDA 13, which dropped Pascal GPUs: Kaggle's P100 cannot run it. The notebook keeps
  Kaggle's own torch and asks for a T4.
- **A newer FLUX image model ("flux-3-image-klein")** exists, gated under a community licence. Not used.
- **FLUX.2 [klein] 4B** is ungated and Apache-2.0 but about 24 GB of files and made for bf16 (the T4 has no bf16).
  SDXL base 1.0 (ungated, 7.1 GB fp16) is the first cloud model; see `decisions.md`, ADR-022.

## 6b. Found while building Milestone 4 (checked 4 December 2026)

- **YouTube's "repetitious content" guideline is now called "inauthentic content"** (clarified in July 2025, not a new
  policy): templated, interchangeable, mass-produced videos do not qualify for monetisation, however they are made.
  The spam policy names reusing the same background music and similar AI imagery across many videos. The pipeline
  compares each script with earlier ones and warns about reused music (ADR-026).
- **Shorts can be up to three minutes** (vertical or square, uploaded since 15 October 2024). Script checks use that
  limit; the channel profile sets a shorter target.
- **Disclosure of AI content:** YouTube asks creators to disclose realistic content that was meaningfully altered or
  generated; animation, clearly unrealistic content and AI help with scripts do not need it. YouTube may also add the
  label itself. The editorial checklist records your decision for the upload (ADR-028).
- **Kokoro speaks about 2.9 words a second** (voice `af_heart`, pauses included): 45 seconds is about 130 words.
- **The blueprint's "AI Studio" chat would need a paid API.** It became a request inbox that Claude Code reads
  (ADR-024), and its approval matrix ("ideas, scripts and storyboards: automatic draft creation") became free drafting
  with a review of each version before anything is generated (ADR-025).

## 7. What the blueprint gets right (kept as-is)

- Control plane on the Acer, compute plane on temporary free GPUs.
- Zero-spend enforced **in code**, deny-by-default provider allowlist.
- Private-first publishing with separate public approval.
- Mock provider first; one real free worker only after the mock workflow passes.
- Image + voice + FFmpeg before large video models. (Video models came last, in Milestone 8, once a 14B model with an
  open licence and a 4-step version could run on two free T4s: ADR-037.)
- Migrations from day one; SQLite now, PostgreSQL possible later.
- VODPulseClips stays separate; only a connector, later.
