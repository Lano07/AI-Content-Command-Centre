# Workflows

Each `*.json` file under this folder is one **immutable, versioned** workflow: the
recipe a worker follows for one job (which engine, which model, which parameters are
allowed, which output files must come back, and runtime/size limits).

| Folder | Contents | Arrives in |
|---|---|---|
| `mock/` | Placeholder image and mock narration (no GPU, no network) | M1 (now) |
| `voice/` | Kokoro narration, caption alignment | M2 |
| `editing/` | FFmpeg render templates for vertical Shorts | M2 |
| `image/` | ComfyUI/diffusers image workflows for free notebooks | M3 |
| `video/` | Video-model experiments (Wan 2.2 TI2V-5B, LTX) | M8 |

Rules (checked when the command centre starts and by `uv run accc registry check`):

- `key` + `version` identify a workflow. **Never edit a registered version.** Copy the
  file, raise `version`, and change the copy. Only `status` (`active`, `deprecated`,
  `blocked`) may change in place.
- `parameters` is a JSON Schema with `"additionalProperties": false`, so a job can only
  pass parameters the workflow declares. Defaults are filled in automatically.
- `providers` must exist in `config/providers.toml` and offer the workflow's capability.
- `model` (optional) must exist in `config/providers.toml`; its licence is checked
  against the channel (monetised channels need `commercial_use = "allowed"`).
- Only the `mock` engine is accepted in Milestone 1.
