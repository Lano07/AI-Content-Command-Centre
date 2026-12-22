# Security

What the command centre protects, how, and where the protection stops. The decisions behind it are ADR-006,
ADR-008, ADR-012, ADR-013 and ADR-023 (Kaggle sign-in) in [`decisions.md`](decisions.md).

## What needs protecting

1. **Your decisions.** Approvals are the gate in front of spending, publishing and deleting. Only you may open it.
2. **Secrets.** The session key and the three role tokens in `.env`, and your YouTube sign-ins, which live in
   Windows Credential Manager, not in a file (ADR-032). Your Kaggle sign-in is not among them: it stays with the
   Kaggle CLI, and the command centre never reads it (ADR-023).
3. **Your computer and data.** The `data/` folder holds the database and every generated file.
4. **The zero-spend rule.** No paid service may be called by mistake, by a person or by an agent.

## Threats and defences

| Threat | Defence |
| :- | :- |
| Another device on your network reaches the API | The server listens on `127.0.0.1` only. `accc serve` refuses any other address unless `ACCC_ALLOW_REMOTE_BIND=true`. The worker refuses plain HTTP to anything but localhost. |
| A web page open in your browser sends requests to the API (CSRF) | The session cookie is `SameSite=Strict`, and every change made with it must carry the CSRF token in the `X-ACCC-CSRF` header. There is no CORS, so other sites cannot read responses. |
| A web page uses its own domain name pointed at 127.0.0.1 (DNS rebinding) | Only known `Host` headers are accepted (`ACCC_ALLOWED_HOSTS`). |
| The dashboard is framed by another page (clickjacking) | `X-Frame-Options: DENY` and `frame-ancestors 'none'`. |
| Injected script in the dashboard (XSS) | React escapes output. The Content Security Policy allows scripts and styles from the server only, with no inline code. External links are limited to `http` and `https`. |
| A broken or hostile worker returns a dangerous file | Names, media types, file signatures, sizes and checksums are checked (ADR-008). Files are served back inside a sandboxing policy (`default-src 'none'; sandbox`) with `nosniff`. Every result needs your review. |
| A stale worker overwrites a newer attempt | Every worker call must present the job's current lease token. Only its hash is stored, and comparisons run in constant time. |
| The agent approves its own requests or switches on a provider | The agent token is refused by those routes (HTTP 403), and the services check the role again. Tests cover this. |
| Someone guesses a token | Tokens are 256-bit random values compared in constant time. A wrong token waits 0.2 seconds (0.5 seconds at sign-in). |
| Tokens leak into logs | A logging filter replaces the four secrets, the YouTube client secret, any `Bearer …` value, and the `code`, `state` and `upload_id` values of Google's sign-in and upload addresses with `[redacted]`; the HTTP client's per-request log is off. The worker token reaches the worker through the environment, never the command line. |
| A paid service is used by accident | The deny-by-default policy (ADR-005). `accc doctor` fails if a Claude API key or paid Claude Code routing is configured, and warns about other paid API keys. |
| Oversized requests | JSON bodies are limited to 2 MiB. Uploads are limited while they stream (512 MiB overall, less per workflow and media type). |
| A downloaded model file is replaced or damaged | `accc tools install` checks every file's size and SHA-256 against `config/tools.toml` and refuses a mismatch; a half-downloaded file is never kept. Tool environments are built only from the pinned versions in their `uv.lock`. |
| An unreviewed file, or another project's file, slips into a video | Job inputs must be approved files of the same project. A worker downloads them only with its job's lease, and checks each file's size and SHA-256 before using it. |
| A non-commercial image reaches a monetised channel inside a video | The licence rules are applied to the model behind every input file, and to the helper models that finished it, at creation, approval and claim. |
| Your Kaggle credentials leak | The command centre never reads or passes them: the Kaggle CLI finds its own sign-in. Claude Code may not read your `.kaggle` folder or run `kaggle auth print-access-token`, and must ask before any `kaggle ... auth` or `kernels delete` command. |
| A Kaggle notebook exposes your work or holds a secret | Notebooks are pushed private, contain no secrets (the model and packages are public), and open no connection to your computer. Prompts and images do live in your private Kaggle notebook versions, on Kaggle's servers; for moving scenes that includes small copies of the pictures, which travel inside the script. |
| The agent approves its own script, storyboard or video | Script and storyboard reviews are approvals like any other: only the operator decides them. The editorial checklist can only be ticked by the operator, and the server refuses to approve a video until it is complete. The quality reviewer's report decides nothing. |
| A music track without the right licence reaches a video | Only the operator adds tracks, with their licence record. The licence rules are checked when a track joins a project and again on every job that uses it; unknown licences are refused everywhere. |
| An uploaded "music" file is something else | Library uploads are operator-only, limited to MP3 and WAV up to 50 MB, checked against their SHA-256 and their file signature, and served back inside the sandboxing policy. |
| A video goes public by mistake, or an upload goes out unapproved | The command centre holds only `youtube.upload` and `youtube.readonly`: no permission that can publish, change or delete a video (ADR-031). Every upload body is built with `privacyStatus: "private"`, the client refuses any other, tests hold both, and YouTube's answer is checked. Each upload needs your `upload_private` approval; just before sending, the file's SHA-256 and the connected YouTube channel are checked again. |
| Your YouTube sign-in leaks | Refresh tokens live in Windows Credential Manager (ADR-032), never in the database, `.env`, logs, API answers or the dashboard; access tokens live in memory for one upload. Only you can connect or disconnect; disconnecting withdraws the grant at Google. |
| Someone completes a YouTube sign-in you did not start | The unauthenticated callback only finishes a sign-in you started in the dashboard: a random 256-bit `state`, used once, expiring after ten minutes, with a PKCE verifier that never leaves the server. Anything else lands on "expired". |
| Claude Code reads a token to download a file | `accc assets download` fetches files with the agent token inside the CLI and checks their SHA-256; Claude Code never needs to see a token. Drafts go to the git-ignored `drafts/` folder. |

