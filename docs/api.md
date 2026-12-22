# HTTP API

The command centre's API, served by `uv run accc serve` at `http://127.0.0.1:8000/api`. The dashboard, the `accc`
CLI and the workers all use it. The machine-readable schema is at `/api/openapi.json`. The Swagger and ReDoc pages
are switched off, because they load scripts from a CDN.

## Signing in

| Who | How | Allowed routes |
| :- | :- | :- |
| Operator (you, in the dashboard) | `POST /api/auth/login` with the operator token, then a session cookie. Every change (`POST`, `PUT`, `PATCH`, `DELETE`) must also send the `X-ACCC-CSRF` header with the `csrf_token` from the login answer or from `GET /api/auth/me`. A bearer token works as well. | Everything except the worker routes |
| Agent (Claude Code, through the CLI) | `Authorization: Bearer <agent token>` | The staff routes below |
| Worker | `Authorization: Bearer <worker token>` | Only `/api/worker/*` |

The tokens are in `.env` (created by `uv run accc init`). A missing or wrong token gets `401`; a valid token for
the wrong role gets `403` with the code `wrong_role`. Sessions last 12 hours (`ACCC_SESSION_HOURS`).

## Errors

Errors raised by the command centre have one shape:

```json
{"detail": {"code": "policy_denied", "message": "the policy refuses this job now", "reasons": [{"code": "provider_disabled", "message": "provider 'mock' is switched off (the operator can switch it on on the Providers page)"}]}}
```

