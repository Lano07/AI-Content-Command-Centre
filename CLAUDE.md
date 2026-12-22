# AI Content Command Centre

A local control plane for producing video content with AI, run by one human operator
on a Windows laptop (no discrete GPU). Agents and workers *request* work; the operator
*approves* it in the dashboard. Free tools and free tiers only.

- Requirements: `docs/implementation-plan.md` (plan and milestones) and
  `docs/blueprint-review.md` (what changed from the original blueprint and why).
- Architecture and decisions: `docs/architecture.md`, `docs/decisions.md` (ADRs).

## Rules that are never relaxed

1. **Zero additional spend.** No paid API, paid GPU, SaaS subscription, paid fallback
   or billing action. Never add a provider with `cost_class` `paid` or `unknown`.
   The app never calls the Claude API; Claude Code runs on the operator's subscription
   (`forceLoginMethod: claudeai` in `.claude/settings.json`; `accc doctor` fails if
   `ANTHROPIC_API_KEY` or similar is set). Do not claim a service is free without checking
   its current tier, quota and terms, and record the source and date (`verified_on`).
2. **The operator decides.** You (the agent) may create projects and jobs. Only the
   operator approves generation, accepts results, switches providers, connects accounts
   or publishes. Never try to obtain or use the operator token or the session secret,
   never call the approval endpoints yourself, and never edit `data/` or the database
   directly: go through the CLI or API so the policy checks and audit log apply.
3. **Secrets stay secret.** Never read `.env`, print tokens, or put secrets in code,
   logs, prompts, notebooks or Git. `.env.example` holds placeholders only.
4. **VODPulseClips is off limits.** It is a separate project. Do not modify it; this
   repository will only get a connector *interface* to read its outputs (Milestone 2+).
5. **Licences are checked twice.** Code licence and model-weights licence separately.
   `non_commercial` and `conditional` models are refused on monetised channels.
6. **Private by default.** Uploads are always private; only the operator makes a video public, in YouTube Studio
   (the command centre holds no scope that could). Connecting YouTube is the operator's (Channels page).
