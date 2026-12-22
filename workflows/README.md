# Workflows

Each `*.json` file under this folder is one **immutable, versioned** workflow: the
recipe a worker follows for one job (which engine, which model, which parameters are
allowed, which output files must come back, and runtime/size limits).

| Folder | Contents | Arrives in |
|---|---|---|
| `mock/` | Placeholder image and mock narration (no GPU, no network) | M1 |
| `voice/` | Kokoro narration and dialogue with timed captions (`voice.kokoro-narration`) | M2, M5 |
| `editing/` | FFmpeg renderers with export checks (`editing.vertical-short`, `editing.animated-episode`) | M2, M5 |
| `image/` | SDXL scene images and character sheets on Kaggle's free GPUs | M3, M5 |
| `video/` | Pictures brought to life as short clips on Kaggle's free GPUs (`video.wan-scenes`) | M8 |

Rules (checked when the command centre starts and by `uv run accc registry check`):

- `key` + `version` identify a workflow. **Never edit a registered version.** Copy the
  file, raise `version`, and change the copy. Only `status` (`active`, `deprecated`,
  `blocked`) may change in place.
- `parameters` is a JSON Schema with `"additionalProperties": false`, so a job can only
  pass parameters the workflow declares. Defaults are filled in automatically.
- `providers` must exist in `config/providers.toml` and offer the workflow's capability.
- `model` (optional) must exist in `config/providers.toml`; its licence is checked
  against the channel (monetised channels need `commercial_use = "allowed"`). Other models a
  workflow uses (`engine_config.helper_models`) must exist there too and are checked the same way.
- `inputs` (optional) lists the files a job may take from earlier jobs: for each `role`,
  the allowed `media_types` and `min_count`/`max_count`. A job's inputs must be approved
  files of the same project. A workflow without inputs leaves the field out.
- Engines accepted: `mock`, `kokoro`, `ffmpeg` and `diffusers`.
