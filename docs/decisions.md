# Architecture decisions

Each record says what was decided, why, and what it costs us. When a decision changes, add a new record that
replaces the old one; don't rewrite history. Format: context, decision, consequences.

| # | Decision | Status |
| :- | :- | :- |
| [ADR-001](#adr-001-two-planes-and-no-paid-api-calls) | Two planes; the app never calls a paid API, including Claude's | Accepted |
| [ADR-002](#adr-002-backend-stack-and-repository-layout) | Backend stack and repository layout | Accepted |
| [ADR-003](#adr-003-sqlite-in-wal-mode-with-immediate-write-transactions) | SQLite in WAL mode with immediate write transactions | Accepted |
| [ADR-004](#adr-004-pull-based-worker-protocol-with-leases) | Pull-based worker protocol with leases | Accepted |
| [ADR-005](#adr-005-deny-by-default-spend-and-licence-policy) | Deny-by-default spend and licence policy | Accepted |
| [ADR-006](#adr-006-three-roles-and-only-the-operator-decides) | Three roles, and only the operator decides | Accepted |
| [ADR-007](#adr-007-registry-files-are-facts-the-database-holds-your-switches) | Registry files are facts; the database holds your switches | Accepted |
| [ADR-008](#adr-008-worker-outputs-are-verified-and-reviewed) | Worker outputs are verified, then reviewed | Accepted |
| [ADR-009](#adr-009-httpx2-instead-of-httpx) | `httpx2` instead of `httpx` | Accepted |
| [ADR-010](#adr-010-a-dashboard-with-two-runtime-dependencies) | A dashboard with two runtime dependencies | Accepted |
| [ADR-011](#adr-011-typescript-types-generated-from-the-api-schema-by-python) | TypeScript types generated from the API schema by Python | Accepted |
| [ADR-012](#adr-012-claude-code-guard-rails) | Claude Code guard rails | Accepted |
| [ADR-013](#adr-013-local-only-http-hardening) | Local-only HTTP hardening | Accepted |
| [ADR-014](#adr-014-readable-ids-and-string-enums) | Readable IDs and string enums | Accepted |
| [ADR-015](#adr-015-local-tools-run-in-isolated-environments-with-checked-downloads) | Local tools run in isolated environments, with checked downloads | Accepted (M2) |
| [ADR-016](#adr-016-job-inputs-are-approved-files-of-the-same-project) | Job inputs are approved files of the same project | Accepted (M2) |
| [ADR-017](#adr-017-narration-one-sentence-at-a-time-word-times-estimated) | Narration: one sentence at a time, word times estimated | Accepted (M2) |
| [ADR-018](#adr-018-the-worker-validates-every-export-before-returning-it) | The worker validates every export before returning it | Accepted (M2) |
| [ADR-019](#adr-019-migrations-change-sqlite-tables-in-place) | Migrations change SQLite tables in place | Accepted (M2) |
| [ADR-020](#adr-020-deferred-from-milestone-2) | Deferred from Milestone 2 | Accepted (M2) |
| [ADR-021](#adr-021-kaggle-runs-behind-the-local-worker) | Kaggle runs behind the local worker | Accepted (M3) |
| [ADR-022](#adr-022-sdxl-with-diffusers-first-comfyui-later) | SDXL with diffusers first; ComfyUI later | Accepted (M3) |
| [ADR-023](#adr-023-your-kaggle-sign-in-stays-with-the-kaggle-cli) | Your Kaggle sign-in stays with the Kaggle CLI | Accepted (M3) |
| [ADR-024](#adr-024-ai-studio-is-a-request-inbox) | AI Studio is a request inbox | Accepted (M4) |
| [ADR-025](#adr-025-versioned-drafts-a-storyboard-reuses-the-scripts-exact-words) | Versioned drafts; a storyboard reuses the script's exact words | Accepted (M4) |
| [ADR-026](#adr-026-originality-checks-warn-the-operator-decides) | Originality checks warn; the operator decides | Accepted (M4) |
| [ADR-027](#adr-027-the-creative-library-lives-in-the-database) | The creative library lives in the database | Accepted (M4) |
| [ADR-028](#adr-028-an-editorial-checklist-guards-the-final-approval) | An editorial checklist guards the final approval | Accepted (M4) |
| [ADR-029](#adr-029-claude-code-roles-a-skill-coordinates-subagents-write-and-review) | Claude Code roles: a skill coordinates, subagents write and review | Accepted (M4) |
| [ADR-030](#adr-030-visual-quality-style-in-the-render-takes-and-sharpening-in-sdxl) | Visual quality: style in the render, takes and sharpening in SDXL | Accepted (VQ) |
| [ADR-031](#adr-031-private-youtube-uploads-two-scopes-an-approval-and-publishing-in-youtube-studio) | Private YouTube uploads: two scopes, an approval, and publishing in YouTube Studio | Accepted (M6) |
| [ADR-032](#adr-032-youtube-sign-ins-live-in-the-system-credential-store-keyring) | YouTube sign-ins live in the system credential store (`keyring`) | Accepted (M6) |
| [ADR-033](#adr-033-uploads-run-inside-accc-serve-one-at-a-time) | Uploads run inside `accc serve`, one at a time | Accepted (M6) |
| [ADR-034](#adr-034-characters-stay-consistent-because-their-pictures-are-reused-not-redrawn) | Characters stay consistent because their pictures are reused, not redrawn | Accepted (M5) |
| [ADR-035](#adr-035-low-compute-animation-cut-outs-over-backgrounds-timed-to-the-dialogue) | Low-compute animation: cut-outs over backgrounds, timed to the dialogue | Accepted (M5) |
| [ADR-036](#adr-036-kids-content-an-audience-setting-and-five-more-things-only-the-operator-confirms) | Kids content: an audience setting and five more things only the operator confirms | Accepted (M5) |
| [ADR-037](#adr-037-moving-scenes-wan-22-turns-the-approved-pictures-into-clips) | Moving scenes: Wan 2.2 turns the approved pictures into clips | Accepted (M8) |

ADR-001 to ADR-014: decided 4 December 2026, Milestone 1. ADR-015 to ADR-020: 4 December 2026, Milestone 2.
ADR-021 to ADR-023: 4 December 2026, Milestone 3. ADR-037: 22 December 2026, Milestone 8.

---

## ADR-001: Two planes, and no paid API calls

**Context.** The blueprint puts the command centre on the Acer (no discrete GPU) and the heavy work on temporary
free GPUs. It also imagines an "AI Studio" that turns plain-language requests into jobs. The Claude subscription
covers Claude Code, but the Claude **API** is billed per token on a separate account, and `ANTHROPIC_API_KEY`
silently moves Claude Code onto that billing ([`blueprint-review.md`](blueprint-review.md) §1.1).

**Decision.**
- A **control plane** (API, database, policy, approvals, dashboard, CLI) that runs on the Acer and needs no GPU,
  and a **compute plane** of workers that pull jobs.
- The command centre never calls a paid API. Claude Code, on the operator's subscription, is a *client* of the
  command centre through the `accc` CLI. "AI Studio" becomes a request inbox that Claude Code reads (Milestone 4).
- `accc doctor` fails when `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_USE_BEDROCK` or
  `CLAUDE_CODE_USE_VERTEX` is set, in the environment or in `.env`. The Claude API is registered as an `excluded`,
  `paid` provider so the policy refuses it by name.

**Consequences.**
- The whole workflow can be built and tested with a mock worker before any GPU is involved.
- Plain-language requests need Claude Code to be running; the dashboard alone cannot write scripts.

## ADR-002: Backend stack and repository layout

**Context.** One operator on Windows, free tools only, and a codebase that must stay maintainable as milestones
add tools. Versions were checked on PyPI and npm on 4 December 2026 ([`blueprint-review.md`](blueprint-review.md) §5).

**Decision.**
- Python 3.13 with FastAPI, Pydantic, SQLAlchemy 2.1, Alembic and Typer. Plain `uvicorn`, without the `[standard]`
  extra, because that extra pulls `uvloop`, which does not support Windows.
- A **uv workspace** with two packages: `accc` (control plane, `apps/backend/`) and `accc-worker` (worker runtime,
  `cloud-workers/shared/`). One `uv sync` installs both; one `uv run pytest` tests both.
- The worker runtime uses **only the standard library** and supports Python 3.10+, because notebooks ship older
  Pythons and their own package sets.
- Layers inside `accc`: API → services → domain, with the database and registries beside them
  ([`architecture.md`](architecture.md)). The domain layer is pure and has no input/output.
- Heavy tools (FFmpeg, Kokoro, faster-whisper, ComfyUI) never join the control plane's environment. Each arrives
  with its milestone, in its own isolated environment.

**Consequences.**
- Runtime dependencies stay few, and each one is permissively licensed (MIT or BSD-3-Clause).
- The worker cannot use convenience libraries such as `requests`; `urllib` does the job.

## ADR-003: SQLite in WAL mode with immediate write transactions

**Context.** The dashboard, the API, the maintenance task and several workers all use the database at once, on a
laptop, with no database server to install.

**Decision.**
- SQLite, with `foreign_keys=ON`, `journal_mode=WAL` (readers never block the writer), `busy_timeout=30000` and
  `synchronous=NORMAL`.
- Write sessions start with `BEGIN IMMEDIATE`: the write lock is taken at the start of the transaction. Two
  workers can never claim the same job, and a read-then-write never fails half way with "database is locked".
- Alembic migrations from the first version, in batch mode (SQLite cannot alter most columns in place).
  `accc serve` upgrades automatically, after copying the database to `data/backups/` with SQLite's online backup
  API. The newest 10 backups are kept.
- The database must live on a local disk. `accc doctor` fails if the data folder is inside OneDrive, Google Drive,
  Dropbox, iCloud or Box, because sync clients corrupt live SQLite files.

**Consequences.**
- No server to install or secure. One file to back up.
- One writer at a time. That is plenty for one operator and a handful of workers. Moving to PostgreSQL later
  means replacing the SQLite-specific engine settings; the models and migrations stay.

Details: [`database.md`](database.md).

## ADR-004: Pull-based worker protocol with leases

**Context.** Workers can crash, lose their network or be cut off when a free notebook session ends. The blueprint
asks for a pull-based worker, but a notebook in the cloud cannot reach a PC behind a home router without a tunnel,
and Colab's free tier forbids tunnels and long-running workers ([`blueprint-review.md`](blueprint-review.md) §2.1–2.2).

**Decision.**
- Protocol `accc.job/1`: the worker claims a job, sends heartbeats, uploads each output with its SHA-256, then
  reports completion or failure.
- A claim returns a **lease**: a random token that is valid for 120 seconds and renewed by each heartbeat. Only a
  hash of the token is stored. Every worker call must present it, so a stale worker can never overwrite the
  result of a newer attempt.
- When a lease expires, the maintenance task puts the job back in the queue. On the last allowed attempt
  (3 by default), the job fails instead.
- A repeated completion from the same lease gets the same answer again (`duplicate: true`) instead of an error.
  Cancellation travels in the heartbeat's answer.
- One manifest format for every transport: HTTP pull for local workers now, and a storage-backed exchange for
  cloud notebooks in Milestone 3 (a Google Drive folder for Colab, the Kaggle API for Kaggle).

**Consequences.**
- No job is lost when a worker disappears; it is retried, with a limit.
- The server never needs to reach a worker, so no port is opened on the Acer.
- Work can be done twice if a worker vanishes after finishing but before reporting. Results are imported only
  once.

Details: [`cloud-workers.md`](cloud-workers.md).

## ADR-005: Deny-by-default spend and licence policy

**Context.** The zero-additional-spend rule must hold even when someone (or an agent) makes a mistake. Free tiers
change, and model licences differ between code and weights.

**Decision.** Pure rules in `accc/domain/policy.py`, applied to every job:
- **Spend.** `paid` and `unknown` providers are always refused. `trial` providers need an approved
  `enable_trial_provider` request. A provider must be integrated (`available`) and switched on by the operator.
  Every provider needs a recorded source for its facts. Remote providers also need a `verified_on` date no older
  than 180 days.
- **Licences.** A model with an `unknown` licence is refused everywhere. `non_commercial` and `conditional` models
  are refused on monetised channels, and allowed with a warning elsewhere. On monetised channels, even an `allowed`
  model needs a verification date.
- The check runs at three moments: when the job is created, when generation is approved, and when a worker claims
  it. Changing facts can therefore stop a job that was fine an hour ago.
- Every refusal carries machine-readable reasons (`code` and `message`) that are stored on the job and shown in the
  dashboard and CLI.

**Consequences.**
- A new provider has to be researched and recorded before it can run anything. That is slower, on purpose.
- The rules are unit-tested without a database, because they take plain facts.

## ADR-006: Three roles, and only the operator decides

**Context.** Agents and workers should be able to *request* and *do* work, but money and publishing decisions
belong to the human.

**Decision.**
- Three roles, each with its own random token (256 bits, generated by `accc init`, compared in constant time):
  **operator** (you, in the dashboard), **agent** (Claude Code, through the CLI) and **worker** (only the
  `/api/worker/*` routes). An internal **system** actor records automatic transitions.
- Operator-only actions: deciding approvals, creating or changing channels (the `monetised` flag changes the
  licence rules) and switching providers on or off. The service layer checks the role again, so a new route
  cannot skip it.
- The dashboard exchanges the operator token once for a signed session cookie (HMAC-SHA256, `HttpOnly`,
  `SameSite=Strict`, 12 hours). Every change made with the cookie must also send the CSRF token in the
  `X-ACCC-CSRF` header. Only the operator token can sign in.
- The CLI always uses the agent token, so anything Claude Code does through it is limited to the agent role.

**Consequences.**
- There are no user accounts: whoever holds the operator token is the operator. Rotating a token means removing
  its line from `.env`, running `uv run accc init` and restarting.
- The agent can fill the approval queue but never empty it.

Details: [`security.md`](security.md).

## ADR-007: Registry files are facts; the database holds your switches

**Context.** Provider facts (cost, quota, terms) and workflow recipes belong in reviewed files under Git. Whether a
provider is in use is the operator's decision. Jobs must keep pointing at exactly the recipe they ran.

**Decision.** At start-up, and with `accc registry sync`, the database is brought in line with
`config/providers.toml` and `workflows/**/*.json`:
- Synchronising **never switches a provider on**. The one exception is a brand-new `mock` provider that passes the
  policy, so the first run works.
- When a provider's policy facts change (cost class, status, source, verification date and so on), it is
  **switched off** until the operator switches it on again. The change is written to the audit log.
- **Workflow versions are immutable.** If a registered version's file changes, the command centre refuses to
  start and says which file to save as the next version. Only `status` (`active`, `deprecated`, `blocked`) may
  change in place.
- Rows are never deleted, because jobs refer to them. Entries removed from the files are flagged instead
  (`in_config = false` for providers and models, `deprecated` for workflows).

**Consequences.**
- Editing `providers.toml` is safe: the worst case is a provider switched off for review.
- Every asset records the workflow ID and checksum it came from (provenance).

## ADR-008: Worker outputs are verified and reviewed

**Context.** A worker, especially a notebook, is less trusted than the command centre. A file that claims to be a
PNG may not be one, and its name may be dangerous on Windows.

**Decision.**
- File names may only use letters, digits, `.`, `_` and `-`, must start with a letter or digit, be at most 128
  characters, and must not be a Windows device name (`CON`, `NUL`, `COM1`…).
- The extension must match the media type, and the content must match its signature or structure (PNG, JPEG,
  WebP, WAV, MP3, MP4, SRT, VTT, JSON, plain text).
- SHA-256 is checked during upload and again at completion. Size limits: 512 MiB per file overall, lower limits per
  workflow and per type (2 MiB for subtitles, 5 MiB for JSON and text).
- Each workflow declares the roles, media types and counts of its outputs. Anything else is refused.
- Imported files are served back with `Content-Security-Policy: default-src 'none'; sandbox` and
  `X-Content-Type-Options: nosniff`.
- Every completed job creates an `accept_result` approval: nothing a worker makes is used before the operator has
  seen it.

**Consequences.**
- A broken or hostile worker can waste a job attempt, but cannot plant files outside `data/` or slip an
  unreviewed file into a project.

## ADR-009: `httpx2` instead of `httpx`

**Context.** The CLI and the tests need an HTTP client. Starlette 1.10 (the framework under FastAPI 0.165)
deprecated `httpx` for its test client and warns: "Using `httpx` with `starlette.testclient` is deprecated; install
`httpx2` instead." Checked on PyPI on 4 December 2026: `httpx2` 2.17.1, "The next generation HTTP client",
BSD-3-Clause, maintained at [github.com/pydantic/httpx2](https://github.com/pydantic/httpx2), Python 3.11+.

**Decision.** Use `httpx2` for the CLI's API client (`accc/cli/client.py`) and the tests. The parts we use
(`Client`, `request`, `TransportError`) work as they did in `httpx`.

**Consequences.**
- One HTTP client library in the dependency tree, and no deprecation warnings.
- The worker runtime is unaffected: it uses the standard library's `urllib` (ADR-002).

## ADR-010: A dashboard with two runtime dependencies

**Context.** The Milestone 1 plan listed React, Vite, TypeScript, React Router, TanStack Query and openapi-fetch.
The dashboard has eight pages, reads JSON and refreshes every 2–5 seconds. Each extra library adds supply-chain
risk and upgrade work, and React Router 8.5 needs Node 22.22 or newer.

**Decision.**
- Runtime: **React 19.3 and React DOM only.**
- Build and test tools: Vite 8 (Rolldown), TypeScript 7 (the native compiler), `@vitejs/plugin-react` 6 and
  Vitest 5.
- Small in-house modules replace the dropped libraries: a router (`src/lib/router.tsx`, `src/lib/routes.ts`), a
  polling data hook (`src/lib/useResource.ts`) and a fetch client (`src/api/client.ts`) that adds the CSRF header
  and turns error bodies into readable messages. The route parsing and the fetch client have unit tests, and the
  whole dashboard was exercised in a real browser.
- No inline scripts or styles, so the strict Content Security Policy (ADR-013) holds. Node.js 22.12 or newer is
  needed to build; `accc doctor` checks it.

**Consequences.**
- 41 npm packages, plus a few native binaries for the build tools that depend on the platform (46 packages in
  total on Linux). `npm audit` reported 0 known vulnerabilities on 4 December 2026.
- If the dashboard grows into heavy client-side caching or complex forms, revisit TanStack Query.

## ADR-011: TypeScript types generated from the API schema by Python

**Context.** The dashboard's types must match what the API really sends, or bugs hide until runtime. The usual
generator, `openapi-typescript` (7.13.0), declares a peer dependency on TypeScript 5 (`^5.x`, checked on npm on
4 December 2026), while the dashboard uses TypeScript 7.

**Decision.**
- `accc.api.typescript` (about 150 lines of Python) renders `apps/dashboard/src/api/types.gen.ts` from the app's
  own OpenAPI schema: `uv run python -m accc.api.typescript`. With `--check` it only reports whether the file is out
  of date, and a test fails while it is.
- Response schemas set `json_schema_serialization_defaults_required=True`, so a field that always appears in
  responses is required in the types instead of optional.

**Consequences.**
- No Node tool in the type chain, and no waiting for a generator to support TypeScript 7.
- The generator handles only the JSON Schema that FastAPI and Pydantic produce. That is enough today; an unusual
  schema construct would need a few lines added.

## ADR-012: Claude Code guard rails

**Context.** Claude Code runs as the operator's Windows user and can run commands. It should work through the CLI
like any agent, never decide for the operator, never move onto API billing and never touch VODPulseClips.

**Decision.** Checked into the repository:
- `.claude/settings.json`:
  - `forceLoginMethod: "claudeai"`, so this project only runs with a claude.ai subscription sign-in;
  - `disableBypassPermissionsMode: "disable"`, so permission checks cannot be skipped;
  - **deny** rules: reading `.env` and key or credential files, editing `data/`, editing any `VODPulseClips`
    folder;
  - **ask** rules: any command that mentions the operator token or session key variables, the approval decision
    endpoint, or VODPulseClips;
  - **allow** rules for tests, linting and the agent CLI commands, to keep prompts for routine work low.
- `CLAUDE.md` with the rules that are never relaxed, and a `command-centre` skill describing the agent procedure.
- The real enforcement stays on the server: the agent token cannot decide approvals or switch providers (ADR-006).

**Consequences.**
- Mistakes are caught early, and an approval always needs a human in the dashboard.
- These are guard rails, not a sandbox. Deny rules cover Claude Code's own file tools and recognised shell reads,
  not every program it starts. Ask rules match command text. Claude Code's operating-system sandbox is not
  available on native Windows. [`security.md`](security.md) lists these limits.

## ADR-013: Local-only HTTP hardening

**Context.** The API controls spending and publishing, and it runs on a laptop that joins home and public
networks. Web pages open in the same browser are a threat too.

**Decision.**
- Listen on `127.0.0.1` only. `accc serve` refuses another address unless `ACCC_ALLOW_REMOTE_BIND=true`.
- Accept only known `Host` headers (`TrustedHostMiddleware`): this defends against DNS rebinding.
- No CORS at all. The dashboard is served from the same origin.
- A strict Content Security Policy (`script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none';
  frame-ancestors 'none'`…), plus `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and
  `Cache-Control: no-store` on the API.
- JSON bodies are limited to 2 MiB. Uploads are limited while they stream.
- The Swagger and ReDoc pages are off, because they load scripts from a CDN. The schema stays at
  `/api/openapi.json`.

**Consequences.**
- The dashboard cannot be opened from a phone on the same network. That is intended.
- Over plain HTTP on localhost the session cookie is not marked `Secure`; it is marked automatically when the
  server is reached over HTTPS.

## ADR-014: Readable IDs and string enums

**Context.** IDs appear in logs, folder names and notebooks, and must not collide across machines. SQLite cannot
change a column's constraint without rebuilding the table.

**Decision.**
- IDs are a short prefix plus a ULID, for example `job_01JF3Q8ZK6V4W2X9B7C5D1E0FA`. They sort by creation time
  and are unique without coordination. Registry rows use their natural keys (`mock`, `mock.placeholder-image@1`).
- Enum-like columns (statuses, cost classes, roles) are plain strings, validated in Python
  (`accc/domain/enums.py`).

**Consequences.**
- Adding a value needs no migration. Renaming or removing one does, and that is deliberate.

## ADR-015: Local tools run in isolated environments, with checked downloads

**Context.** Milestone 2 brings the first real tools: Kokoro (a Python machine-learning stack) and FFmpeg. ML
packages are large, change often and pin their own versions; some parts (phonemizer, espeak-ng) are GPL-3.0.

**Decision.**
- Kokoro lives in its own uv project, `tools/kokoro/`, with versions pinned by `tools/kokoro/uv.lock`
  (kokoro-onnx 0.6.1, onnxruntime 1.32, numpy 2.5). `uv run accc tools install` creates `tools/kokoro/.venv` from the
  lock file. The control plane's environment never imports any of it.
- The worker runs that environment's Python directly (`tools/kokoro/.venv/.../python synthesize.py`), so a
  cancellation stops exactly one process. The script only turns sentences into audio; timing, captions and joining
  the audio happen in the standard-library worker.
- Model files are listed in `config/tools.toml` with URL, size, SHA-256, licence and source, checked on
  4 December 2026. The installer refuses a file whose checksum differs and never leaves a half-downloaded file.
- FFmpeg is the operator's installed copy (Windows: `winget install Gyan.FFmpeg`). The worker checks the build has
  the filters and encoders it needs, and offers only the engines that are ready (`accc-worker engines`).

**Consequences.**
- Updating Kokoro means changing the pin, re-locking and re-installing: deliberate, reviewable steps.
- The GPL components run only inside that environment on the operator's computer; nothing of them is copied
  into this repository, and the audio produced is the operator's.

## ADR-016: Job inputs are approved files of the same project

**Context.** A video is made from the results of earlier jobs. Those results must be ones the operator has seen,
must belong to the same production, and must carry their licence restrictions along.

**Decision.**
- A workflow declares input rules (role, media types, counts). A job lists its inputs in order
  (`[{role, asset_id}]`); each must be an **approved** file of the **same project**, of an allowed type.
  Problems are returned together with the code `invalid_inputs`.
- The manifest lists each input with its size and SHA-256. The worker downloads it from
  `/api/worker/jobs/{id}/inputs/{asset_id}` with its lease and checks both before the handler starts.
- The policy checks the licence of the model behind every input file (from the file's provenance) against the
  channel, at creation, approval and claim (`input_model_..._on_monetised`).
- Workflows registered before input rules existed keep their checksum: an empty `inputs` list is left out of it.

**Consequences.**
- Nothing unreviewed can slip into a video, and a monetised channel cannot launder a non-commercial image.
- An input is chosen per job; a reusable "scene list" waits for the M4 storyboard.

## ADR-017: Narration: one sentence at a time, word times estimated

**Context.** Burned-in captions need to know when words are spoken. kokoro-onnx 0.6.1 can report phoneme timings,
but only for model files that include a duration output, and the released `kokoro-v1.0.onnx` does not. Adding
faster-whisper just to align our own known text would add a second ML stack.

**Decision.**
- Synthesise one sentence at a time. Sentence starts and ends are then exact.
- Inside a sentence, share the speaking time out by each word's length in phonemes (letters when the phonemes do
  not line up with the words). When the number of silent gaps matches the number of commas, use the gaps as anchors.
- Captions are short (up to 4 words or 24 characters by default), break after punctuation, bridge short gaps so they
  do not flicker, and hold the last line briefly.

**Consequences.**
- Captions change on the natural pauses; within a clause a word may be off by a fraction of a second.
- If a future model export reports durations, the handler can use them instead without changing anything else.

## ADR-018: The worker validates every export before returning it

**Context.** A Short must meet fixed technical rules, and a bad file should never reach the review queue.

**Decision.**
- The renderer builds one FFmpeg filter graph and passes it from a file (`-/filter_complex` on FFmpeg 7 and newer,
  `-filter_complex_script` before that), so long caption lists never hit Windows' command-line limit.
- Captions are drawn with `drawtext`, using a bold system font copied into the job folder (Arial on Windows; set
  `ACCC_CAPTION_FONT` to choose another), so no file path in the filter graph needs escaping.
- Loudness: raise the level by the measured shortfall and limit the peaks, measure again, correct the gain, until
  within 0.3 LU of the target (default -14 LUFS). FFmpeg's `loudnorm` alone fell short on short clips (about
  -15.2 LUFS in tests).
- After rendering, ffprobe and a loudness measurement check codec, resolution, pixel format, frame rate, audio
  codec and rate, duration, size, loudness and true peak. Any failure fails the job (not retried) with the list of
  failed checks; on success the report is returned with the video.

**Consequences.**
- Every video in the review queue already meets the technical rules; the operator reviews content, not settings.
- The checks run where the video is made. A remote renderer (not planned) would need the same checks server-side.

## ADR-019: Migrations change SQLite tables in place

**Context.** The first draft of migration 0002 used Alembic's batch mode, which rebuilds a table by copying it and
dropping the original. A test that upgrades a Milestone 1 database holding a job failed: SQLite's foreign keys
forbid dropping `workflows` while jobs refer to it. On a real database, `accc serve` would not have started.

**Decision.**
- Prefer statements SQLite runs in place: `ALTER TABLE ... ADD COLUMN` (with a constant default for existing rows)
  and, for downgrades, `ALTER TABLE ... DROP COLUMN` (SQLite 3.35 or newer; Python 3.11+ ships newer).
- Use batch mode only when there is no in-place statement, and then test the upgrade against a database with rows
  in every table that refers to the changed one.
- `test_upgrading_a_milestone_1_database_keeps_its_rows` stays as the guard.

**Consequences.**
- Upgrades on the operator's real database keep their data and need no foreign-key tricks.

## ADR-020: Deferred from Milestone 2

**Context.** The M2 plan listed faster-whisper alignment, licensed background music and an `exports` table.

**Decision.**
- **faster-whisper:** deferred to M7, where imported footage has no known text. Its code and weight licences are
  still unreviewed, so the policy keeps refusing it.
- **Background music:** deferred to M4, with the creative library, so every track carries a recorded licence.
- **`exports` table:** deferred to M6. Until uploads exist, the video and its check report are simply the render
  job's assets, reviewed through the normal result approval.

**Consequences.**
- M2 stays small: one isolated ML tool, FFmpeg, and no new tables beyond the input columns.

## ADR-021: Kaggle runs behind the local worker

**Context.** A notebook in the cloud cannot reach the Acer, and the worker protocol expects a worker that holds a
lease and reports back within minutes. Kaggle runs can wait in a queue, install packages and download a 7 GB model
before the first image.

**Decision.**
- The worker on the Acer claims the job as usual and keeps its lease alive with heartbeats. Its handler for the
  `diffusers` engine sends the work to Kaggle and waits; the runner then uploads, checks and completes as for any
  local job.
- Each job becomes a new version of one private, headless Kaggle **script** (`accc-scene-images`), pushed with the
  official CLI with a T4 GPU and internet on. The job's settings are embedded in the script (base64 JSON), so no
  dataset upload is needed for prompt-only jobs. One notebook with a version per job keeps your Kaggle account tidy
  and its version history is a record of every run.
- The handler polls `kaggle kernels status` every 20 seconds, then downloads the output and uses it only if
  `result.json` names this job and attempt; an earlier run's output is ignored.
- A failed run reports a code: out of memory, no GPU or no internet (phone verification), and failed installs fail
  the job for good, with a hint; anything else is retried within the job's attempts.

**Consequences.**
- No tunnel, no inbound connection, nothing running on Kaggle between jobs.
- Each job pays Kaggle's start-up cost (queue, package install, model download: a few minutes). Several scenes per
  job (up to 8) spread that cost.
- Cancelling a job stops the waiting on the Acer; the Kaggle CLI cannot stop a run, so it finishes and its output is
  ignored.

## ADR-022: SDXL with diffusers first; ComfyUI later

**Context.** The plan named SDXL and FLUX.2 [klein] 4B as candidates for a free T4 and ComfyUI as a possible runner.
Checked on 4 December 2026: SDXL base 1.0 is public and ungated (OpenRAIL++-M, a 7.1 GB fp16 download) and runs on a
T4 in fp16; FLUX.2 [klein] 4B is Apache-2.0 and ungated but about 24 GB of files and made for bf16, which the T4 lacks;
the newer FLUX image model ("flux-3-image-klein") is gated under a community licence. The newest torch builds
(CUDA 13) no longer support Kaggle's older P100 GPUs.

**Decision.**
- The first cloud workflow is `image.sdxl-scenes` v1: SDXL base 1.0 through diffusers 0.43 (pinned), fp16, on a
  T4 (`NvidiaTeslaT4`), 768×1344 by default (SDXL's native vertical size).
- The notebook installs diffusers and its helpers with a pip constraint that keeps **Kaggle's own torch**, so a
  CUDA 13 build is never pulled in.
- Only `safetensors` weights are loaded (they cannot run code); a test-only switch allows the tiny CPU test model.
- FLUX.2 [klein] 4B waits for a benchmark on your Kaggle account; the flux-3 model is not used (gated, unclear
  commercial terms). ComfyUI waits too, and its partner-node check (refusing paid API nodes) arrives with it.

**Consequences.**
- The first real run on your account produces the T4 benchmark the plan asked for: each job records the GPU, peak
  GPU memory and seconds per image in its metrics.
- Adding FLUX later is a new workflow version and a model entry, not a new mechanism.

## ADR-023: Your Kaggle sign-in stays with the Kaggle CLI

**Context.** Running jobs on Kaggle needs your Kaggle account. The command centre must never hold or show your
credentials, and connecting an account is your decision.

**Decision.**
- The Kaggle CLI lives in its own environment (`tools/kaggle`, kaggle 2.2.5 pinned) and finds your sign-in itself
  (`kaggle auth login`, or its own token file). The worker passes no credential and reads none.
- Your Kaggle **username** (not a secret) goes in `.env` as `ACCC_KAGGLE_USERNAME`; the provider stays off until you
  switch it on in the dashboard.
- Notebooks are private, contain no secrets, and download only public packages and the public model.
- Guard rails: Claude Code may not read your `.kaggle` folder or run `kaggle auth print-access-token`, and must ask
  before any `kaggle ... auth` or `kernels delete` command.

**Consequences.**
- Setting up Kaggle takes a few steps only you can do (account, phone verification, sign-in, username).
- Prompts and generated images live in your private Kaggle notebook versions, on Kaggle's servers.

## ADR-024: AI Studio is a request inbox

**Context.** The blueprint's "AI Studio" is a natural-language entry point. The command centre never calls an AI
service (ADR-001); Claude Code works on your subscription, through the CLI.

**Decision.**
- A request names a channel, a title and a brief. Yours are **open** at once; Claude Code's **pitches** wait until you
  accept or decline them in the Studio page.
- Starting an open request creates its project (Claude Code may do this; so may you). When the project's video is
  approved, the request is **done**.

**Consequences.**
- There is no chat box in the dashboard. Work starts when you ask Claude Code, for example "work on the open studio
  requests"; the inbox keeps a record of what was asked, by whom and what became of it.

## ADR-025: Versioned drafts; a storyboard reuses the script's exact words

**Context.** The blueprint's data model has scripts with versions and sources, and scenes with dialogue and prompts.
Its approval matrix lets drafts be created freely; generation needs approval. A video looks best when each picture
appears as its part of the narration is spoken.

**Decision.**
- Scripts and storyboards are numbered versions that never change once written. A new version replaces the versions
  still waiting for review. Each version is reviewed (`approve_script`, `approve_storyboard`; on by default, can be
  switched off in `config/approval-policy.toml`, because they guard quality, not spending).
- A storyboard's scenes are consecutive runs of the approved script's **exact words**; the server refuses any
  difference. Words are counted the way the narration engine splits them (at whitespace), so the number of words in
  each scene says where it starts in Kokoro's word timings.
- `editing.vertical-short` v2 takes those timings and `scene_words`: each image appears as its first word is spoken, a
  quarter of a second earlier after a pause, never before the previous scene ends.
- A **production** turns an approved storyboard into jobs: `produce` creates the narration job and the image jobs (SDXL
  in jobs of eight scenes, or placeholders); `render` collects the approved results in scene order. Every job still
  waits for your approval and passes the spend and licence policy.
- Length estimates use Kokoro's measured rate: 104 words took 35.4 s with the voice `af_heart`, 2.9 words a second
  with the pauses.

**Consequences.**
- Exact scene timing without a speech recogniser or forced alignment.
- The storyboard artist cannot reword the script; a newer approved script makes older storyboards stale (refused).
- Producing again makes all of a production's jobs again. Narration is cheap; images cost Kaggle minutes. Redoing one
  step only can come later.

## ADR-026: Originality checks warn; the operator decides

**Context.** YouTube's monetisation policies call templated, mass-produced content "inauthentic content" (the
"repetitious content" guideline, renamed and clarified in July 2025): videos should not be interchangeable from one
upload to the next. Its examples include narrated stories that differ only superficially, and its spam policy names
reusing the same background music and similar AI imagery across many videos. Shorts are vertical or square videos of
up to three minutes. The blueprint asks that templates never become low-value mass production, and that a human keeps
the judgement. (Checked on 4 December 2026: [monetisation policies](https://support.google.com/youtube/answer/1311392),
[July 2025 clarification](https://support.google.com/youtube/blog/356734251),
[three-minute Shorts](https://support.google.com/youtube/answer/15424877).)

**Decision.**
- Each new script is compared with the latest script of every other project: the share of three-word phrases in common
  (`near_copy` warning from 50%, `overlap` notice from 25%) and similar titles. On the same channel, an opening or a last
  sentence already used by two earlier scripts is flagged as a template signature. Length is checked against the
  channel's target and the three-minute limit.
- The editorial checklist adds **music variety**: a warning when the same library track is in three or more other
  projects of the channel.
- Nothing is blocked: the findings are shown on the approval cards, and you confirm "it adds something new" on the
  checklist.

**Consequences.**
- Plain, explainable measures that cost nothing to run. They miss a rewrite that uses different words, and pictures
  are not compared yet; your judgement covers both.

## ADR-027: The creative library lives in the database

**Context.** Milestone 2 deferred background music to this milestone, so that every track carries a recorded licence.
The Milestone 1 plan was one metadata file per item in `creative-library/`.

**Decision.**
- You add tracks in the dashboard (Library page): MP3 or WAV up to 50 MB, with the licence, whether commercial use is
  allowed, the source address, the author, the credit line and the date you checked the licence. The file is sent as
  the raw request body with its SHA-256 (no multipart dependency), checked like worker outputs, and served back inside
  the sandboxing policy. Only you add or retire tracks; the agent can list and choose them.
- The licence rules are the models' rules (`check_library_licence`): unknown is refused everywhere; non-commercial and
  conditional are refused on monetised channels; monetised channels need a check date. They apply when a track is
  added to a project (it is copied in as an approved `music` file) and again on every job that uses it.
- Render v2 measures the narration and the track and sets the music a chosen number of dB below the voice (default
  18), fades it, and turns it down further while the narration speaks.

**Consequences.**
- A form is easier than editing files, and the records sit in the database with an audit trail and the backups.
- You vouch for each licence record; the command centre never downloads music.

## ADR-028: An editorial checklist guards the final approval

**Context.** The blueprint ends production with technical and editorial checks: "include a review checklist, but
retain human judgement". YouTube asks creators to disclose realistic content that was meaningfully altered or
generated (for example a realistic scene that never happened); animation, clearly unrealistic content and AI help with
scripts do not need it. (Checked on 4 December 2026: [disclosing AI content](https://support.google.com/youtube/answer/14328491).)

**Decision.**
- Every finished video has a checklist. Automatic items are worked out afresh each time: export checks, approved script
  and storyboard, sourced facts, originality, music variety, licences (with the credit line to publish). Five items
  only you tick: facts match the sources, it adds something new, no third-party material without rights, nothing
  misleading, suitable for the audience. You also decide whether the video needs YouTube's synthetic-content label;
  the answer is stored for the upload (Milestone 6).
- Approving the video is refused until the checklist is complete (in the approval service, not only in the dashboard).
- The quality reviewer (Claude Code, or you) can add a report: a summary, findings and a recommendation. It informs;
  it decides nothing.
- Approving a pipeline video marks the project approved and its request done; rejecting it asks for changes.

**Consequences.**
- One more step for every video, including renders made by hand. Deliberately: whatever is approved may be uploaded
  in Milestone 6.

## ADR-029: Claude Code roles: a skill coordinates, subagents write and review

**Context.** The blueprint lists agent roles; the plan starts with the Production Manager, Scriptwriter, Storyboard
Artist and Quality Reviewer, working through the CLI (an MCP server later).

**Decision.**
- **Production Manager** is a skill (`.claude/skills/production-manager`), followed in your main conversation, because
  it waits for your decisions. **Scriptwriter**, **Storyboard Artist** and **Quality Reviewer** are subagents
  (`.claude/agents/`), each with a focused task and a fresh context.
- All of them work through `uv run accc` with the agent token: they can draft, produce, render and report, never
  approve or tick the checklist. Long texts go through JSON files in the git-ignored `drafts/` folder, so no shell has
  to quote them. Wait commands give up after nine minutes (a Claude Code command must finish); `accc assets download`
  lets the reviewer look at a video's frames without ever seeing a token.
- The skill pre-allows its own `uv run accc` commands while it runs, like the `command-centre` skill. The project's
  permission settings were not widened: that is your choice.

**Consequences.**
- Making a Short starts with one sentence to Claude Code; every decision still comes to you in the dashboard.
- An MCP server is still deferred: the CLI covers every step.

## ADR-030: Visual quality: style in the render, takes and sharpening in SDXL

**Context.** The first real Short (Milestone 4) was correct but plain: still pictures held for five seconds, small
white captions, hard cuts, no grade, and SDXL images stretched from 768×1344 to the 1080×1920 frame. What makes a
Short feel "cinematic" is mostly editing (pace, motion, captions, transitions, colour, sound), then picture quality.
Everything must stay free: the editing runs on the laptop's CPU, the pictures on Kaggle's free T4.

**Decision.**
- `editing.vertical-short` v3 adds style, each part optional and falling back when an FFmpeg build lacks a filter
  (the report records what was used):
  - **pop captions**: an ASS subtitle file rendered by libass, bold and outlined, one event per word so the spoken
    word lights up in the highlight colour; the font's family name is read from the font file;
  - **a camera move per scene** (push in, pull out, pans in four directions, still, or the next in turn);
  - **transitions** (`xfade`: fade, dip, slide, zoom) centred on each cut, so scenes still start on their words and
    the video keeps its length;
  - **colour grades** (cinematic teal-and-warm with vignette and fine grain, warm, cool, vivid), before the captions;
  - **a scene-change sound** made by FFmpeg from filtered pink noise (nothing to licence), set a measured number of
    dB under the voice.
- `image.sdxl-scenes` v2 adds **takes** (1 to 4 per scene, each with its own seed) and **sharpening**: each image is
  enlarged to 1080×1920 and redrawn at low strength with SDXL's image-to-image pipeline built from the model already
  in memory (no second download), with VAE tiling to fit the T4. Out of GPU memory there, the drawn image is kept.
- Productions choose a take per scene (the operator, or the agent with the operator's agreement); render style comes
  from the request, else the channel profile, else the v3 defaults. Storyboards pace at 2–3 seconds a picture (a
  notice above 4.5 s) and name a camera move per scene.

**Consequences.**
- Every Short looks edited, with no extra cost: the style is computed on the CPU in seconds.
- Takes multiply Kaggle GPU time (two takes of sixteen sharpened scenes take roughly ten minutes); the profile sets
  how many.
- Not done yet: a stronger image model (FLUX.1 [schnell] does not fit a T4 without heavy offloading; SDXL fine-tunes
  need their licences checked one by one), 2.5D parallax from depth maps, and AI video clips (Milestone 8).


## ADR-031: Private YouTube uploads: two scopes, an approval, and publishing in YouTube Studio

**Context.** Milestone 6 sends finished Shorts to YouTube. Facts checked on 5 Dec 2026 (Google's developer pages):
`videos.insert` makes a video **public** when `privacyStatus` is left out; videos from unverified API projects are no
longer restricted to private; uploads have their own quota of 100 a day (1 unit each) and the daily quota resets at
midnight Pacific Time; `videos.insert` accepts the `youtube.upload` scope, but `channels.list` and `videos.list` need
a read scope, and `videos.update` and `videos.delete` need `youtube`, `youtube.force-ssl` or `youtubepartner`. Desktop
apps sign in with the system browser, a loopback redirect (`http://127.0.0.1:port`) and PKCE. The YouTube Data API
states no charge, and its default quota needs no billing account.

**Decision.**
- **Two scopes only:** `youtube.upload` (add videos) and `youtube.readonly` (see which channel is connected and how an
  upload is processing). Neither can edit, publish or delete a video already on YouTube, so the command centre
  *cannot* make anything public, even by mistake: the operator does that in YouTube Studio, by hand.
- **Always private:** the upload body is built in one place (`accc.domain.publishing.video_resource`) with
  `privacyStatus: "private"`; the client refuses any other body; tests hold both. After an upload, YouTube's answer is
  checked and anything but private is flagged at once.
- **The operator connects:** starting a sign-in is operator-only; the consent happens on Google's page in the
  operator's browser. The callback needs no session cookie (it is SameSite strict, so it never arrives on Google's
  redirect); it completes only a sign-in the operator started: a random `state`, single use, ten minutes, kept in
  memory, with the PKCE verifier. Google sends the browser to `http://127.0.0.1:<port>` (the form its docs show), and
  a small middleware routes that answer to `/api/youtube/callback`; the address is not registered anywhere.
- **The operator approves each upload:** the agent (or the operator) prepares an upload of a video the operator
  approved, with a complete editorial checklist; that creates an `upload_private` approval (a locked action). The
  audience comes from the channel (`selfDeclaredMadeForKids`), the AI label from the checklist
  (`containsSyntheticMedia`), and the music's credit lines are added to the description. Title, description and tags
  are checked against YouTube's limits before anyone approves them.
- **Checks at the last moment:** before sending, the uploader checks the file's SHA-256 against the approved video and
  that the channel is still connected to the same YouTube channel the upload was approved for.

**Consequences.**
- One Google Cloud project with a "Desktop app" OAuth client, created by the operator (docs/youtube-setup.md). Its
  consent screen stays in "Testing" with the operator as its test user, so Google ends the sign-in after 7 days and the
  Channels page asks to connect again. (Update, 21 Dec 2026: "In production" avoids that, but Google now asks for a
  public homepage and privacy policy first.)
- Scheduling and public release stay manual (YouTube Studio). Thumbnails, playlists and captions upload are not done:
  each would need a wider scope.
- Approval decisions, connections and every upload step are in the audit log.

## ADR-032: YouTube sign-ins live in the system credential store (`keyring`)

**Context.** A YouTube refresh token lets anyone holding it upload to the operator's channel. It must not sit in the
database, in `.env` (which the agent must never read), in logs, in API answers or in Git.

**Decision.** Refresh tokens are kept in the operator's system credential store through the `keyring` package:
Windows Credential Manager on Windows (also the macOS Keychain or the Secret Service on Linux), one entry per channel
(`AI Content Command Centre` / `youtube-refresh-token:<channel id>`). The database keeps only the connection's public
facts (YouTube channel id and title, scopes, status). Access tokens live in memory for one upload. Disconnecting
withdraws the grant at Google and deletes the entry. Tests use an in-memory store.

`keyring` (MIT licence, pure Python, long maintained under the jaraco project; on Windows it adds `pywin32-ctypes`
and small `jaraco.*` helpers, on Linux `SecretStorage`) is the one new runtime dependency of this milestone.

**Consequences.**
- Where no credential store exists (some headless Linux machines), YouTube sign-in says so instead of saving the token
  somewhere weaker; `accc doctor` reports it.
- Moving the command centre to another computer means connecting YouTube again there.

## ADR-033: Uploads run inside `accc serve`, one at a time

**Context.** Generation jobs run on workers so heavy work stays off the control plane. An upload is light (it reads a
file and sends it) but needs the refresh token, which lives in the operator's credential store, not with workers.

**Decision.** A background task in `accc serve` starts queued uploads one at a time. It sends 8 MiB chunks with
YouTube's resumable protocol; after a dropped connection or a 5xx it waits (exponential backoff), asks the session how
much arrived and resumes, up to five times. A failure Google calls temporary is tried again after 1, 5, 15 and
60 minutes; quota, refused sign-ins and anything else stop with a message, and the operator may press Retry (the
approval still stands). A shutdown stops the upload between chunks and puts it back in the queue; so does a crash
(found at the next start). For half an hour after an upload, the task asks YouTube every 30 seconds how processing
is going (1 quota unit each, from the 10,000-unit pool). It never starts more than 100 uploads in 24 hours.

**Consequences.** No token ever leaves the server process, and no worker needs Google access. An upload interrupted by
a stop starts again from the beginning (the session address is kept in memory only, since it works like a password
for that upload): fine for Shorts of a few megabytes.

## ADR-034: Characters stay consistent because their pictures are reused, not redrawn

**Context.** Kids episodes need recurring characters that look the same in every scene and every episode. Image
models drift: the same prompt draws a slightly different character each time. The usual fix, IP-Adapter, conditions
SDXL on a reference picture. Checked on 5 Dec 2026: its weights (h94/IP-Adapter) and code are Apache-2.0, but the
image encoder it needs (LAION CLIP ViT-H-14, MIT) says on its model card that "any deployed use case of the model -
whether commercial or not - is currently out of scope". Under rule 5 that is at best `conditional`, refused on
monetised channels. Background removal has a similar trap: rembg's default model (BRIA RMBG-2.0) is non-commercial.

**Decision.**
- **A character is a library entry with versions** (`characters`, `character_versions`), like scripts: look,
  colours, personality, a Kokoro voice, relationships and the **cut-outs** it uses. The operator approves each version
  (`approve_character`, on by default). Storyboards record the version they use.
- **Drawn once, as a pose sheet:** `image.character-sheet` asks SDXL (on Kaggle's free T4) for the character in two to
  four poses side by side, in one picture, so every pose shows the same character. The sheet can be redrawn at 1.5x
  (image-to-image) to sharpen it.
- **Cut out without a model:** the background is the colour of the sheet's edge, flood-filled from the edge (so white
  parts inside an outline stay), and the poses are split where empty columns separate them. Standard library only,
  about half a second per sheet, tested on synthetic pictures. Each pose is a transparent PNG.
- **Reused everywhere:** an episode copies the version's cut-outs into its project (as approved files, the way music
  joins a project) and places them over each scene's background. Every appearance is pixel-for-pixel the same
  character.
- A character has a design project (format `character`) where its pose sheets are drawn, so jobs, review and audit
  work as for any other generation.

**Consequences.** Consistency is total, and new poses cost one pose sheet. Characters do not turn their heads or move
their mouths (ADR-035). IP-Adapter stays a candidate for non-monetised channels if the encoder's terms change.

## ADR-035: Low-compute animation: cut-outs over backgrounds, timed to the dialogue

**Context.** The laptop has no GPU and Kaggle's free quota is for pictures. Kids animation still has to feel alive.

**Decision.**
- **Dialogue:** `voice.kokoro-narration` v2 takes `lines`, each with its own voice and speed; production gives each
  storyboard scene its speaker's voice (the narrator's otherwise). The timings say which line each sentence is.
- **The episode render** (`editing.animated-episode`, FFmpeg on the CPU) puts each scene together the way cut-out and
  "PNGtuber" animation does: the background drifts gently (`motion_amount`, 0.05 by default); the cast (up to three)
  stand left, centre or right, scaled to the frame; each sways a little, out of step with the others; the speaker
  bounces in time with their own words (from the narration's word timings); a character can slide in from its side or
  pop up as it fades in, and can be mirrored. Transitions, grades and music work as in a Short. Captions are off by
  default (young viewers mostly cannot read them; YouTube's subtitles still work) and sit at the top when on.
- **Landscape or vertical:** episodes are 1920x1080 by default (`aspect` in the channel profile); scene backgrounds are
  drawn at SDXL's landscape size and sharpened to 1920x1080 (`image.sdxl-scenes` v3).
- Every character appearance is its own FFmpeg input: one shared, split picture would make FFmpeg hold frames for later
  scenes in memory.

**Consequences.** Rendering takes about two to three times the episode's length on a 4-core CPU (an 8.6-second
test episode took 23 seconds at the standard quality), so a 3-minute episode takes several minutes. Not done: mouth shapes, blinks and walk cycles
(they need several aligned pictures per pose), shadows under the characters, and AI video (Milestone 8).

## ADR-036: Kids content: an audience setting and five more things only the operator confirms

**Context.** Checked on 5 Dec 2026 (YouTube Help): a video is "made for kids" when children are its primary audience,
and animated characters count towards that; creators must set it accurately, and COPPA compliance is their legal
responsibility. YouTube's quality principles for kids and family content reward kindness, learning, creativity and
clear stories, and mark down content that is heavily promotional, encourages negative behaviour, is hard to follow,
sensational, deceptively educational, or uses known children's characters strangely; low-quality kids content can
lose ads or a channel's place in the Partner Programme. The child safety policy removes family content with violent,
frightening or adult themes, and dangerous acts children could copy. AI content that is not realistic (animation)
does not need the AI label.

**Decision.** A channel's audience (`made_for_kids`) decides three things: uploads send `selfDeclaredMadeForKids:
true` (ADR-031); every video's editorial checklist gains five items only the operator can tick (nothing frightening,
violent or unsafe to copy; no products, brands or calls to buy, subscribe or comment; kind characters; easy to follow;
an honest title and pictures); and the Claude Code roles write and review for young children. The "rights cleared"
item now names characters too.

**Consequences.** A kids video cannot be approved, or uploaded, until those items are ticked. Changing a channel's
audience after a video was approved means that video's kids items were never confirmed, so its upload is refused;
produce it again. The checklist is a guide, not legal advice.

## ADR-037: Moving scenes: Wan 2.2 turns the approved pictures into clips

**Context.** You asked for scenes that move, instead of still pictures with camera moves and transitions. The model has
to be free, allowed on a monetised channel (its code and its weights), small enough for Kaggle's free GPUs, quick
enough for about 30 GPU hours a week, and it must keep the look of the pictures you approved. Checked on 22 December
2026:

| Model | Licence of the weights | Verdict |
| :- | :- | :- |
| **Wan 2.2 I2V-A14B + LightX2V's 4-step version** | Apache-2.0, both | **Chosen** |
| FastWan 2.2 TI2V-5B | Apache-2.0 | Allowed and faster, but made for text-to-video: people report faces that change when it starts from a picture |
| Wan 2.2 TI2V-5B Turbo (quanhaol) | CC BY-NC-SA 4.0 | Refused: non-commercial |
| LTX-2.5 | LTX-2.x Community License | Refused: conditional (revenue limit, gated) |
| HunyuanVideo 1.5 | Tencent licence | Refused: conditional (not in the EU, UK or South Korea) |
| Kandinsky 6.0 Lite | MIT, but ships HunyuanVideo's VAE | Refused: conditional, through that file |
| MiniMax H3 | Own licence | Refused: conditional (not in the US, EU, UK or South Korea) |
| SANA-Video 2.x, LongCat-Video, PAN2, Motif-Video-2B | Mixed | Too large or too slow for a T4 |

**Decision.**
- **From picture to clip, not from text to clip.** A picture takes seconds and a clip takes minutes, so you still
  choose among the pictures first, and only the chosen one is brought to life. It is the clip's first frame, so the
  channel's style, the people and the setting carry over.
- **Each scene says what moves.** Storyboard scenes gain an `action` ("the emus sprint through the wheat, dust rising
  behind them"); the scene's camera move is added to it. The scene's length comes from the narration's timing.
- **`video.wan-scenes` runs on Kaggle's two T4s.** Wan 2.2 A14B is two 14B networks, one for the movement and one for
  the detail; in a 4-bit format each fits one GPU, and LightX2V's version needs four steps instead of forty. It works
  at 480x832 and 16 frames a second; Real-ESRGAN enlarges every frame to 1080x1920 and RIFE adds the frames in between
  for 30 a second. Everything is pinned to exact versions.
- **The pictures travel inside the script.** A Kaggle script cannot bring files along, and uploading a dataset first
  would leave your pictures in a second place to clean up. Eight pictures at the model's size fit in Kaggle's 1 MB.
- **A run is never repeated by itself.** Image jobs try again after a passing problem; a clip job may have used an hour
  of the week's GPU time, so you decide. A run that is cut short hands over the clips it finished.
- **An interrupted job goes back to its own run.** A clip job lasts long enough for a laptop to fall asleep, and until
  now the job's next attempt would have started a second run and ignored the first. The worker now writes down which
  run belongs to which job and waits for that one (image jobs too), rides out network trouble, and asks Windows to stay
  awake while a job runs.
- **Clips are ingredients** (role `clips`), not finished videos: approving a clip job means you watched the clips. They
  need no editorial checklist and cannot be uploaded; only the finished video can.
- **The still picture is always the way out.** Each scene plays its clip or shows its picture, as you choose; a scene
  whose clip failed or looks wrong keeps its picture and camera move. A clip belongs to the picture it was made from,
  so choosing another take drops it.
- **On by default** for Shorts with SDXL pictures; `"moving_scenes": false` in the channel profile, or the checkbox when
  you produce, turns it off. Episodes keep their cut-out animation (ADR-035).
- **Helper models obey the licence rules too.** A workflow names the other models it uses
  (`engine_config.helper_models`), and the policy checks them like the main one, on the job and on every video made from
  its files.
- **Slower pace.** Moving scenes last 3 to 5 seconds (stills 2 to 3), so a 40-second Short needs 9 to 12 scenes. The
  model makes at most 5 seconds; a longer scene plays its clip a little slower, then holds the last frame.

**Tried before it was built in.** With the real model files, on a processor instead of a GPU (22 December 2026):

- An old major in oil paint slowly turned his head and looked at the viewer, as asked. Face, uniform and brush strokes
  stayed the same; only the hat changed shape a little. The first frame matches the picture (36 dB), and colour and
  brightness stay steady.
- Two emus went through the whole script, from picture to finished 1080x1920 clip. Asked only to run to the right, they
  left the picture after a second and a half, and the model gave one of them a beak on its back. With the same picture
  and starting noise, but told that "the camera follows them at the same speed, so both birds stay in the middle of the
  picture", both stayed in view and kept their shape. The storyboard instructions now ask for that.
- Kaggle's T4 works in half precision, which breaks above 65,504; the largest number inside the model was 1,208. The
  parts around the model give the same result there: frames differ by 0.02 of 255 on average, enlarging and smoothing
  by less than 0.01, and the reading of the texts by 0.2 to 0.5 per cent.
- These clips had the model's smallest length, 33 frames (2 seconds).
- Not known until the first run on a GPU: how many minutes a clip takes. The longest clip should need about 14 of the
  T4's 16 GB (worked out from the model's code); if it does not fit, the script makes a shorter one.

**Found on the way: slightly wrong colours in every render.** FFmpeg converted the pictures with the colour formula for
SD video, without saying so in the file, and players assume the HD formula: a red of (200, 40, 30) was shown as
(213, 54, 27). Renders now use the HD formula (BT.709) and say so, and the export checks look for it. Pictures and
video now match within one step per colour. It applies to every render version and to kids' episodes.

**Consequences.**
- One more approval round per Short: approve the clip job, then watch the clips.
- GPU time becomes the thing to watch. The job page shows the minutes each run took, and a single scene can be tried
  first.
- Clips are made from your own approved pictures, which travel in private notebooks to Kaggle's servers, as the image
  prompts already did.
- Not done: sound made by the video model, clips longer than 5 seconds, characters that stay the same across scenes,
  and moving scenes in kids' episodes.
