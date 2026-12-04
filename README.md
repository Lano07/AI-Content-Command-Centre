# AI Content Command Centre

A local control plane for making video content with AI, run by one person on a Windows laptop with no GPU.
Agents (Claude Code) and workers **request** work; you **approve** it in a dashboard. Only free tools and free
tiers are used, and a policy in the code refuses anything paid.

**Status: Milestone 1.** The whole workflow runs end to end with a mock worker that makes placeholder media
(an image, a narration track and captions): channels, projects, job requests, approvals, the worker, review of the
results and a full audit log. Real AI tools arrive in Milestone 2 (local CPU tools) and Milestone 3 (free cloud
GPUs). See the [implementation plan](docs/implementation-plan.md).

## What you need

- Windows 10 or 11, or Linux.
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.13 for you.
- Node.js 22.12 or newer, only to build the dashboard (26 LTS recommended).
- Git.

No GPU, no paid accounts and no API keys. Do **not** set `ANTHROPIC_API_KEY`: it would move Claude Code from your
subscription to pay-per-token billing, and `accc doctor` fails if it is set.

## Install

### Windows (PowerShell)

```powershell
winget install --id=astral-sh.uv -e
winget install OpenJS.NodeJS.LTS
winget install Git.Git
# Open a new PowerShell window so the new tools are found, then:
mkdir C:\dev; cd C:\dev
git clone https://github.com/Lano07/AI-Content-Command-Centre.git
cd AI-Content-Command-Centre
uv sync
uv run accc init
npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run build
uv run accc doctor
```

Keep the project out of OneDrive (your Documents and Desktop folders are often synced). Sync clients corrupt the
SQLite database, and `accc doctor` fails if the data folder is inside a synced folder. `C:\dev` is a safe place.

### Linux

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
# Install Node.js 22.12+ from your distribution or nodejs.org, then:
git clone https://github.com/Lano07/AI-Content-Command-Centre.git
cd AI-Content-Command-Centre
uv sync
uv run accc init
npm --prefix apps/dashboard ci
npm --prefix apps/dashboard run build
uv run accc doctor
```

`uv run accc init` creates `.env` with new random secrets, the `data/` folder and the database. It never prints
the secrets. `uv run accc doctor` checks your computer and configuration: fix any line marked `FAIL`.

## Run it

1. **Start the command centre** (first terminal):

   ```bash
   uv run accc serve
   ```

2. **Open http://127.0.0.1:8000** and sign in with the value of `ACCC_OPERATOR_TOKEN` from `.env` (open it with
   `notepad .env` on Windows). Keep that value private: it is the only key that can approve anything.

3. **Start the mock worker** (second terminal):

   ```bash
   uv run accc worker
   ```

## Try the whole workflow

1. **Channels**: create a channel, for example "Test channel".
2. **Projects**: create a project in that channel.
3. In the project, **request a job**: choose "Placeholder scene image (v1)" and type a prompt such as
   "a fox in the snow".
4. **Approvals**: approve the generation request.
5. **Jobs**: watch the worker claim and run it.
6. **Approvals** again: preview the image and approve or reject the result.
7. **Audit log**: every step is recorded.

The same from the command line, acting as the agent (the server must be running):

```bash
uv run accc channels list
uv run accc projects create --channel <channel-id> --title "Fox short"
uv run accc jobs create --project <project-id> --workflow mock.placeholder-image -p prompt="a fox in the snow"
uv run accc jobs wait <job-id>
```

The job waits for your approval in the dashboard: the agent can request, but never approve.

## Working with Claude Code

Open Claude Code in this folder and sign in with your claude.ai subscription. It reads [`CLAUDE.md`](CLAUDE.md)
(the rules) and [`.claude/settings.json`](.claude/settings.json) (permission guard rails), and it works through the
`accc` CLI as the **agent**. Ask it, for example, to "make a placeholder scene for the fox short": it creates the
job, and you approve it in the dashboard. The guard rails and their limits are described in
[`docs/security.md`](docs/security.md).

## Commands

| Command | What it does |
| :- | :- |
| `uv run accc init` | First-time setup: `.env` with new secrets, the data folder and the database. Safe to run again. |
| `uv run accc serve` | Starts the command centre (API and dashboard). |
| `uv run accc worker` | Starts the mock worker. `--once` runs one job; `--exit-when-idle` stops when the queue is empty. |
| `uv run accc doctor` | Checks this computer and the configuration, and changes nothing. |
| `uv run accc status` | Job counts, pending approvals and workers (needs the server). |
| `uv run accc db current` / `upgrade` / `backup` | Database version, upgrade and backup. |
| `uv run accc registry check` | Checks `config/` and `workflows/` without starting the server. |
| `uv run accc --help` | Everything else, including the agent commands (`projects`, `jobs`, `approvals`…). |

## Development

```bash
uv run pytest                          # all tests, end-to-end included (~45 s)
uv run pytest -m "not e2e"             # quick: unit + integration (~20 s)
uv run ruff check . && uv run ruff format --check .
npm --prefix apps/dashboard run typecheck
npm --prefix apps/dashboard test
npm --prefix apps/dashboard run dev    # dashboard with live reload on http://localhost:5173 (needs `accc serve`)
```

After changing an API schema, run `uv run python -m accc.api.typescript` to regenerate the dashboard's types. After
changing a database model, add an Alembic migration ([`docs/database.md`](docs/database.md)). Never edit a
registered workflow: save the change as the next version ([`workflows/README.md`](workflows/README.md)).

## Documentation

| Document | Contents |
| :- | :- |
| [Implementation plan](docs/implementation-plan.md) | Milestones, acceptance criteria and open questions |
| [Blueprint review](docs/blueprint-review.md) | What changed from the original blueprint, and why, with sources |
| [Architecture](docs/architecture.md) | How the pieces fit together; job states; settings |
| [Decisions](docs/decisions.md) | Architecture decision records |
| [Provider matrix](docs/provider-matrix.md) | Providers and models: cost, licences and sources |
| [Security](docs/security.md) | Threats, defences and known limits |
| [Database](docs/database.md) | Tables, migrations, backups |
| [API](docs/api.md) | HTTP routes, roles and errors |
| [Workers](docs/cloud-workers.md) | The job protocol and how to write a handler |

## Rules this project keeps

- **Zero additional spend**: no paid API, GPU, subscription or paid fallback.
- **You decide**: agents and workers request; only you approve generation, accept results, switch providers or
  publish.
- **Private by default**: uploads (Milestone 6) are private; public visibility needs its own approval.
- **VODPulseClips stays separate**: this project will only read its outputs through a connector (Milestone 7).
