# Kaggle worker (Milestones 3 and 8)

Scene images (`image.sdxl-scenes`), character sheets (`image.character-sheet`) and video clips
(`video.wan-scenes`) are made on Kaggle's free GPUs. Nothing runs on Kaggle between
jobs, and nothing on Kaggle ever connects to your computer:

1. The worker on your computer claims the job and keeps its lease alive.
2. It pushes a **private, headless** Kaggle script (one notebook, `accc-scene-images`, with
   a new version per job) that holds the job's settings: prompts, size, steps, seed.
3. On Kaggle the script installs diffusers 0.43 (keeping Kaggle's own torch), downloads the
   public SDXL model, makes one image per scene and writes `result.json`.
4. The worker downloads the images, checks they belong to this job and attempt, and sends
   them through the normal checks and your review.

The script is `cloud-workers/shared/accc_worker/remote/sdxl_scenes.py`; the code that drives
the Kaggle CLI is `accc_worker/kaggle.py` and `accc_worker/handlers/kaggle.py`.

Video clips use a notebook of their own, `accc-scene-clips`, and the script
`remote/wan_scenes.py`. The pictures travel inside it, and the clips come back the same way.
How it works: [`docs/cloud-workers.md`](../../docs/cloud-workers.md), "Video clips on Kaggle".

## Setting it up (only you can do these steps)

```powershell
uv run accc tools install kaggle                       # the Kaggle CLI, in tools/kaggle
tools\kaggle\.venv\Scripts\kaggle.exe auth login       # sign in to your Kaggle account
```

Then add your Kaggle username to `.env` (`ACCC_KAGGLE_USERNAME=...`, it is not a secret),
verify your phone number on kaggle.com (Kaggle requires it before notebooks may use a GPU
and the internet), switch on "Kaggle notebooks (free GPU quota)" on the dashboard's Providers
page, and restart the worker. `uv run accc tools check` shows what is still missing.

Your sign-in stays with the Kaggle CLI: the command centre never reads it or passes it on.

## Free quota facts (checked 22 December 2026)

From the [Kaggle notebooks documentation](https://www.kaggle.com/docs/notebooks), as
recorded in `config/providers.toml` (`kaggle-free`):

- About 30 GPU hours per week (the number varies; see your account settings).
- Sessions of up to 12 hours. A GPU session has two T4s with 16 GB each, and an hour of it
  counts as one hour of the quota. (Kaggle retired the older P100 in September 2026.)
- Phone verification is needed for GPU and internet access.

Each job pays a few minutes of start-up (queue, package install, the 7.1 GB model download),
so put several scenes in one job (up to 8). A clip job downloads about 32 GB of model files
first, which is why it takes longer to start and why one job should hold all the scenes you
want. The job page shows afterwards how many minutes a run really took. Re-check the documentation and terms at least
every 180 days and update `verified_on`: the policy refuses the provider once its facts are
older than that.
