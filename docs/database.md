# Database

One SQLite file, `data/accc.db`, managed with SQLAlchemy 2.1 and Alembic. Why SQLite and these settings:
ADR-003 in [`decisions.md`](decisions.md).

## Where it lives

- Default: `data/accc.db` inside the project folder. Change the folder with `ACCC_DATA_DIR` (for example
  `C:\accc-data`). `ACCC_DATABASE_URL` can point elsewhere, but only SQLite is supported.
- **It must be on a local disk.** OneDrive, Google Drive, Dropbox and similar sync clients corrupt live SQLite
  files. `accc doctor` fails when the data folder is inside one of them.
- While the server runs you will also see `accc.db-wal` and `accc.db-shm`. They belong to the database: never
  delete them while it runs.

## Connection settings

Set on every connection (`accc/database/session.py`):

| Setting | Value | Why |
| :- | :- | :- |
| `foreign_keys` | `ON` | SQLite ignores foreign keys unless asked. |
| `journal_mode` | `WAL` | Readers (dashboard, CLI) never block the writer. |
| `busy_timeout` | 30000 ms | Wait for a lock instead of failing at once. |
| `synchronous` | `NORMAL` | Safe with WAL, and much faster than `FULL`. |

Code uses two kinds of session:

- `db.read()` starts a normal (deferred) transaction for queries.
- `db.write()` starts with `BEGIN IMMEDIATE`, taking the write lock at the start. Two workers can never claim the
  same job, and a read-then-write never fails half way with "database is locked".

Both commit when the block ends without an error and roll back otherwise. One service call is one transaction.

## Tables

| Table | One row is… | Notes |
| :- | :- | :- |
| `channels` | a YouTube channel profile | `monetised` switches on the strict licence rule. Archived, never deleted. |
| `projects` | a video in production | Belongs to a channel. Archived, never deleted. |
| `providers` | a place where jobs can run | Facts come from `config/providers.toml`; `enabled` is your switch. `facts_checksum` detects changed facts. |
| `models` | an AI model | Code licence and weights licence are separate columns, plus `commercial_use` and `verified_on`. |
| `workflows` | one immutable workflow version | ID `<key>@<version>`; `checksum` guards against edits; `inputs` holds its input rules. |
| `jobs` | one generation request | Status, parameters, input files (`inputs`, in order), attempts, the current lease (hash only), progress, policy reasons, error, metrics, log tail. |
| `job_events` | one job state change | The job's complete, append-only history: from, to, who, message. |
| `approvals` | one request for your decision | Action, subject, details shown on the card, and who decided, when, with what note. |
| `assets` | one imported file | Path relative to `data/media/`, media type, size, SHA-256, review status, provenance in `metadata`. |
| `audit_events` | one decision or configuration change | Append-only: sign-ins, approvals, channel and project changes, provider and registry changes, and job creation, cancellation, retries and completion. |
| `workers` | a worker the server has seen | Providers and engines it offered, when it was last seen, its current job. |
| `requests` | an AI Studio request or pitch (M4) | Channel, kind (`request` or `pitch`), status, brief, the project it started, who decided. |
| `sources` | a research source (M4) | URL, title, publisher, date read, the passage that supports a fact. |
| `scripts` | one script version (M4) | Unique per project and version; body, stated facts (`claims`, with source ids), word count, estimated seconds, `checks`, review status and its approval. |
| `storyboards` | one storyboard version (M4) | The script version it splits, the look (`style`, `negative_prompt`), `scenes` (narration, picture, notes, word count), `checks`, review status. |
| `productions` | one run from a storyboard to a video (M4) | Its narration, image and render jobs and settings (voice, music file, chosen takes; clip jobs and chosen clips for moving scenes, M8). The stage is worked out on read. |
| `editorial_reviews` | the checklist of one video (M4) | One per video asset: the operator's ticks (who, when), the synthetic-content decision, notes, the quality report. |
| `library_items` | one creative library track (M4) | File (under `data/media/library/`), licence, commercial use, source, author, credit line, check date, status. |
| `youtube_accounts` | one channel's YouTube connection (M6) | One per channel: the YouTube channel's id, title and handle, the scopes granted, `connected` or `reconnect_needed`. **No token**: refresh tokens live in the system credential store (ADR-032). |
| `uploads` | one private upload of a video (M6) | The approved video, title, description, tags, category, audience and AI label as sent, privacy (always `private`), the YouTube channel it was approved for, its approval, progress, retries, the YouTube video id and YouTube's latest processing state. |
| `characters` | a channel's recurring character (M5) | Name, slug (unique per channel), its design project (format `character`, where its pose sheets are drawn), `active` or `retired`. |
| `character_versions` | one version of a character (M5) | Unique per character and version; look, personality, palette, voice, relationships, `poses` (names and approved cut-out assets), checks, review status and its approval. Never changed once written. |

Conventions (`accc/database/models.py`):

- IDs are a prefix plus a ULID, such as `job_01JF3Q8ZK6V4W2X9B7C5D1E0FA`. Registry rows use their natural keys.
- Enum-like columns are plain strings, validated in Python (`accc/domain/enums.py`).
- Times are stored in UTC, with their time zone.
- JSON columns are replaced as a whole, never changed in place, so SQLAlchemy notices the change.

## Migrations

Alembic scripts live in `apps/backend/accc/database/migrations/versions/`. `uv run accc serve` brings the database
to the latest version automatically before it starts.

```bash
uv run accc db current            # prints "current: 0003  latest: 0003"
uv run accc db upgrade            # upgrade now (backup first)
uv run accc db backup             # make a backup copy now
```

Before an existing database is upgraded, it is copied to `data/backups/accc-<time>-before-<revision>.db` with
SQLite's online backup API, which is safe while the file is open. The newest 10 backups are kept.

**When you change a model** (a developer task):

1. Upgrade your local database first: `uv run accc db upgrade`.
2. Generate a migration:
   `uv run alembic -c apps/backend/alembic.ini revision --autogenerate -m "describe the change"`.
3. Read the generated file and fix what autogenerate cannot know (renames, data changes). Prefer statements SQLite
   runs in place: `op.add_column` (with a `server_default` for existing rows) and, to undo it,
   `ALTER TABLE ... DROP COLUMN`. Alembic's batch mode rebuilds the table by copying and dropping it, which fails
   once other tables refer to its rows (ADR-019); use it only when there is no in-place statement, and test the
   upgrade against a database with data.
4. Run `uv run pytest`. `test_migrations_create_exactly_the_models` fails if the migrations and the models
   disagree, `test_upgrade_is_idempotent_and_reversible` checks that the migration can be undone, and
   `test_upgrading_a_milestone_1_database_keeps_its_rows` upgrades a database that already holds data.

Migrations so far: `0001` (the initial schema), `0002` (input rules on workflows and input files on jobs, added in
place; existing rows get an empty list) and `0003` (the production pipeline's seven new tables; nothing existing is
copied or rebuilt).

The server refuses to start against a database that is older than the code, and says which command fixes it.

## Restoring a backup

1. Stop the server (Ctrl+C in its terminal).
2. Copy the backup over `data/accc.db`, and delete `data/accc.db-wal` and `data/accc.db-shm` if they exist.
3. Start the server again. If the backup is from an older version, it is upgraded automatically.

Backups contain the database only. Generated files live in `data/media/`; copy that folder too if you want a full
backup.
