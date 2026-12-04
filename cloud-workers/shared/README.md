# accc-worker — worker runtime

The code a compute worker runs. A worker **pulls** a job, runs it, uploads the outputs and reports the result.
It never receives commands pushed from outside, and it never holds provider billing credentials.

- Standard library only, Python 3.10+ — so the same package can run on the Acer and inside a free notebook
  without fighting the notebook's preinstalled packages.
- `protocol.py` — the job manifest a worker receives (protocol `accc.job/1`).
- `runner.py` — claim → heartbeat → run handler → upload → complete/fail, with cancellation and timeouts.
- `http_transport.py` — talks to the command centre's `/api/worker/*` endpoints (local workers).
- `handlers/mock.py` — the mock provider: placeholder PNG, mock narration WAV, timed SRT captions.

Milestone 3 adds a folder transport (job bundles in a shared Google Drive folder) for Colab, using the same
manifest and handlers. See `docs/cloud-workers.md`.

```bash
# Run the local mock worker (the command centre must be running):
uv run accc worker            # recommended: reads the worker token from .env
# or directly:
ACCC_WORKER_TOKEN=... uv run accc-worker run --server http://127.0.0.1:8000 --providers mock
# Check the handlers without a server:
uv run accc-worker selftest
```
