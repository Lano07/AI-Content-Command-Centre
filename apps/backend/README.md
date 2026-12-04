# accc — control plane

The command centre's backend: FastAPI app, SQLite database, provider policy, job queue, approvals and the `accc`
command line. It never runs AI models itself; workers do.

| Folder | What lives there |
|---|---|
| `accc/api/` | HTTP routes (thin: parse input, call a service, return a schema) |
| `accc/services/` | Use cases: create a job, claim a job, decide an approval... Each one is a single DB transaction |
| `accc/domain/` | Pure rules with no I/O: job state machine, zero-spend policy, approval matrix, file safety |
| `accc/database/` | SQLAlchemy models, engine setup, Alembic migrations |
| `accc/schemas/` | Pydantic request/response models (the API contract) |
| `accc/registry/` | Loaders for `config/*.toml` and `workflows/**/*.json` |
| `accc/cli/` | The `accc` command line |
| `accc/integrations/` | *Not created yet.* Provider adapters (ComfyUI, cloud GPUs, YouTube, VODPulseClips) — later milestones |
| `accc/pipelines/` | *Not created yet.* Production pipelines (entertainment, kids, clips) — later milestones |
| `tests/` | Unit tests (domain rules) and integration tests (API + database) |

See `docs/architecture.md` for how the pieces fit together.
