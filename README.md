# AI Content Command Centre

A local control plane for making video content with AI, run by one person on a Windows laptop with no GPU.
Agents (Claude Code) and workers **request** work; you **approve** it in a dashboard. Only free tools and free
tiers are used, and a policy in the code refuses anything paid.

**Status: Milestones 1 to 6, plus moving scenes (part of Milestone 8).** A whole entertainment Short from one request:
you write what you want in the AI Studio, Claude Code researches it, writes the script and the storyboard, and
produces it; SDXL makes the scene images on Kaggle's free GPUs and Wan 2.2 brings them to life there as short video
clips, Kokoro narrates on your CPU, and FFmpeg renders a styled, checked 1080×1920 Short with music and with each
scene on its own words. Kids channels make animated episodes with recurring characters who look the same every time
and speak in their own voices. You approve every script, storyboard, character, job and video, after an editorial
checklist, and then each upload to YouTube, which is always private until you publish it yourself in YouTube Studio.
Every step is recorded. See the [implementation plan](docs/implementation-plan.md).

## What you need

- Windows 10 or 11, or Linux.
- [uv](https://docs.astral.sh/uv/), which also installs Python 3.13 for you.
- Node.js 22.12 or newer, only to build the dashboard (26 LTS recommended).
- Git.
- FFmpeg, to render videos (Windows: `winget install Gyan.FFmpeg`).

No GPU, no paid accounts and no API keys. Do **not** set `ANTHROPIC_API_KEY`: it would move Claude Code from your
subscription to pay-per-token billing, and `accc doctor` fails if it is set.

## Install

### Windows (PowerShell)

```powershell
winget install --id=astral-sh.uv -e
winget install OpenJS.NodeJS.LTS
winget install Git.Git
winget install Gyan.FFmpeg
# Open a new PowerShell window so the new tools are found, then:
mkdir C:\dev; cd C:\dev
git clone https://github.com/Lano07/AI-Content-Command-Centre.git
cd AI-Content-Command-Centre
uv sync
uv run accc init
npm.cmd --prefix apps/dashboard ci
npm.cmd --prefix apps/dashboard run build
uv run accc tools install
uv run accc doctor
```

- Use `npm.cmd`, not `npm`: PowerShell's default script policy blocks `npm`, and `npm.cmd` is the same program.
- If the build stops with "Unable to resolve @typescript/typescript-win32-x64", npm skipped TypeScript's compiler
  for Windows. `uv run accc doctor` prints the one-line fix (an `npm.cmd ... install` command); run it, then
  build again.
- `uv run accc tools install` sets up Kokoro: an isolated environment and about 354 MB of model files, each checked
  against its recorded SHA-256. It needs no account and costs nothing.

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
uv run accc tools install
uv run accc doctor
```

`uv run accc init` creates `.env` with new random secrets, the `data/` folder and the database. It never prints
the secrets. `uv run accc doctor` checks your computer and configuration: fix any line marked `FAIL`.

### Updating a copy you already installed

From the project folder (on Windows, in PowerShell):

```powershell
git pull
uv sync
npm.cmd --prefix apps/dashboard ci
npm.cmd --prefix apps/dashboard run build
uv run accc tools install
```

Then start the server and the worker as usual. The server upgrades your database first (after saving a backup in
`data/backups/`), and your channels, projects and files stay as they are.

If an update changes what a provider does or what its terms say (Kaggle also makes video now), the provider is switched
off until you have looked at it and switched it on again on the **Providers** page.

### Kaggle, for AI scene images (optional; only you can connect your account)

```powershell
uv run accc tools install kaggle
tools\kaggle\.venv\Scripts\kaggle.exe auth login
```

Then:

1. On kaggle.com, verify your phone number (Settings). Kaggle requires it before notebooks may use a GPU and the
   internet.
2. Add your Kaggle username to `.env`: `ACCC_KAGGLE_USERNAME=yourname` (it is not a secret; your sign-in stays with
   the Kaggle CLI and the command centre never reads it).
3. Start the server and, in the dashboard, **Providers** → "Kaggle notebooks (free GPU quota)" → **Switch on**.

Kaggle gives about 30 free GPU hours a week. Each job takes a few minutes to start (queue, set-up, model download),
so put several scenes in one job. Pictures take seconds each and video clips take minutes, so clips use most of the
time. A finished job's page shows how many minutes the run took and how many free hours are left this week.

Leave the worker's window open while a job runs, and the laptop on its charger with the lid open. While it works, the
worker asks Windows not to fall asleep (the screen may still turn off). If the laptop sleeps, the internet drops or you
close the window anyway, no GPU time is lost: the run goes on at Kaggle, and when the worker is back the job picks up
that same run. For the same reason, cancelling a job does not stop its run: the job page says how to stop it on
kaggle.com.

### YouTube, for private uploads (optional; only you can connect your channel)

Create your own free Google Cloud sign-in client (about 15 minutes), put its two values in `.env`, restart, and
press **Connect YouTube** on the Channels page. Step by step: [`docs/youtube-setup.md`](docs/youtube-setup.md). The
command centre can only upload private videos and see their processing; it has no permission to publish, change or
delete a video. Your sign-in is kept in Windows Credential Manager.

## Run it

1. **Start the command centre** (first terminal):

   ```bash
   uv run accc serve
   ```

2. **Open http://127.0.0.1:8000** and sign in with the value of `ACCC_OPERATOR_TOKEN` from `.env` (open it with
   `notepad .env` on Windows). Keep that value private: it is the only key that can approve anything.

3. **Start the worker** (second terminal):

   ```bash
   uv run accc worker
   ```

   It makes placeholder media, and narration and videos once Kokoro and FFmpeg are ready (it says which engines it
   offers).

4. **Switch on the local CPU worker** once: in the dashboard, **Providers** → "Local CPU worker" → **Switch on**.
   Only you can do this.

## Make a Short with Claude Code (Milestone 4)

1. **Channels**: create a channel. Optionally give it a **profile** (tone, target length, voice, image source and
   style): start from [`channels/entertainment/profile.example.json`](channels/entertainment/profile.example.json).
2. **Library** (optional): add a music track with its licence record (where it came from, whether commercial use is
   allowed, the credit line, the date you checked).
3. **Studio**: write what you want, for example "Why foxes dive head first into snow", with a short brief.
4. In Claude Code, in this folder, say: **"work on the open studio requests"**. It starts the project, researches the
   topic, records its sources and writes the script.
5. **Approvals**: read the script (every stated fact shows its source; repetition and length checks are listed).
   Approve it, or reject it with a note; Claude Code writes a new version. The storyboard (the script split into
   scenes, each with a picture description) comes next, the same way.
6. Claude Code produces it: approve the narration and image jobs, then review the narration and the pictures.
7. Claude Code renders it: approve the render.
8. **Approvals**: the finished video, with its **editorial checklist** and the quality reviewer's report. Tick the
   five things only you can confirm, decide whether it needs YouTube's "altered or synthetic content" label, and
   approve. The project and the request are done.
9. **YouTube** (once your channel is connected): say **"prepare the YouTube upload"**. Claude Code writes the title,
   description and tags; approve the upload in **Approvals**. It goes up as a private video; the project page shows
   the progress and a link to YouTube Studio, where you make it public when you are ready.

**Moving scenes.** After you approve the pictures, each one can become a short video clip: press **Bring all scenes to
life** on the project page, or try one scene first. Approve the clip job, watch the clips in **Approvals**, and pick
clip or picture for each scene. You can change what moves ("the emus sprint through the wheat") and make a clip again.
Keep the subject in the picture: let it come closer, or add "the camera follows them at the same speed". Something that
runs out of the picture leaves the model guessing what comes next.
A scene without a good clip keeps its picture, so a Short never gets stuck. To go without clips, untick **Moving
scenes** when you produce, or put `"moving_scenes": false` in the channel profile.

**Make it look good.** The channel profile sets the style of every Short: captions where the spoken word lights up,
transitions, a colour grade, soft sounds on scene changes, and how many SDXL **takes** per scene to choose from (see
[`channels/entertainment/README.md`](channels/entertainment/README.md)). With two or more takes, pick the best one
per scene on the project page before rendering.

On a project's page you see the whole pipeline (request, script, storyboard, production) and can also produce and
render yourself. Not connected to Kaggle yet? Set `"image_source": "placeholder"` in the channel profile, or choose
placeholders on the project page, to try everything with stand-in pictures.

## Make a kids episode with Claude Code (Milestone 5)

1. **Channels**: create a channel with audience **made for kids**, and give it a profile from
   [`channels/kids/profile.example.json`](channels/kids/profile.example.json) (`"format": "episode"`).
2. In Claude Code: **"design a character called Pip for the kids channel: a small round blue robot"**. Approve the
   pose sheet job (it runs on Kaggle), review the sheet and its cut-outs, then approve the character's version
   (look, colours, voice, poses). The **Characters** page shows the cast.
3. **Studio**: ask for an episode ("Pip finds a shiny pebble"), then say **"work on the open studio requests"**. The
   script is written as lines; the storyboard says who speaks and who is on screen in each scene.
4. Approve as for a Short. Each character speaks in its own voice, stands over the scene's background, sways, and
   bounces on its words. The video's checklist has five more items for children (safe, no promotion, kind, easy to
   follow, honest). See [`channels/kids/README.md`](channels/kids/README.md).

## Make a Short by hand

1. **Channels**: create a channel, for example "Test channel". **Projects**: create a project in it.
2. In the project, request **"Narration with Kokoro"**: paste a short script (two or three sentences) and pick a
   voice.
3. Request **"Scene images with SDXL (Kaggle GPU)"** and write one scene per line, for example
   "a red fox at the edge of a snowy forest at dawn". (No Kaggle yet? Request a few "Placeholder scene image" jobs
   instead.)
4. **Approvals**: approve the requests. The worker runs them: narration takes seconds, the Kaggle images a few
   minutes (the job page shows "waiting in Kaggle's queue" and "running on Kaggle").
5. **Approvals** again: listen to the narration, look at the images, and approve the results. Only approved
   files can go into a video.
6. Back in the project, request **"Vertical Short (1080x1920)"**. Under *Input files*, tick the images in the order
   they should appear; the newest narration and captions are already chosen.
7. **Approvals**: you see the exact files going in. Approve, and the worker renders and checks the video.
8. **Videos**: watch it. The job page shows the check report (resolution, frame rate, loudness...). Approve or
   reject it on the Approvals page.

The same from the command line, acting as the agent (the server must be running):

```bash
uv run accc projects create --channel <channel-id> --title "Fox short"
uv run accc jobs create --project <project-id> --workflow voice.kokoro-narration -p text="A fox steps into the snow."
uv run accc jobs create --project <project-id> --workflow image.sdxl-scenes \
    -p scenes="a red fox at the treeline at dawn" -p scenes="fresh snow, the fox leaps"
# after you approve the requests and their results:
uv run accc assets list --project <project-id> --status approved
uv run accc jobs create --project <project-id> --workflow editing.vertical-short \
    --input images=<image-id> --input narration=<wav-id> --input captions=<srt-id>
```

Repeating `-p scenes=...` makes a list, one scene each (easier than typing JSON in PowerShell). Every job waits for
your approval in the dashboard: the agent can request, but never approve.

## Working with Claude Code

Open Claude Code in this folder and sign in with your claude.ai subscription. It reads [`CLAUDE.md`](CLAUDE.md)
(the rules) and [`.claude/settings.json`](.claude/settings.json) (permission guard rails), and it works through the
`accc` CLI as the **agent**. Ask it, for example, to "make a placeholder scene for the fox short": it creates the
job, and you approve it in the dashboard. The guard rails and their limits are described in
[`docs/security.md`](docs/security.md).

For a whole Short it follows the **production manager** skill and hands the writing to three subagents: the
**scriptwriter** (research, sources, script), the **storyboard artist** (scenes and picture descriptions) and the
**quality reviewer** (looks at frames of the video, checks the facts, writes a report). None of them can approve
anything or tick your checklist. They keep their drafts in the `drafts/` folder, which Git ignores.

While the skill runs, its `uv run accc ...` commands are allowed without asking. Outside it, Claude Code asks before
each new kind of command; to stop that, you can add rules such as `"Bash(uv run accc scripts *)"` to the `allow` list
in your own `.claude/settings.local.json` (your choice: these commands use the agent token, which cannot approve).

## Commands

| Command | What it does |
| :- | :- |
| `uv run accc init` | First-time setup: `.env` with new secrets, the data folder and the database. Safe to run again. |
| `uv run accc serve` | Starts the command centre (API and dashboard). |
| `uv run accc worker` | Starts the worker (mock media, Kokoro narration, FFmpeg rendering). `--once` runs one job; `--exit-when-idle` stops when the queue is empty. |
| `uv run accc tools install` | Sets up Kokoro: the isolated environment and its checked model files. |
| `uv run accc tools install kaggle` | Installs the Kaggle CLI for image and video jobs on Kaggle (you then sign in yourself). |
| `uv run accc tools check` | Shows which engines are ready on this computer (`--verify` re-checks model files). |
| `uv run accc doctor` | Checks this computer and the configuration, and changes nothing. |
| `uv run accc status` | Job counts, pending approvals and workers (needs the server). |
| `uv run accc db current` / `upgrade` / `backup` | Database version, upgrade and backup. |
| `uv run accc registry check` | Checks `config/` and `workflows/` without starting the server. |
| `uv run accc requests` · `sources` · `scripts` · `storyboards` · `productions` · `reviews` · `library` | The pipeline commands Claude Code uses as the agent (long texts come from JSON files; none can approve). |
| `uv run accc assets download <id> --to <folder>` | Saves a file (for example a video to review) and checks its SHA-256. |
| `uv run accc youtube status` · `uploads` | Which channels are connected to YouTube; prepare and follow private uploads (you approve each one). |
| `uv run accc characters` | Characters for kids episodes: create, draw a pose sheet on Kaggle, write a version (you approve each). |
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
| [YouTube set-up](docs/youtube-setup.md) | Connecting your channel for private uploads, limits, troubleshooting |

## Rules this project keeps

- **Zero additional spend**: no paid API, GPU, subscription or paid fallback.
- **You decide**: agents and workers request; only you approve generation, accept results, switch providers or
  publish.
- **Private by default**: uploads are always private; only you make a video public, in YouTube Studio (the command
  centre holds no permission that could).
- **VODPulseClips stays separate**: this project will only read its outputs through a connector (Milestone 7).