7. **Ask first** before destructive changes, connecting external accounts, OAuth grants,
   creating repositories, or anything whose cost is uncertain. Never run `kaggle auth ...`
   (signing in is the operator's), never print a Kaggle token, never read `~/.kaggle/`.

## Layout

| Path | What it is |
| :- | :- |
| `apps/backend/accc/` | Python package: `api/` (FastAPI routes), `services/` (business logic), `domain/` (states, policy), `database/` (SQLAlchemy models, Alembic migrations), `registry/` (TOML/JSON loaders), `cli/` (`accc` commands) |
| `apps/dashboard/` | Operator dashboard: React 19 + Vite 8 + TypeScript 7, served by `accc serve` |
| `cloud-workers/shared/` | `accc_worker`: the worker runtime (standard library only), mock handlers |
| `config/providers.toml` | Provider and model registry, with cost class, licence and verification facts |
| `config/approval-policy.toml` | Which actions need approval (locked ones always do) |
| `config/tools.toml` | Model files `accc tools install` downloads, with size, SHA-256 and licence |
| `apps/backend/accc/services/youtube*.py`, `uploads.py` | Google sign-in, the YouTube client and private uploads (ADR-031 to 033) |
| `tools/kokoro/` | Isolated environment for Kokoro narration (pinned by its own `uv.lock`; never import it from `accc`) |
| `tools/kaggle/` | Isolated Kaggle CLI for image and video jobs on Kaggle's free GPUs (`accc_worker/remote/` holds the scripts run there) |
| `workflows/<engine>/<name>.vN.json` | Versioned workflow definitions; immutable once registered |
| `channels/`, `creative-library/` | Channel profile templates (`channels/entertainment/`, `channels/kids/`); how the music library works |
| `.claude/skills/`, `.claude/agents/` | `command-centre` and `production-manager` skills; `scriptwriter`, `storyboard-artist`, `quality-reviewer` subagents |
| `drafts/` | Git-ignored: JSON drafts the agent writes before submitting them (`--file`) |
| `tests/e2e/` | End-to-end test: real server, CLI and worker processes |

## Working as the agent (through the CLI)

The CLI uses the agent token from `.env`; the server limits it to the agent role.
The server must be running (`uv run accc serve`) for these commands.

```bash
uv run accc status                                   # counts, pending approvals, workers
uv run accc channels list
uv run accc workflows list --json                    # includes each parameters_schema
uv run accc projects create --channel <id> --title "..." --brief "..."
uv run accc jobs create --project <id> --workflow mock.placeholder-image \
    --title "Scene 1" -p prompt="a fox in the snow" -p width=1080 -p height=1920
uv run accc jobs create --project <id> --workflow voice.kokoro-narration -p text="..."
uv run accc jobs create --project <id> --workflow image.sdxl-scenes \
    -p scenes="scene one" -p scenes="scene two"      # repeated -p makes a list; runs on Kaggle
uv run accc assets list --project <id> --status approved   # only approved files can be inputs
uv run accc jobs create --project <id> --workflow editing.vertical-short \
    --input images=<asset-id> --input narration=<asset-id> --input captions=<asset-id>
uv run accc jobs show <job-id>
uv run accc jobs wait <job-id>                       # until it finishes or is blocked
uv run accc approvals list --status pending          # read-only
```

Milestone 4, a whole Short from an AI Studio request (follow the `production-manager` skill):

```bash
uv run accc requests list --status open              # also: show, pitch, start
uv run accc requests start <request-id>              # creates the project
uv run accc sources add --project <id> --url ... --title ... --excerpt "..."
uv run accc scripts create --project <id> --file drafts/<id>/script-v1.json
uv run accc scripts wait <script-id>                 # until the operator decides (gives up after 9 min)
uv run accc storyboards create --project <id> --file drafts/<id>/storyboard-v1.json
uv run accc storyboards produce <storyboard-id> [--music <asset-id>]
uv run accc productions wait <production-id> --until ready   # then: animate, render, wait --until video
uv run accc productions takes <production-id>        # takes and clips; --choose 3=<asset-id>, --clip 3=still (operator's OK)
uv run accc productions animate <production-id> --scenes 1   # pictures become clips on Kaggle (ADR-037); default: all scenes
uv run accc reviews report <video-asset-id> --file drafts/<id>/review/report.json
uv run accc library list                             # music with licences; `library use <id> --project <id>`
uv run accc characters list --channel <id>            # kids: the cast; also create, draw, version (operator approves)
uv run accc youtube status                           # which channels are connected (read only)
uv run accc uploads prepare --asset <approved-video-id> --file drafts/<id>/upload.json   # then: uploads wait <id>
```

A storyboard's scenes must be the approved script's exact words; in kids episodes each scene may name a `speaker` and
a `cast` of approved characters (ADR-034, ADR-035). The editorial checklist and every approval are the
operator's; the agent only reports. A prepared upload waits for the operator's approval; YouTube tokens live in the
operator's credential store and never reach the agent (docs/youtube-setup.md).

New jobs wait for approval: tell the operator to open http://127.0.0.1:8000/approvals.
If a job is `blocked_by_policy`, report the reasons; never work around them (for
example by switching to another provider). The `command-centre` skill has the full
procedure.

## Development

```bash
uv sync                                              # Python 3.13 environment
uv run pytest                                        # all tests, end-to-end included (~45 s)
uv run pytest -m "not e2e"                           # quick: unit + integration (~20 s)
uv run pytest -m e2e                                 # end-to-end only (~30 s)
uv run ruff check . && uv run ruff format --check .
npm --prefix apps/dashboard ci                       # once, or after package changes
npm --prefix apps/dashboard run typecheck            # also: test, build
uv run python -m accc.api.typescript                 # after changing API schemas
uv run accc tools check                              # which worker engines are ready here
```

- Change the API schema → regenerate `apps/dashboard/src/api/types.gen.ts` (a test
  fails while it is stale).
- Change the database models → add an Alembic migration in
  `apps/backend/accc/database/migrations/versions/`; a test compares models and migrations.
  Change SQLite tables in place (`op.add_column`); batch mode drops tables that others refer to (ADR-019).
- Change a workflow → add a new file with the next version (`name.v2.json`); editing a
  registered version is refused at start-up.
- Every change comes with tests; record architectural decisions in `docs/decisions.md`.
- Keep runtime dependencies minimal; justify each new one (licence, maintenance, size).
