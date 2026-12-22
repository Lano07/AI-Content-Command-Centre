# Workers and the job protocol

A **worker** is the program that makes media. It asks the command centre for a job, runs it, uploads the files and
reports back. It never receives commands pushed from outside, and it never holds billing credentials. Why it works
this way: ADR-004 in [`decisions.md`](decisions.md).

The worker runtime is the `accc-worker` package in `cloud-workers/shared/`. It uses only the Python standard
library (Python 3.10+), so the same code can run on the Acer and later inside a free notebook.

## Running the worker

The command centre must be running (`uv run accc serve`). In a second terminal:

```bash
uv run accc worker                     # keeps asking for work every 5 seconds; Ctrl+C stops it
uv run accc worker --once              # one job, then exit
uv run accc worker --exit-when-idle    # run until no job is waiting
uv run accc-worker engines             # which engines can run on this computer, and why not
uv run accc-worker selftest            # check the mock handlers without a server
```

`accc worker` reads the worker token from `.env` and passes it to the worker through an environment variable, never
the command line. It takes jobs for the `mock`, `local-cpu` and `kaggle-free` providers and offers only the engines
that are ready on this computer:

| Engine | Workflows | Needs |
| :- | :- | :- |
| `mock` | `mock.placeholder-image`, `mock.narration` | nothing: placeholder PNG, tone WAV and SRT, no GPU, no network |
| `kokoro` | `voice.kokoro-narration` (v2: dialogue) | `uv run accc tools install` (isolated environment + model files) |
| `ffmpeg` | `editing.vertical-short`, `editing.animated-episode` | FFmpeg with `drawtext`, `zoompan`, `loudnorm`, `ebur128`, `libx264` and `aac` (full builds have them; Windows: `winget install Gyan.FFmpeg`), and a bold font |
| `diffusers` | `image.sdxl-scenes`, `image.character-sheet`, `video.wan-scenes` (run on Kaggle) | `uv run accc tools install kaggle`, your Kaggle sign-in, and `ACCC_KAGGLE_USERNAME` in `.env` |

An engine that is not ready is simply not offered, so its jobs wait in the queue instead of failing.

## The protocol, `accc.job/1`

```
worker                                          command centre
  |  POST /api/worker/claim                 -->  picks the best queued job it may run,
  |                                              checks the policy, leases it to this worker
  |  <-- job manifest + lease token              (or 204: nothing is waiting)
  |
  |  POST .../heartbeat (running, 0%)       -->  claimed -> running, lease renewed
  |  GET  .../inputs/<asset>  (if any)      -->  each input file; the worker checks size and SHA-256
  |      ...the handler works; a heartbeat every 15 s carries progress...
  |  <-- {cancel_requested: false}               (true if someone cancelled the job)
  |
  |  POST .../heartbeat (uploading)         -->  running -> uploading_result
  |  PUT  .../outputs/scene.png             -->  checks name, type, size, SHA-256, signature
  |  POST .../complete                      -->  checks again, imports the files,
  |  <-- {status: completed, assets, approval_id}   creates the review approval
```

