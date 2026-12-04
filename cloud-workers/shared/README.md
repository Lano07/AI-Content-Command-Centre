# accc-worker — worker runtime

The code a compute worker runs. A worker **pulls** a job, runs it, uploads the outputs and reports the result.
It never receives commands pushed from outside, and it never holds provider billing credentials.

- Standard library only, Python 3.10+ — so the same package can run on the Acer and inside a free notebook
  without fighting the notebook's preinstalled packages.
- `protocol.py` — the job manifest a worker receives (protocol `accc.job/1`).
- `runner.py` — claim → heartbeat → run handler → upload → complete/fail, with cancellation and timeouts.
- `http_transport.py` — talks to the command centre's `/api/worker/*` endpoints (local workers).
- `handlers/mock.py` — the mock provider: placeholder PNG, mock narration WAV, timed SRT captions.
- `handlers/kokoro.py` and `narration.py` — Kokoro narration (run in the isolated `tools/kokoro` environment),
  sentence timing, word timing and captions.
- `handlers/ffmpeg.py` and `render.py` — the vertical Short renderer: motion, captions, loudness and the export
  checks.
- `tools.py` and `process.py` — finding FFmpeg, the Kokoro environment, the Kaggle CLI and a caption font;
  running external programs with cancellation.
- `kaggle.py`, `handlers/kaggle.py` and `remote/sdxl_scenes.py` — image jobs on Kaggle's free GPUs: the worker
  pushes a private notebook version, waits, and downloads the images (`remote/` holds the script that runs on
  Kaggle; it is never imported here).

Milestone 3 runs image jobs on Kaggle behind this worker (`docs/cloud-workers.md`, "Kaggle"). A folder transport
for Colab (job bundles in a Google Drive folder) can follow with the same manifest.

```bash
# Run the worker (the command centre must be running):
uv run accc worker            # recommended: reads the worker token and tool folders from .env and settings
uv run accc-worker engines    # which engines are ready on this computer
# or directly:
ACCC_WORKER_TOKEN=... uv run accc-worker run --server http://127.0.0.1:8000 --providers mock local-cpu
# Check the handlers without a server:
uv run accc-worker selftest
```