## Secrets

- `uv run accc init` creates `.env` from `.env.example` and fills each secret with a new random value
  (43 characters, 256 bits). It never prints them and never changes a value that is already set.
- `.env` is listed in `.gitignore`. `.env.example` contains placeholders only.
- The server refuses to start when a secret is missing, still the placeholder, shorter than 32 characters, or the
  same as another token.
- **To rotate a secret:** delete its line in `.env` (or empty its value), run `uv run accc init`, then restart the
  server. Rotating `ACCC_SECRET_KEY` signs the dashboard out. `accc worker` and the agent commands read the new
  tokens from `.env` automatically.
- Sign in to the dashboard with the value of `ACCC_OPERATOR_TOKEN`. Treat it like a password: it is the only key
  that can approve anything.

## Claude Code guard rails

Checked into the repository so they apply to every Claude Code session in this folder:

| Setting (in `.claude/settings.json`) | What it does | Where it stops |
| :- | :- | :- |
| `forceLoginMethod: "claudeai"` | Claude Code in this project runs only with a claude.ai subscription sign-in, never an API key. | It applies only where the project settings are loaded. `accc doctor` checks the environment as a second line. |
| `disableBypassPermissionsMode: "disable"` | Permission checks cannot be switched off with `--dangerously-skip-permissions`. | — |
| deny `Read(.env)`, `Read(.env.*)`, `*.pem`, `*.key`, credential and token JSON files | Claude Code's file tools cannot read secrets. A read deny also blocks edits and recognised shell reads of those files. | It does not stop a program that Claude Code starts (for example a Python script) from opening the file. |
| deny `Edit(/data/**)` | No direct edits to the database or generated media: changes go through the CLI so the policy and audit log apply. | Same as above. |
| deny edits under any `VODPulseClips` folder | The separate project stays untouched. | The rule matches folder names; it does not know where the project lives. |
| ask before commands that mention the operator token or session key variables, the approval decision endpoint, or VODPulseClips | You see and confirm such a command before it runs. | Ask rules match the command's text, so a command that reaches the same thing indirectly is not caught. |
| allow tests, linting and the agent CLI commands | Fewer prompts for routine work. | Allow rules in project settings take effect only after you trust the workspace. Deny and ask rules apply at once. |

`CLAUDE.md` states the rules in plain words, and the `command-centre` skill describes the agent's procedure. The
CLI always uses the agent token, so even a mistaken command cannot decide an approval.

## Known limits (read these)

1. **Programs running as your Windows user can read `.env` and `data/`.** That includes programs Claude Code
   starts. The settings above make accidental or casual access unlikely, but they are guard rails, not a sandbox.
   Claude Code's operating-system sandbox, which would add a hard boundary, is not available on native Windows
   (it exists on macOS, Linux and WSL2). The server-side rule still holds for everything that goes through the
   CLI: the agent token cannot decide approvals or switch providers. It cannot help if a program reads the
   operator token from `.env` directly.
2. **The session cookie is not marked `Secure` over plain HTTP.** Traffic stays on the loopback interface, so it
   never crosses a network. If the server is ever reached over HTTPS, the cookie is marked `Secure`
   automatically.
3. **Data at rest is not encrypted by the command centre.** Turn on Windows device encryption (BitLocker) if your
   edition offers it.
4. **There are no user accounts.** Whoever holds the operator token is the operator. Do not share it, and rotate
   it if it may have leaked.
5. **No rate limiting beyond the delay after a wrong token.** The server is reachable only from this computer, and
   the tokens cannot be guessed in practice.

## Checklist after setup

- `uv run accc doctor` shows no `FAIL` lines (it checks the zero-spend variables, secrets, bind address and data
  folder).
- `.env` is not inside a synced folder (OneDrive, Google Drive) and is not committed: `git status` must not list it.
- The data folder is on a local disk.
- You signed in to the dashboard with the operator token, and the token is not stored anywhere else.
