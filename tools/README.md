# Tools

Isolated environments for the local CPU worker's machine-learning tools. Each folder is
its own small uv project with its own `uv.lock`, so its packages never mix with the
command centre's (`apps/backend`) or with each other.

| Folder | Tool | Used by |
| :- | :- | :- |
| `kokoro/` | Kokoro-82M text-to-speech (kokoro-onnx, on the CPU) | workflow `voice.kokoro-narration` |

`uv run accc tools install` creates `kokoro/.venv` from the lock file and downloads the
model files listed in `config/tools.toml` into `data/models/`, checking each SHA-256.
`uv run accc tools check` shows what is ready. FFmpeg is not here: it is your installed copy.

Never import these packages from `accc` or `accc_worker`: the worker runs the tool's own
Python as a separate program (see `docs/decisions.md`, ADR-015).