- `code` is stable and meant for programs; `message` is meant for people.
- `invalid_parameters` (job parameters that break the workflow's schema) and `invalid_inputs` (input files that
  break the workflow's input rules) add `problems`: a list of strings.
- `policy_denied` adds `reasons`: a list of `{code, message}`.
- A request body that does not match the schema (an unknown field, a wrong type) gets FastAPI's standard `422`
  answer, where `detail` is a list of `{loc, msg, type}` objects.

| Status | Codes |
| :- | :- |
| 400 | `bad_request`; a `Host` header that is not allowed gets a plain-text 400 |
| 401 | `unauthorized`, `session_expired`, `invalid_login` |
| 403 | `wrong_role`, `csrf`, `operator_only`, `forbidden` |
| 404 | `not_found` |
| 409 | `conflict`, `invalid_transition`, `lease_conflict` |
| 413 | `payload_too_large` |
| 422 | `invalid`, `invalid_parameters`, `invalid_inputs`, `policy_denied`, and the upload checks: `unsupported_protocol`, `invalid_filename`, `invalid_role`, `invalid_media_type`, `missing_checksum`, `checksum_mismatch`, `invalid_content`, `missing_output`, `size_mismatch`, `duplicate_output`, `output_count`, `output_too_large` |
| 500 | `registry_error` (the registry files are broken; the server log says how) |

## Limits

- JSON bodies: 2 MiB.
- Output uploads: 512 MiB per file (`ACCC_MAX_UPLOAD_BYTES`), lowered by the workflow's `max_output_bytes` and by the
  media type (2 MiB for subtitles, 5 MiB for JSON and text).
- Jobs, projects, approvals, files and the audit log are listed newest first; channels by name; providers, models
  and workflows by ID. Where a list takes `limit`, it defaults to 100 (files: 200) and is capped at 500
  (files: 1000).

## Routes

### Open (no sign-in)

| Method and path | What it does |
| :- | :- |
| `GET /api/health` | `{"status": "ok", "version": ...}` |
| `POST /api/auth/login` | Body `{"token": "<operator token>"}`. Sets the session cookie and returns `{role, csrf_token, expires_at}`. Only the operator token is accepted. |
| `POST /api/auth/logout` | Clears the session cookie (`204`). |
| `GET /api/auth/me` | Who is calling. Needs a valid cookie or token. Returns the CSRF token again after a page reload. |
| `GET /api/openapi.json` | The API schema. |
| `GET /api/youtube/callback` | Where Google's sign-in returns (it arrives at `/` and is routed here). Completes only a sign-in you started; redirects to `/channels?youtube=<outcome>`. |

### Staff (operator or agent)

| Method and path | What it does |
| :- | :- |
| `GET /api/system/status` | Job counts by status, pending approvals, workers online, providers switched on, approval rules, limits, database revision. |
| `GET /api/channels` | Channels. `?include_archived=true` adds archived ones. |
| `GET /api/channels/{id}` | One channel. |
| `GET /api/projects` | Projects. Filters: `channel_id`, `status`, `include_archived`. |
| `POST /api/projects` | Create a project: `{channel_id, title, format, brief}`. `201`. |
| `GET /api/projects/{id}` | A project with its channel, jobs, files and approvals. |
| `PATCH /api/projects/{id}` | Change `title`, `format`, `status` or `brief`, or archive it with `{"archived": true}`. |
| `GET /api/jobs` | Jobs. Filters: `status` (repeatable), `project_id`, `limit`. |
| `POST /api/jobs` | Request a job: `{project_id, workflow_id, parameters, title, priority, provider_id, inputs}`. `workflow_id` is `key@version`, or a bare key for the newest active version. `provider_id` defaults to the workflow's first provider. `inputs` lists input files in order, `[{"role": "images", "asset_id": "ast_..."}]`: each must be an approved file of the same project and match the workflow's input rules. `201`, with the new status (see below). |
| `GET /api/jobs/{id}` | A job with its history (`events`), files (`assets`) and the worker's log tail. |
| `POST /api/jobs/{id}/cancel` | Cancel: `{"reason": "..."}`. A running worker is told at its next heartbeat. |
| `POST /api/jobs/{id}/retry` | Retry a `failed` job. The policy runs again first. |
| `GET /api/approvals` | Approvals. Filters: `status`, `project_id`, `subject_id`, `limit`. |
| `GET /api/approvals/{id}` | One approval. |
| `GET /api/assets` | Files. Filters: `project_id`, `job_id`, `status`, `kind` (`image`, `audio`, `video`, `subtitle`, `text`, `data`), `limit`. |
| `GET /api/assets/{id}` | One file's record (media type, size, SHA-256, provenance). |
| `GET /api/assets/{id}/content` | The file itself, served with `Content-Security-Policy: default-src 'none'; sandbox`. |
| `GET /api/providers`, `GET /api/providers/{id}` | Providers, each with `policy: {can_enable, needs_approval, reasons}`. |
| `GET /api/models` | Models and their licences. |
| `GET /api/workflows`, `GET /api/workflows/{id}` | Workflows, including each `parameters_schema` and its input rules (`inputs`: role, media types, counts). |
| `GET /api/workers` | Workers seen, and whether each is online (seen in the last 90 seconds). |
| `GET /api/audit` | The audit log. Filters: `subject_id`, `limit`; page back with `before_id`. |
| `GET /api/requests`, `GET /api/requests/{id}` | AI Studio requests and pitches. Filters: `status`, `channel_id`. |
| `POST /api/requests` | `{channel_id, title, brief}`. From the operator: an open request; from the agent: a proposed pitch. `201`. |
| `POST /api/requests/{id}/start` | Start a project for an open request. `201`, the project. |
| `GET`, `POST /api/projects/{id}/sources` | Research sources: `{url, title, publisher, accessed_on, excerpt, notes}`. |
| `GET`, `POST /api/projects/{id}/scripts`; `GET /api/scripts/{id}` | Script versions: `{title, body, notes, claims: [{text, source_ids}]}`. A new version is checked and waits for review. |
| `GET`, `POST /api/projects/{id}/storyboards`; `GET /api/storyboards/{id}` | Storyboard versions: `{script_id, style, negative_prompt, scenes: [{narration, visual, action, notes, motion, speaker, cast}], notes}`. `action` says what moves when the scene becomes a clip. In episodes, `speaker` is a character id and `cast` lists up to three `{character_id, pose, position, enter, scale, flip}`; each must be an approved character of the channel (`422 invalid_cast`). Scenes must be the approved script's exact words (`422 scenes_do_not_match_script` with `problems`). |
| `POST /api/storyboards/{id}/produce` | `{images: "sdxl" \| "placeholder", voice, speed, music_asset_id, moving_scenes}`: create the narration and image jobs of an approved storyboard. `moving_scenes` (default: the channel profile, else true for SDXL Shorts) adds the clip step before the render. It replaces the project's earlier production, whose jobs that still wait for approval are cancelled. `201`, the production. |
| `GET /api/projects/{id}/productions`, `GET /api/productions/{id}` | Productions with their `stage` and `stage_message`. |
| `GET /api/productions/{id}/takes` | Per scene: its pictures (`takes`, `chosen`), its `action`, its `clips` with the picture each was made from, the clip that plays (`chosen_clip`, null: the still picture) and `clip_on_its_way` (being made, or waiting for your approval or review). |
| `PUT /api/productions/{id}/takes` | `{choices: {"3": asset_id}, clips: {"3": asset_id \| null}}`: which approved take a scene uses, and which clip plays (null: the still picture). Another take drops the old take's clip. `422 invalid_choice`. |
| `POST /api/productions/{id}/animate` | `{scenes: [1, 4], actions: {"4": "..."}, seed}`: create the job(s) that turn the chosen pictures into clips, 8 scenes a job (default: every scene without a clip). Each waits for approval. `409 not_ready`, `busy`, `nothing_to_animate`; `422 invalid_scene`, `placeholder_pictures`, `not_for_episodes`. |
| `POST /api/productions/{id}/render` | `{motion, music_volume_db, caption_style, transition, grade, whoosh}`: create the render job from the approved results (`409 not_ready` until then). Scenes with a clip play it, the others show their picture. |
| `GET /api/assets/{id}/editorial` | A video's editorial checklist (automatic items worked out now), `complete` and `missing`. |
| `POST /api/assets/{id}/editorial/report` | The quality reviewer's report: `{summary, recommendation, findings}`. |
| `GET /api/library`, `GET /api/library/{id}`, `GET /api/library/{id}/content` | Creative library tracks and their files (sandboxed). |
| `POST /api/projects/{id}/music` | `{library_item_id}`: copy a track into the project as an approved `music` file, if its licence allows (`422 licence_refused`). `201`. |
| `GET /api/youtube` | Whether YouTube is set up, the sign-in address, the scopes, YouTube's categories, and each connected channel (never a token). |
| `GET /api/uploads`, `GET /api/uploads/{id}` | Uploads. Filters: `project_id`, `asset_id`, `status`, `limit`. Each has `studio_url` once it is on YouTube. |
| `POST /api/uploads` | `{asset_id, title, description, tags, category_id}`: prepare a private upload of an approved video with a complete checklist. The audience comes from the channel, the AI label from the checklist, music credits are added. Creates an `upload_private` approval. `201`. Refusals: `409 video_not_approved`, `checklist_incomplete`, `youtube_not_connected`, `reconnect_needed`, `already_uploading`; `422 invalid_metadata` with `problems`. |
| `POST /api/uploads/{id}/check` | Ask YouTube how the uploaded video is processing. |
| `GET /api/characters`, `GET /api/characters/{id}` | Characters with every version and `current_version` (the newest approved). Filters: `channel_id`, `status`. |
| `POST /api/characters` | `{channel_id, name, description}`: a new character and its design project. `201`; `409 character_exists`. |
| `POST /api/characters/{id}/pose-sheets` | `{poses: [2-4], takes, style, seed, description}`: an `image.character-sheet` job in the design project (it waits for approval). `201`, the job. |
| `POST /api/characters/{id}/versions` | `{description, personality, palette, voice, relationships, poses: [{name, asset_id}], notes}`: a new version from approved cut-outs (role `character`) of its design project. It waits for review (`approve_character`). `201`. |

`POST /api/jobs` answers with the job's status:

| Status | Meaning |
| :- | :- |
| `awaiting_approval` | Waiting for the operator. `approval_id` names the approval. |
| `queued` | Generation approval is switched off; waiting for a worker. |
| `blocked_by_policy` | Refused. `policy_reasons` lists why. The job is kept for the record. |

### Operator only

| Method and path | What it does |
| :- | :- |
| `POST /api/approvals/{id}/decision` | `{"decision": "approve" \| "reject", "note": "..."}`. |
| `POST /api/channels` | Create a channel: `{name, kind, audience, monetised, language, description}`. `201`. |
| `PATCH /api/channels/{id}` | Change a channel, including `monetised`, or archive it with `{"archived": true}`. |
| `PATCH /api/providers/{id}` | `{"enabled": true \| false, "note": "..."}`. Switching on a `trial` provider returns an `approval_id` instead of switching it on. |
| `POST /api/requests/{id}/decision` | `{"decision": "accept" \| "decline", "note": "..."}`: accept a pitch, or decline a request that has not started. |
| `PUT /api/assets/{id}/editorial` | `{answers: {facts_checked: true, ...}, synthetic_media, notes}`: tick checklist items (only while the video waits for review). |
| `PUT /api/library/files/{filename}?meta={...}` | Add a music track: the file as the raw body (`Content-Type: audio/mpeg` or `audio/wav`, `X-ACCC-SHA256`), its licence record as JSON in `meta`. Up to 50 MB. `201`. |
| `PATCH /api/library/{id}` | `{status: "active" \| "retired", notes}`. |
| `POST /api/channels/{id}/youtube/sign-in` | Start connecting a channel to YouTube: returns `{authorization_url}`, Google's consent page for your browser (`409 youtube_not_configured` without an OAuth client in `.env`). |
| `DELETE /api/channels/{id}/youtube` | Disconnect: withdraws the sign-in at Google and forgets it (`204`). |
| `POST /api/uploads/{id}/retry` | Try a `failed` upload again (its approval still stands). |
| `POST /api/uploads/{id}/cancel` | Cancel an upload that waits for approval, is queued or failed. |
| `PATCH /api/characters/{id}` | `{status: "active" \| "retired"}`: retire a character, or bring it back. |

### Worker only (protocol `accc.job/1`)

| Method and path | What it does |
| :- | :- |
| `POST /api/worker/claim` | `{worker_id, providers, engines, protocol: "accc.job/1"}`. Returns a job manifest with a lease (and the job's input files, with size and SHA-256), or `204` when nothing is waiting. |
| `GET /api/worker/jobs/{id}/inputs/{asset_id}` | Header `X-ACCC-Lease`. Downloads one input file of the job; the `X-ACCC-SHA256` header repeats its checksum. `404` if the file is not an input of this job. |
| `POST /api/worker/jobs/{id}/heartbeat` | Header `X-ACCC-Lease`. Body `{phase: "running" \| "uploading", progress, message}`. Returns `{lease_expires_at, cancel_requested}`. |
| `PUT /api/worker/jobs/{id}/outputs/{filename}` | Headers `X-ACCC-Lease`, `X-ACCC-Output-Role`, `X-ACCC-SHA256` and `Content-Type` (the media type). The body is the raw file. `201`. |
| `POST /api/worker/jobs/{id}/complete` | Header `X-ACCC-Lease`. Body `{outputs: [{filename, role, media_type, sha256, size, metadata}], metrics, log_tail}`. |
| `POST /api/worker/jobs/{id}/fail` | Header `X-ACCC-Lease`. Body `{error: {code, message}, retryable, log_tail}`. |

A lease that is unknown, expired or replaced by a newer attempt gets `409 lease_conflict`. The protocol is
described in [`cloud-workers.md`](cloud-workers.md).

## Response headers

Every response carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, `Cross-Origin-Opener-Policy: same-origin`,
`Cross-Origin-Resource-Policy: same-origin`, a `Permissions-Policy` that blocks the camera, microphone, location and
payments, and a Content Security Policy. API responses also carry `Cache-Control: no-store`. There are no CORS
headers.

## Changing the API

After changing a schema in `apps/backend/accc/schemas/`, regenerate the dashboard's types with
`uv run python -m accc.api.typescript`. A test fails while `apps/dashboard/src/api/types.gen.ts` is out of date.