If the handler fails, the worker sends `POST .../fail` with an error code, a message and whether trying again could
help (`retryable`). The exact requests and headers are in [`api.md`](api.md#worker-only-protocol-acccjob1).

### The job manifest

What a worker receives when it claims a job:

| Field | Meaning |
| :- | :- |
| `protocol` | Always `accc.job/1`. A worker that speaks another version is refused (`unsupported_protocol`). |
| `job_id`, `attempt` | Which job, and which attempt (1, 2, …). |
| `provider_id`, `capability` | Where it runs, and what kind of output it makes (`image`, `audio`…). |
| `lease` | `token` (secret; send it back with every call), `expires_at`, `heartbeat_interval_seconds`. |
| `workflow` | `id`, `key`, `version`, `engine`, `checksum` and `engine_config`. |
| `parameters` | The job's parameters, already checked against the workflow's schema, with defaults filled in. |
| `inputs` | Input files, in order: `role`, `asset_id`, `filename`, `media_type`, `size` and `sha256`. The worker downloads them into `inputs/` in its job folder and checks each one before the handler starts. |
| `outputs` | The rules for the results: for each `role`, the allowed `media_types` and `min_count`/`max_count`. |
| `limits` | `max_runtime_seconds` and `max_output_bytes`. |

The command centre's Pydantic schemas (`accc/schemas/worker.py`) define the format. The worker parses the same JSON
with the standard library (`accc_worker/protocol.py`), and `test_manifest_matches_the_worker_runtime` checks that
the two agree.

## Leases, heartbeats and recovery

| Setting | Default | Meaning |
| :- | :- | :- |
| `ACCC_LEASE_SECONDS` | 120 | A claimed job stays with its worker this long after the last heartbeat. |
| `ACCC_HEARTBEAT_INTERVAL_SECONDS` | 15 | How often the worker reports (sent to it in the manifest). |
| `ACCC_LEASE_SWEEP_SECONDS` | 20 | How often the server looks for expired leases. |
| `ACCC_MAX_JOB_ATTEMPTS` | 3 | Attempts before a job fails for good. |

What happens when things go wrong:

- **The worker disappears** (crash, closed laptop, notebook session ended). Its heartbeats stop, the lease expires,
  and the job goes back to the queue for another attempt. On the last allowed attempt it fails with
  `lease_expired` instead. Its half-finished uploads are deleted.
- **A stale worker comes back.** Its lease token no longer matches, so every call it makes is refused with `409`.
  The worker stops the job and reports nothing: the server has already moved on.
- **Someone cancels the job.** The next heartbeat answers `cancel_requested: true`, the handler stops at its next
  check, and the worker reports nothing. The job is already `cancelled`. A run that has started on Kaggle goes on
  there, because the Kaggle CLI cannot stop one; the job page says how to do that on kaggle.com.
- **The network drops for a moment.** Failed heartbeats are simply tried again at the next interval. Other calls
  are retried 3 times after network errors or server errors (`5xx`), waiting 1, 2 and then 4 seconds. If the outage
  outlasts the lease, the server re-queues the job.
- **The laptop would fall asleep.** While a job runs, the worker asks Windows to stay awake (`accc_worker/awake.py`;
  the screen may still turn off). Closing the lid still puts the laptop to sleep, and on battery Windows may do so
  after a while: the lease then expires, as above.
- **The handler runs too long.** At `max_runtime_seconds` the worker stops it and reports `timeout`, which is not
  retried.
- **A completion is sent twice** (for example after a lost answer). The second one gets the same answer, marked
  `duplicate: true`.

## Retries

| Level | What is retried | Limit |
| :- | :- | :- |
| One HTTP call | Network errors and `5xx` answers | 3 retries, waiting 1 s, 2 s, 4 s |
| One job, automatically | A failure reported as `retryable` | Until the job has used `ACCC_MAX_JOB_ATTEMPTS` attempts |
| One job, on request | `uv run accc jobs retry <job-id>` or the dashboard's Retry button, for a `failed` job | Grants one extra attempt when none are left. The policy is checked again first. |

Failure codes the runtime reports by itself:

| Code | When | Retryable |
| :- | :- | :- |
| `unsupported_workflow` | The worker has no handler for this engine and workflow. | No |
| `handler_crashed` | The handler raised an unexpected error (a bug). | No |
| `invalid_outputs` | The handler produced files that break the workflow's output rules. | No |
| `output_rejected` | The command centre refused an upload or the completion. | No |
| `upload_failed` | The network failed during upload. | Yes |
| `timeout` | The runtime limit was reached. | No |
| `worker_interrupted` | The worker was stopped (Ctrl+C) during a job. | Yes |
| `input_download_failed` | The network failed while downloading an input. | Yes |
| `input_corrupted` | An input arrived with the wrong size or SHA-256. | Yes |
| `input_unavailable` | The command centre refused an input download (for example a missing file). | No |
| `tool_missing` | Kokoro or FFmpeg (or a caption font) is not installed. | No |
| `transient_error`, `fatal_error` | Defaults for a handler's `RetryableJobError` and `FatalJobError`. Handlers can use their own codes. | Yes / No |

The Milestone 2 handlers add their own codes: `empty_text` (narration), and `missing_inputs`, `too_long` (the
narration is longer than the video's limit), `probe_failed` and `validation_failed` (the video failed a check) for
the renderer. None of them is retried.

## Output checks

Files are checked twice. The worker checks them before uploading (`check_outputs`: names, roles, media types,
counts, total size), so mistakes are reported clearly. The command centre checks everything again on upload and at
completion, because it does not trust the worker: safe file names, the extension matching the media type, the
content matching its signature, the SHA-256, and the size limits (ADR-008).

## Transports

A transport is how a worker reaches the command centre. The runner and the handlers stay the same whichever
transport is used: a transport only has to implement `claim`, `heartbeat`, `upload_output`, `complete` and `fail`
(the `Transport` interface in `accc_worker/transport.py`).

| Transport | For | Status |
| :- | :- | :- |
| `http_pull` | Workers on the Acer, through `/api/worker/*` | Milestone 1 (now) |
| `folder` | Google Colab: job bundles and results in a Google Drive folder | Milestone 3 (planned) |
| `kaggle_api` | Kaggle notebooks, pushed and collected with the official Kaggle CLI | Milestone 3 (now) |

A notebook in the cloud cannot reach a PC behind a home router without a tunnel, and Colab's free tier forbids
tunnels, so cloud notebooks exchange files instead of calling the API. The manifest format stays the same. How
leases map onto a file exchange is designed in Milestone 3.

## The local CPU engines (Milestone 2)

**Kokoro narration.** The handler splits the script into sentences and runs `tools/kokoro/synthesize.py` with the
Python of the isolated `tools/kokoro/.venv` environment. That script only turns each sentence into a WAV file. The
handler joins the sentences with short pauses, measures where speech starts and stops in each one, estimates word
times from phoneme lengths (anchored on the pauses after commas), groups the words into short captions, and returns
`narration.wav`, `captions.srt` and `timings.json`. See ADR-017.

**Vertical Short.** The handler measures the narration, brings it to the target loudness (raise the level, limit
the peaks, measure again, correct), writes the FFmpeg filter graph to a file (scenes with slow zooms and pans,
`drawtext` captions, audio padded to the video's length), renders, then checks the result with ffprobe and a
second loudness measurement. It returns `video.mp4` and `report.json`, or fails with `validation_failed` and the
list of failed checks. See ADR-018.

### Render v2: scene timing and music (Milestone 4)

`editing.vertical-short` v2 adds two optional inputs and three parameters; v1 jobs keep working unchanged:

- **`timings`** (the narration job's `timings.json`) with **`scene_words`** (how many narration words each image
  covers, in order): each image appears as its first word is spoken, a quarter of a second earlier after a pause,
  and never before the previous scene's last word has ended. Without them, the images share the time equally. A
  mismatch fails the job with `scene_timing_mismatch`.
- **`music`** (MP3 or WAV) with **`music_volume_db`** (default -18) and **`music_ducking`** (default on): the worker
  measures the narration and the track, sets the track that many dB below the voice, loops it to the video's length,
  fades it in and out, turns it down further while the narration speaks, and then levels the mix to -14 LUFS as
  before. It needs FFmpeg's `afade`, `aformat`, `amix`, `atrim` and `sidechaincompress` filters (in full builds).

The render report adds `scenes` (each image's start and length), `scene_timing` (`narration` or `equal`) and `music`
(the track's loudness and the gain applied).

### Render v3 and SDXL v2: style, takes, sharpening (visual quality)

`editing.vertical-short` v3 adds `caption_style` (`pop`: libass captions where the spoken word lights up in
`caption_highlight`; or `classic`), `caption_uppercase`, `scene_motions` (one camera move per image), `transition`
(`fade`, `dip`, `slide`, `zoom`, `cut`) with `transition_seconds`, `grade` (`cinematic`, `warm`, `cool`, `vivid`,
`none`), `whoosh` and `whoosh_volume_db`. Transitions are centred on the cuts, so the scene timing of v2 holds. Pop
captions need FFmpeg's `ass` filter (libass), transitions `xfade`, grades `eq`, `colorbalance`, `vignette` and
`noise`; without them the worker falls back (plain captions, cuts, no grade) and the report's `style` says so.

`image.sdxl-scenes` v2 adds `takes` (1–4 images per scene, files `scene_NN_take_K.png`, each with its seed) and
`sharpen` with `sharpen_strength`: each image is enlarged to 1080×1920 and redrawn at low strength by SDXL's
image-to-image pipeline (the same weights, no second download), with VAE tiling; if the T4 runs out of memory there,
the run keeps the image as drawn and reports `sharpen: skipped`.

### Kids episodes (Milestone 5)

`voice.kokoro-narration` v2 takes `lines` instead of `text`: `[{"text", "voice", "speed"}]`, spoken in order with
`line_pause` seconds between lines (`sentence_pause` within one). Each chunk carries its own voice to
`tools/kokoro/synthesize.py`; `timings.json` gains `voices`, a `line` and `voice` per sentence, and `lines` (when each
starts and ends).

`image.character-sheet` (Kaggle, `remote/character_sheet.py`) draws one character in two to four poses side by side
(1216x832, 1344x768 or 1536x640 by pose count), optionally redraws the sheet at 1.5x, then cuts the poses out: the
background is the edge's colour, flood-filled from the edge, and figures are split at empty columns. Outputs:
`sheet_take_K.png` (role `sheet`) and `pose_P_take_K.png` (role `character`, transparent, with `coverage` and
`touches_edge` in their metadata). `image.sdxl-scenes` v3 adds the landscape size 1344x768, sharpened to 1920x1080.

`editing.animated-episode` takes `backgrounds` (one per scene), `characters` (transparent PNGs), the narration, timings
and optional captions and music, and `scene_cast`: per scene, up to three `{character, position, enter, speaking,
scale, flip}` (`character` is an index into the characters input). Each scene's background drifts gently
(`motion_amount`); characters stand at 27, 50 or 73% of the width, 62% of the height tall (landscape; 42% vertical),
sway, and bounce while they speak (word timings merged into stretches of speech). `aspect` is `landscape` (1920x1080,
default) or `vertical`. The planning is in `accc_worker/animate.py` (pure functions); the report adds `aspect` and
`cast`.

### Moving scenes: clips in the render (Milestone 8)

`editing.vertical-short` v4 adds an optional input `clips` and the parameter `scene_clips`: for each image, the number
of the clip that plays instead of it (from 1), or 0 for the still image. A clip starts with its scene, transitions
included. When it is shorter than its scene it is slowed down, at most 1.5 times, and then its last frame is held; when
it is longer, its end is cut off. Everything else (captions, transitions, grade, sound) works as in v3. The report's
`scenes` say which `source` each scene shows (`clip` or `picture`) and how a clip was fitted.

Every render, old versions included, now stores its colours with the HD formula (BT.709) and says so in the file. Until
then FFmpeg used the older SD formula without saying so, and players showed slightly wrong colours; the export checks
include the colour tags since (ADR-037).

## Kaggle (Milestone 3)

Image jobs run on Kaggle's free GPUs while the worker on the Acer holds the lease (ADR-021):

1. The handler builds a private, headless Kaggle **script**: `accc_worker/remote/sdxl_scenes.py` with the job's
   settings embedded (prompts, size, steps, seed, model, pinned packages), plus `kernel-metadata.json` with a T4 GPU
   and internet on.
2. `kaggle kernels push` sends it as a new version of one notebook, `accc-scene-images`, in your account.
3. Every 20 seconds `kaggle kernels status` shows queued, running, complete or error; heartbeats keep the lease.
4. On completion `kaggle kernels output` downloads `scene_NN.png` and `result.json`. The images are used only if
   `result.json` names this job and attempt, and each must be a real PNG.
5. The images, with their seeds, go back through the normal upload and checks; the job's metrics record the GPU,
   peak GPU memory and seconds per image.

**An interrupted job goes back to its own run.** A run goes on at Kaggle when the laptop sleeps, the worker is closed or
the network drops. The worker therefore writes down which run it started for which job
(`data/worker/kaggle-<notebook>.json`: job, attempt, version and time, nothing secret). When the job gets its next
attempt, it waits for that run, or downloads what it made, instead of pushing a second one. It starts a new run only
when the first one failed or was cancelled on Kaggle, or after it has gone back to it three times. A status check or a
download that fails is tried again every 20 seconds; after 45 failures in a row (15 minutes or more) the attempt ends
with `kaggle_cli_failed`, and the next attempt picks the run up.

**The job page tells the rest.** After a failed run, the job's log shows the last 20 lines it printed on Kaggle, so you
rarely need to look at the notebook there. After every run the worker asks Kaggle how much of the week's free GPU time
is left (`kaggle quota`) and adds it to the log and the job's metrics (`free_gpu_hours_left`, `free_gpu_hours_used`).

On Kaggle the script installs diffusers 0.43.0 with a constraint that keeps Kaggle's own torch, loads SDXL in fp16
from `safetensors` files only, makes one image per scene, and writes `result.json` (or an error code: `out_of_memory`,
`no_gpu`, `no_internet`, `install_failed` or `failed`). Failure codes on the worker: `kaggle_not_signed_in`,
`kaggle_push_refused`, `kaggle_out_of_memory`, `kaggle_no_gpu`, `kaggle_no_internet`, `kaggle_install_failed` (not
retried), and `kaggle_run_failed`, `kaggle_stale`, `kaggle_cli_failed`, `kaggle_output_missing` (retried).

### Video clips on Kaggle (Milestone 8)

`video.wan-scenes` turns 1 to 8 pictures into clips (`handlers/kaggle_clips.py` on the worker,
`remote/wan_scenes.py` on Kaggle). It works like the image jobs, with these differences:

- **The pictures travel inside the script.** A Kaggle script cannot bring files along, and it may not be larger than
  1 MB. The handler crops each picture to the size the model works at and saves it as a JPEG, at the best quality with
  which all of them fit (`pictures_too_large` if even the lowest is too much).
- **Two GPUs, one half of the model each.** Wan 2.2 A14B is two 14B networks: one draws the movement, the other the
  detail. In a 4-bit format each fits one T4, so clips pass from one GPU to the other. With one GPU the halves take
  turns.
- **The steps:** install the packages; read the texts (UMT5, on the GPU in half precision, on the processor if that
  fails); make the movement at 16 frames a second (at most 81 frames, 5 seconds); enlarge every frame to 1080x1920
  (Real-ESRGAN); add the frames in between for 30 a second (RIFE); save H.264 files with BT.709 colours. Each model
  file is deleted once it is on the GPU, because the disk is small.
- **One lost clip does not cost the others.** A clip that does not fit the GPU's memory is shortened by a third and
  tried again; one that fails is reported and left out. Turning the model's output into frames works in half precision,
  and goes on in full precision, one tile of the picture at a time, if the memory runs out or a number overflows.
  `result.json` is written after every clip, and no clip is started when too little time is left, so a run that is cut
  short still hands over what it made. The job's log and metrics name the pictures without a clip.
- **A download that breaks off goes on where it stopped** (up to three times, after 20, 60 and 180 seconds).
- **A failed run is never repeated by itself**, because it may have used an hour of the week's GPU time: every failure
  of the run is final (`kaggle_no_space` when the model files did not fit the disk), and you decide whether to run it
  again. An interruption on this side does not start a second run either: the job goes back to the first (see above).
- Every clip is checked before it is handed in: an MP4 header, H.264, and its real length measured with ffprobe.

The job's metrics tell what a run cost: `minutes_on_kaggle`, `seconds_per_clip`, the seconds of each step, the GPUs and
the highest GPU memory use. The licences of the two finishing networks are in `remote/THIRD_PARTY.md`.

## Rules for cloud notebooks (Milestone 3)

From [`blueprint-review.md`](blueprint-review.md) §2:

- You start the notebook yourself. It runs a **finite batch** of jobs that were queued before it started, then
  stops. It is not an endless polling worker.
- **Headless only**: no web UI, no tunnel, no SSH, no remote proxy.
- **No secrets** in notebook cells or notebook files.
- ComfyUI starts with partner/API nodes **disabled**, and workflows that contain them are rejected before they can
  be queued.
- Exchange folders are cleaned after each import, because free Google Drive storage is 15 GB, shared with Gmail and
  Photos.

Plans for each platform: [`cloud-workers/colab/README.md`](../cloud-workers/colab/README.md) and
[`cloud-workers/kaggle/README.md`](../cloud-workers/kaggle/README.md).

## Writing a handler

A handler is a function that receives a `JobContext` and returns the files it made:

```python
from accc_worker.context import JobContext
from accc_worker.errors import FatalJobError
from accc_worker.protocol import ProducedFile


def caption_file(ctx: JobContext) -> list[ProducedFile]:
    text = str(ctx.params["text"])  # parameters, already validated by the command centre
    if not text.strip():
        raise FatalJobError("text is empty", code="empty_text")
    ctx.log("writing captions")  # kept in the job's log tail
    ctx.progress(0.5, "writing")  # sent with the next heartbeat
    ctx.check_cancelled()  # stops here if the job was cancelled or timed out
    path = ctx.workdir / "captions.txt"  # a temporary folder, removed afterwards
    path.write_text(text, encoding="utf-8")
    return [ProducedFile(path=path, role="captions", media_type="text/plain")]
```

A handler that combines earlier results reads its downloaded inputs from `ctx.inputs` (paths by role, in the
order the job lists them), finds external programs through `ctx.tools`, and runs them with
`accc_worker.process.run_tool`, which streams their output, keeps the end of their error output for the log, and
stops them promptly when the job is cancelled.

Rules:

- Write only inside `ctx.workdir`.
- Call `ctx.progress()` now and then. Use `ctx.sleep()` instead of `time.sleep()` and call `ctx.check_cancelled()`
  in long loops, so cancellations and timeouts stop the job promptly.
- Raise `RetryableJobError` for problems that may pass (a download failed) and `FatalJobError` for problems that
  will not (bad input). Any other exception is reported as `handler_crashed`.
- Never read secrets from files and never call a paid service.

To make a handler runnable:

1. Register it in `accc_worker/handlers/__init__.py` under its `(engine, workflow key)`.
2. Add a workflow file, `workflows/<engine>/<name>.v1.json`, with its parameter schema, outputs, limits, providers
   and model ([`workflows/README.md`](../workflows/README.md)).
3. If the engine is new, add it to `SUPPORTED_ENGINES` in `apps/backend/accc/registry/workflows.py` (today:
   `mock`, `kokoro`, `ffmpeg`), and to `engine_problems` in `accc_worker/tools.py` if it needs an external tool.
4. Add tests next to the existing ones in `cloud-workers/shared/tests/`.
